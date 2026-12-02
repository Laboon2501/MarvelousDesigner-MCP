"""MD 2026.1.263: ExportPatternJSON returns False once the scene has patterns. Offline fakes only."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from marvelous_designer_mcp import runtime_ops


def fake_pattern_api(count=2, export_ok=False):
    """A pattern_api whose ExportPatternJSON fails like MD 2026.1.263, with GetPatternLineInfo available."""
    state={'count':count,'names':['piece_%d'%i for i in range(count)]}
    def line_info(i):
        return json.dumps({'lineCount':1,'lines':[{'lineIndex':0,'start':{'x':0.0,'y':0.0},'end':{'x':100.0,'y':0.0},
            'length':100.0,'location':'bottom'}]})
    def create(points):
        state['count']+=1
        state['names'].append('new')
        return state['count']-1
    def set_name(i,name): state['names'][i]=name
    return types.SimpleNamespace(
        ExportPatternJSON=MagicMock(return_value=export_ok),
        GetPatternCount=lambda:state['count'],
        GetPatternPieceName=lambda i:state['names'][i],
        GetPatternPieceFabricIndex=lambda i:0,
        GetPatternPiecePos=lambda i:[0.0,0.0],
        GetSeamlinePairGroupListInPattern=lambda i:[],
        GetPatternInformation=lambda i:json.dumps({'name':state['names'][i],'uuid':'u%d'%i}),
        GetPatternLineInfo=line_info,
        GetSeamlinePairGroupCount=lambda:1,
        GetSeamlinePairGroupName=lambda i:'seam_%d'%i,
        CreatePatternWithPoints=MagicMock(side_effect=create),
        SetPatternPieceName=MagicMock(side_effect=set_name),
        AddSeamlinePairGroup=MagicMock(return_value=True),
        MovePatternPoint=MagicMock())


class ExportPatternJSONFailureTests(unittest.TestCase):
    def test_snapshot_degrades_instead_of_raising(self):
        p=fake_pattern_api()
        with patch.dict(sys.modules,{'pattern_api':p}):
            s=runtime_ops.snapshot()
        self.assertTrue(s['degraded'])
        self.assertIn('ExportPatternJSON',s['warning'])
        self.assertEqual([v['name'] for v in s['patterns']],['piece_0','piece_1'])
        for v in s['patterns']:
            self.assertFalse(v['geometry_mapping_verified'])
            self.assertNotIn('lines',v)
            self.assertEqual(v['native_lines'][0]['length_mm'],100.0)
        self.assertEqual(s['sewings'][0]['pairs'],[])

    def test_native_lines_absent_without_runtime_api(self):
        p=fake_pattern_api()
        del p.GetPatternLineInfo
        with patch.dict(sys.modules,{'pattern_api':p}):
            s=runtime_ops.snapshot()
        self.assertIsNone(s['patterns'][0]['native_lines'])

    def test_geometry_tools_refuse_with_reason_and_never_mutate(self):
        p=fake_pattern_api()
        with patch.dict(sys.modules,{'pattern_api':p}):
            with self.assertRaises(ValueError) as cm: runtime_ops.points(0)
            self.assertIn('ExportPatternJSON',str(cm.exception))
            with self.assertRaises(ValueError) as cm: runtime_ops.move_point(0,0,1.0,1.0)
            self.assertIn('ExportPatternJSON',str(cm.exception))
            with self.assertRaises(ValueError) as cm: runtime_ops.create_sewing(0,0,1,0,True,True)
            self.assertIn('ExportPatternJSON',str(cm.exception))
        p.MovePatternPoint.assert_not_called()
        p.AddSeamlinePairGroup.assert_not_called()

    def test_create_pattern_reports_the_verified_creation(self):
        p=fake_pattern_api()
        with patch.dict(sys.modules,{'pattern_api':p}):
            r=runtime_ops.create_pattern([[0,0,0],[100,0,0],[100,100,0]],'square')
        self.assertTrue(r['verified'])
        self.assertEqual((r['pattern']['index'],r['pattern']['name']),(2,'square'))
        self.assertFalse(r['pattern']['geometry_mapping_verified'])
        p.CreatePatternWithPoints.assert_called_once()

    def test_create_pattern_read_back_error_is_not_a_failure(self):
        p=fake_pattern_api()
        p.GetPatternInformation=MagicMock(side_effect=RuntimeError('read-back broke'))
        with patch.dict(sys.modules,{'pattern_api':p}):
            r=runtime_ops.create_pattern([[0,0,0],[100,0,0],[100,100,0]],'square')
        self.assertTrue(r['verified'])
        self.assertEqual(r['pattern'],{'index':2,'name':'square'})
        self.assertIn('read-back broke',r['warning'])
        p.CreatePatternWithPoints.assert_called_once()

    def test_failed_creation_still_raises(self):
        p=fake_pattern_api()
        p.CreatePatternWithPoints=MagicMock(return_value=0)
        with patch.dict(sys.modules,{'pattern_api':p}):
            with self.assertRaises(RuntimeError): runtime_ops.create_pattern([[0,0,0],[100,0,0],[100,100,0]])


class ObjAvatarVersionGateTests(unittest.TestCase):
    def run_import(self, version):
        class Option:
            def __init__(self):
                self.bAdd=False; self.scale=1.0; self.axisX=0; self.axisY=1; self.axisZ=2; self.ImportObjectType=0
        avatars={'count':0}
        def import_obj(path,opt):
            avatars['count']+=1
            return True
        modules={'pattern_api':types.SimpleNamespace(GetPatternCount=lambda:0),
            'export_api':types.SimpleNamespace(GetAvatarCount=lambda:avatars['count']),
            'import_api':types.SimpleNamespace(ImportOBJW=MagicMock(side_effect=import_obj)),
            'ApiTypes':types.SimpleNamespace(ImportExportOption=Option,ImportZPRJOption=Option),
            'utility_api':types.SimpleNamespace(GetMajorVersion=lambda:version[0],GetMinorVersion=lambda:version[1],GetPatchVersion=lambda:version[2])}
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/'body.obj')
            Path(path).write_text('v 0 0 0\n',encoding='ascii')
            with patch.dict(sys.modules,modules):
                result=runtime_ops.import_asset(path,'avatar',dict(bAdd=True,scale=10.0,axisX=0,axisY=1,axisZ=2,ImportObjectType=0))
        return result,modules['import_api'].ImportOBJW

    def test_verified_versions_import(self):
        for version in [(2026,0,315),(2026,1,263)]:
            result,fn=self.run_import(version)
            self.assertTrue(result['verified'])
            fn.assert_called_once()

    def test_unverified_version_refused_before_import(self):
        with self.assertRaises(NotImplementedError): self.run_import((2026,2,0))


if __name__=='__main__':
    unittest.main()
