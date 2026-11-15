import numpy as np
from src.part_motion_policy import local_operator_names,part_shape_audit
from src.part_motion_policy import fit_fixed_pivot_rotation


def test_pose_contract_has_no_silent_nonrigid_fallback():
    assert local_operator_names({'part_motion':'rigid_pose'}) == ('rigid',)
    assert local_operator_names({'part_motion':'shape_change','shape_change_evidence':[]}) == ()
    assert local_operator_names({'part_motion':'uncertain'}) == ()
    assert local_operator_names({'part_motion':'shape_change','shape_change_evidence':['supported width mismatch']}) == ('rigid','similarity','smooth')


def test_rotation_translation_pass_but_stretch_fails_for_planar_part():
    rng=np.random.default_rng(12)
    p=rng.normal(size=(200,3));p[:,2]=0
    r=np.array([[0.,-1,0],[1,0,0],[0,0,1]])
    q=p@r+np.array([.3,-.5,.2]);mask=np.ones(len(p),bool)
    assert part_shape_audit(p,p,q,mask)['core_rigidity_preserved']
    stretched=q.copy();stretched[:,0]*=1.1
    assert not part_shape_audit(p,p,stretched,mask)['core_rigidity_preserved']


def test_cumulative_change_is_visible_after_a_rigid_step():
    p=np.random.default_rng(23).normal(size=(100,3));b=p.copy();b[:,0]*=1.2
    audit=part_shape_audit(p,b,b+[1,0,0],np.ones(100,bool))
    assert audit['core_rigidity_preserved']
    assert audit['initial_to_candidate_rigid_fit_rms'] > .05
    assert np.isclose(audit['initial_to_current_rigid_fit_rms'],audit['initial_to_candidate_rigid_fit_rms'])


def test_pivot_is_fixed_even_when_target_attachment_is_noisy():
    p=np.array([[2.,3,1],[4,3,1],[4,4,1],[3,4,1]])
    expected=np.array([[0.,-1,0],[1,0,0],[0,0,1]])
    target=(p-p[0])@expected.T+p[0]
    target[0]+=[.5,.2,.1]
    r,t=fit_fixed_pivot_rotation(p,target)
    q=p@r.T+t
    assert np.allclose(q[0],p[0])
    assert np.allclose(q[1:],target[1:])
    assert np.isclose(np.linalg.det(r),1)
    assert np.allclose(np.linalg.norm(q-q[0],axis=1),np.linalg.norm(p-p[0],axis=1))


def test_similarity_corrects_scale_without_shear_and_can_fix_pivot():
    from src.part_motion_policy import fit_part_similarity,landmark_geometry
    p=np.array([[2.,3,1],[4,3,1],[4,4,1],[3,4,1]])
    q=1.7*(p-p[0])+p[0]
    r,s,t=fit_part_similarity(p,q,True)
    assert np.isclose(s,1.7)
    assert np.allclose(s*(p@r.T)+t,q)
    evidence=landmark_geometry(p,q)
    assert evidence["rigid_fit_rms"] > .1
    assert evidence["similarity_fit_rms"] < 1e-10


def test_preferred_operator_respects_motion_authorization():
    plan = {'part_motion':'shape_change', 'shape_change_evidence':['3D size mismatch'],
            'preferred_operator':'similarity'}
    assert local_operator_names(plan) == ('similarity','rigid','smooth')
    assert local_operator_names(dict(plan, preferred_operator='unknown')) == ()
    assert local_operator_names(dict(plan, part_motion='rigid_pose')) == ('rigid',)
    assert local_operator_names(dict(plan, shape_change_evidence=[])) == ()


def test_compact_history_preserves_outcomes_and_recent_failure_evidence():
    from copy import deepcopy
    from src.part_motion_policy import compact_planner_history
    history = [{'round':i, 'accepted':False, 'error':'bad correspondence',
                'plan':{'decision':{'part':'moving part','structural_invariants':['straight'],
                                   'mismatch_inventory':['large repeated inventory']*100}},
                'review':{'reason':'attachment stretched'},
                'correspondence_validation':{'failed':['wrong surface']},
                'candidates':[{'geometry':{'operator':'rigid','landmark_geometry':{'scale':1.2}},
                               'review':{'decision':{'action':'TRY_NEXT_CANDIDATE','reason':'stretch'}}}]}
               for i in range(8)]
    original = deepcopy(history)
    compact = compact_planner_history(history)
    assert history == original
    assert len(compact) == 8
    assert compact[0]['review']['reason'] == 'attachment stretched'
    assert compact[0]['candidate_outcomes'][0]['review']['reason'] == 'stretch'
    assert 'mismatch_inventory' not in compact[0]
    assert compact[-1]['correspondence_validation'] == history[-1]['correspondence_validation']
    assert compact[-1]['candidate_shape_evidence'][0]['landmark_geometry']['scale'] == 1.2


def test_axial_fit_recovers_length_pose_without_transverse_scale():
    from scipy.spatial.transform import Rotation
    from src.part_motion_policy import fit_axial_part_motion
    rng=np.random.default_rng(37)
    core=rng.normal(size=(500,3))*[2,.2,.1]
    _,_,v=np.linalg.svd(core-core.mean(0),full_matrices=False);axis=v[0]
    source=core[[4,10,38,82,101]]
    centre=source.mean(0)
    rotation=Rotation.from_rotvec([.15,-.2,.1]).as_matrix()
    delta=source-centre
    target=(delta+.35*(delta@axis)[:,None]*axis)@rotation.T+centre+[.2,-.1,.3]
    r,scale,a,c,t,report=fit_axial_part_motion(source,target,core)
    result=((source-c)+(scale-1)*((source-c)@a)[:,None]*a)@r.T+c+t
    np.testing.assert_allclose(result,target,atol=1e-7)
    assert np.isclose(scale,1.35,atol=1e-7)
    assert report['transverse_scale']==1.
    transform=(np.eye(3)+(scale-1)*np.outer(a,a))@r.T
    np.testing.assert_allclose(np.linalg.svd(transform,compute_uv=False),[1.35,1,1],atol=1e-7)


def test_axial_fixed_pivot_and_authorization():
    from src.part_motion_policy import fit_axial_part_motion
    core=np.random.default_rng(21).normal(size=(200,3))*[2,.2,.1]
    _,_,v=np.linalg.svd(core-core.mean(0),full_matrices=False);axis=v[0]
    source=core[[1,2,3,4,5]];pivot=source[0];delta=source-pivot
    target=source+.25*(delta@axis)[:,None]*axis
    r,s,a,c,t,_=fit_axial_part_motion(source,target,core,True)
    np.testing.assert_allclose(c,pivot);np.testing.assert_allclose(t,0)
    assert np.isclose(s,1.25,atol=1e-7)
    assert local_operator_names({'part_motion':'rigid_pose','preferred_operator':'axial'})==('rigid',)
    assert local_operator_names({'part_motion':'shape_change','preferred_operator':'axial','shape_change_evidence':['observed axial mismatch']})[0]=='axial'


def test_axial_rejects_ambiguous_axis():
    import pytest
    from src.part_motion_policy import fit_axial_part_motion
    core=np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0.]])
    with pytest.raises(ValueError,match='ambiguous'):
        fit_axial_part_motion(core,core,core)
