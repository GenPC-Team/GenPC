"""Explicit research controls; no changes to default refinement behavior."""
import numpy as np
from scipy.spatial import cKDTree

MODES = ('full', 'geometry_only', 'no_alignment_action', 'single_view_feedback', 'no_review_rollback')


def geometry_plan(current, partial, views, history, digest, available):
    """Fixed, category-independent residual-first scheduler without an MLLM.

    At each unchanged carrier try local nearest-surface handles, alignment,
    posterior and observation field. Accepted moves restart the scheduler.
    Geometry gates and candidate scoring remain independent of GT.
    """
    used = {t['plan']['decision']['action'] for t in history
            if t.get('input_carrier_digest') == digest}
    decision = dict(action='KEEP_CURRENT', part='geometric residual', evidence=[],
                    uncertainty='No semantic identity is inferred', windows=[],
                    target_windows=[], handles=[], mismatch_inventory=[],
                    stopping_assessment='All available geometric routes exhausted at this carrier')
    distances, nearest = cKDTree(current).query(partial)
    if 'DEFORM_REGION' in available and 'DEFORM_REGION' not in used:
        # Locality is defined by the largest observed residual, never a category.
        centre = partial[int(np.argmax(distances))]
        radius = .08 * np.linalg.norm(np.ptp(current, axis=0))
        ids = np.flatnonzero(np.linalg.norm(partial-centre, axis=1) <= radius)
        ids = ids[np.argsort(-distances[ids])]
        chosen = []
        for j in ids:
            if nearest[j] in [nearest[k] for k in chosen]:
                continue
            if chosen and np.min(np.linalg.norm(partial[chosen]-partial[j], axis=1)) < radius*.2:
                continue
            chosen.append(int(j))
            if len(chosen) == 4:
                break
        if len(chosen) >= 3:
            source = current[nearest[chosen]]; target = partial[chosen]
            # Choose the two projections with the largest landmark spread.
            ranked = sorted(range(len(views)), key=lambda v: float(np.prod(np.ptp(views[v].project(source)[0], axis=0))), reverse=True)[:2]
            for vi in ranked:
                for points, key in ((source, 'windows'), (target, 'target_windows')):
                    uv = views[vi].project(points)[0]/512*100
                    lo = np.clip(uv.min(0)-4,0,100); hi=np.clip(uv.max(0)+4,0,100)
                    decision[key].append({'view':vi,'polygon':[[lo[0],lo[1]],[hi[0],lo[1]],[hi[0],hi[1]],[lo[0],hi[1]]]})
            vi = ranked[0]
            su = views[vi].project(source)[0]/512*100
            tu = views[vi].project(target)[0]/512*100
            if np.all((su>=0)&(su<=100)) and np.all((tu>=0)&(tu<=100)):
                decision['handles']=[{'name':f'nearest_surface_{i}','source':{'view':vi,'xy':s.tolist()},'target':{'view':vi,'xy':t.tolist()}} for i,(s,t) in enumerate(zip(su,tu))]
                decision['action']='DEFORM_REGION'
    if decision['action']=='KEEP_CURRENT':
        for action in ('REFINE_ALIGNMENT','UPDATE_POSTERIOR','REFINE_OBSERVED'):
            if action in available and action not in used:
                decision.update(action=action, windows=[],target_windows=[],handles=[])
                break
    decision['evidence']=['Deterministic residual-first action schedule; nearest-surface local correspondences.']
    return {'decision':decision,'provider':'deterministic_geometry','model':None}


def numerical_valid(candidate, current):
    return candidate.shape == current.shape and bool(np.isfinite(candidate).all())
