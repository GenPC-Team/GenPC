"""Category-independent execution contract and fixed-slot shape diagnostics."""
import numpy as np


def local_operator_names(decision):
    motion = decision.get('part_motion', 'uncertain')
    if motion == 'rigid_pose':
        if decision.get('attachment_motion') == 'uncertain':
            return ()
        return ('rigid',)
    if motion == 'shape_change' and any(str(x).strip() for x in decision.get('shape_change_evidence', [])):
        allowed = ('rigid', 'similarity', 'smooth')
        preferred = decision.get('preferred_operator', 'rigid')
        if preferred == 'axial':
            return ('axial', 'rigid', 'similarity', 'smooth')
        if preferred not in allowed:
            return ()
        return (preferred,) + tuple(x for x in allowed if x != preferred)
    return ()


def fit_fixed_pivot_rotation(source, target):
    """Least-squares proper rotation about first source landmark; no scaling."""
    pivot = np.asarray(source[0], dtype=float)
    a = np.asarray(source[1:], dtype=float) - pivot
    b = np.asarray(target[1:], dtype=float) - pivot
    if len(a) < 2 or np.linalg.matrix_rank(a, tol=1e-10) < 2:
        raise ValueError('fixed-pivot rotation needs two non-collinear distal surface landmarks')
    u, _, vt = np.linalg.svd(a.T @ b)
    sign = np.eye(3);sign[-1, -1] = np.linalg.det(u @ vt)
    rotation = (u @ sign @ vt).T
    return rotation, pivot-pivot @ rotation.T


def fit_part_similarity(source, target, fixed_pivot=False):
    source=np.asarray(source,float);target=np.asarray(target,float)
    centre=source[0] if fixed_pivot else source.mean(0)
    destination=centre if fixed_pivot else target.mean(0)
    a=source-centre;b=target-destination
    if fixed_pivot:a=a[1:];b=b[1:]
    u,s,vt=np.linalg.svd(a.T@b);sign=np.ones(3);sign[-1]=np.linalg.det(u@vt)
    scale=float(np.sum(s*sign)/max(float(np.sum(a*a)),1e-15))
    if not np.isfinite(scale) or scale<=0:raise ValueError('nonpositive similarity scale')
    rotation=(u@np.diag(sign)@vt).T
    return rotation,scale,destination-scale*(centre@rotation.T)


def landmark_geometry(source,target):
    """Evidence, not proof: incorrect landmark identity can also change distances."""
    source=np.asarray(source);target=np.asarray(target)
    i,j=np.triu_indices(len(source),1)
    a=np.linalg.norm(source[i]-source[j],axis=1);b=np.linalg.norm(target[i]-target[j],axis=1)
    r,s,t=fit_part_similarity(source,target)
    return {'source_pair_distances':a.tolist(),'target_pair_distances':b.tolist(),
            'rigid_fit_rms':rigid_fit_rms(source,target),
            'similarity_fit_rms':float(np.sqrt(np.mean(np.sum((s*(source@r.T)+t-target)**2,axis=1)))),
            'fitted_uniform_scale':s,
            'caution':'3D distances remove projection foreshortening, but mismatched surface landmarks can mimic scale or shape error. Verify identity and surface side before authorizing shape correction.'}


def rigid_fit_rms(source, target):
    a = source - source.mean(0)
    b = target - target.mean(0)
    u, _, vt = np.linalg.svd(a.T @ b)
    sign = np.eye(3)
    sign[-1, -1] = np.linalg.det(u @ vt)
    return float(np.sqrt(np.mean(np.sum((a @ (u @ sign @ vt) - b)**2, axis=1))))


def part_shape_audit(initial, current, candidate, core_mask):
    """Same slots across time; diagnostics do not impose material strain limits."""
    ids = np.flatnonzero(core_mask)
    if len(ids) < 3:
        return {'available': False, 'reason': 'insufficient part core'}
    # Deterministic subset bounds SVD cost and preserves slot identity.
    ids = ids[np.linspace(0, len(ids)-1, min(len(ids), 4096), dtype=int)]
    a, b, c = initial[ids], current[ids], candidate[ids]
    scale = max(float(np.linalg.norm(np.ptp(b, axis=0))), 1e-12)
    step = rigid_fit_rms(b, c)
    return {'available': True, 'sampled_core_slots': len(ids),
            'step_rigid_fit_rms': step,
            'initial_to_current_rigid_fit_rms': rigid_fit_rms(a, b),
            'initial_to_candidate_rigid_fit_rms': rigid_fit_rms(a, c),
            'core_rigidity_preserved': step <= 1e-7 * scale,
            'numerical_tolerance': 1e-7 * scale,
            'note': 'Numerical rigid-motion identity check, not a material strain allowance. Attachment transition is outside this core and requires visual review.'}


