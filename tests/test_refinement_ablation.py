import tempfile
from pathlib import Path
import unittest
import numpy as np
from PIL import Image
from src.refinement_ablation import geometry_plan, numerical_valid
from src.semantic_handle_refinement import validate_semantic_plan

class View:
    image_shape=(512,512)
    def project(self,p):return p[:,:2],np.ones(len(p))

class AblationTests(unittest.TestCase):
    def test_single_view_is_explicit_and_default_requires_two(self):
        points=np.array([[100.,100.,1.],[110.,100.,1.],[100.,110.,1.]])
        w={'view':0,'polygon':[[10,10],[30,10],[30,30],[10,30]]}
        plan={'windows':[w],'target_windows':[w],'handles':[]}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);im=root/'im.png';Image.new('RGB',(1024,548)).save(im)
            result,_=validate_semantic_plan(points,points,[View()],plan,[im],root/'default',require_target_windows=True)
            self.assertFalse(result['valid'])
            plan['_single_view_ablation']=True
            result,_=validate_semantic_plan(points,points,[View()],plan,[im],root/'single',require_target_windows=True)
            self.assertTrue(result['valid'])
    def test_basic_validity_rejects_nan_and_changed_count(self):
        p=np.zeros((5,3));self.assertTrue(numerical_valid(p,p))
        self.assertFalse(numerical_valid(p[:2],p))
        p[0,0]=np.nan;self.assertFalse(numerical_valid(p,p))
    def test_geometric_scheduler_exhausts_without_model_or_gt(self):
        p=np.random.default_rng(5).random((100,3))*100
        history=[];actions=['REFINE_ALIGNMENT','UPDATE_POSTERIOR','REFINE_OBSERVED']
        for expected in actions+['KEEP_CURRENT']:
            plan=geometry_plan(p,p,[View(),View()],history,'fixed',actions)
            self.assertEqual(plan['decision']['action'],expected)
            history.append({'input_carrier_digest':'fixed','plan':plan})
        self.assertEqual(geometry_plan(p,p,[View(),View()],history,'new',actions)['decision']['action'],actions[0])
if __name__=='__main__':unittest.main()