def compact_planner_history(history, recent_rounds=2):
    """Keep every outcome and review; detailed solver evidence only for recent rounds.

    Full traces stay on disk and continue driving repeat/exhaustion checks.
    This changes prompt serialization only, never geometry or acceptance gates.
    """
    from copy import deepcopy
    result = []
    for index, entry in enumerate(history):
        decision = entry.get('plan', {}).get('decision', {})
        item = {key: deepcopy(decision.get(key)) for key in
                ('action', 'part', 'part_motion', 'structural_invariants')}
        item.update({key: deepcopy(entry.get(key)) for key in
                     ('round', 'accepted', 'review', 'error')})
        item['candidate_outcomes'] = [
            {'operator': c.get('geometry', {}).get('operator'),
             'review': deepcopy(c.get('review', {}).get('decision'))}
            for c in entry.get('candidates', [])]
        if index >= len(history) - recent_rounds:
            for key in ('mismatch_inventory',):
                item[key] = deepcopy(decision.get(key))
            for key in ('geometric_rejections', 'correspondence_validation'):
                item[key] = deepcopy(entry.get(key))
            item['candidate_shape_evidence'] = [
                {key: deepcopy(c.get('geometry', {}).get(key)) for key in
                 ('operator', 'landmark_geometry', 'part_shape_audit')}
                for c in entry.get('candidates', [])]
        result.append(item)
    return result


def fit_axial_part_motion(source, target, core, fixed_pivot=False):
    """Fit proper pose plus one positive principal-axis scale; no transverse scale.

    The axis is inferred from the selected prior core, never a category/world axis.
    Missing orientation/scale observability is a solver failure, not a guessed fit.
    """
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    source=np.asarray(source,float);target=np.asarray(target,float);core=np.asarray(core,float)
    _,singular,basis=np.linalg.svd(core-core.mean(0),full_matrices=False)
    if len(singular)<2 or singular[0]<=0 or singular[0]-singular[1]<=1e-6*singular[0]:
        raise ValueError('principal elongation axis is numerically ambiguous')
    axis=basis[0]
    centre=source[0] if fixed_pivot else source.mean(0)
    a=source-centre;b=target-centre
    if fixed_pivot:a=a[1:];b=b[1:]
    if np.ptp(a@axis)<=1e-8*max(np.linalg.norm(np.ptp(core,axis=0)),1e-12):
        raise ValueError('landmarks do not observe axial extent')
    r,_,_=fit_part_similarity(source,target,fixed_pivot)
    x=np.r_[Rotation.from_matrix(r).as_rotvec(),0.]
    if not fixed_pivot:x=np.r_[x,(target-source).mean(0)]
    def residual(parameters):
        scale=np.exp(parameters[3])
        stretched=a+(scale-1)*(a@axis)[:,None]*axis
        q=Rotation.from_rotvec(parameters[:3]).apply(stretched)
        if not fixed_pivot:q=q+parameters[4:7]
        return (q-b).ravel()
    result=least_squares(residual,x,max_nfev=150,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    if not result.success or not np.isfinite(result.x).all():
        raise ValueError('axial pose fit did not converge')
    if np.linalg.matrix_rank(result.jac)<len(result.x):
        raise ValueError('axial pose/extent not identifiable from selected landmarks')
    rotation=Rotation.from_rotvec(result.x[:3]).as_matrix()
    scale=float(np.exp(result.x[3]))
    shift=np.zeros(3) if fixed_pivot else result.x[4:7]
    return rotation,scale,axis,centre,shift,{'fit_rms':float(np.sqrt(np.mean(residual(result.x)**2)*3)),
        'core_singular_values':singular.tolist(),'axis_source':'selected prior core PCA',
        'fit_evaluations':int(result.nfev),'transverse_scale':1.0}
