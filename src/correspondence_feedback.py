"""Read-only geometric feedback for semantic landmark planning.

Suggestions are hypotheses for the next planner call, never automatic repairs.
No categories, GT, or hidden surfaces enter candidate selection.
"""
import numpy as np
from matplotlib.path import Path
from src.zbuffer import zbuffer_depth_with_indices


def visible_window_alternatives(point, points, views, windows, limit=3):
    vi = int(point['view'])
    uv, depth = views[vi].project(points)
    _, _, ids = zbuffer_depth_with_indices(uv, depth, views[vi].image_shape, 0)
    visible = np.unique(ids[ids >= 0])
    width_height = np.asarray(views[vi].image_shape[::-1])
    wanted = np.asarray(point['xy']) / 100 * width_height
    distance = np.linalg.norm(uv[visible] - wanted, axis=1)
    eligible = distance <= 15  # Same snap support as the existing lifting rule.
    projections = {}
    for window in windows:
        index = int(window['view'])
        projected, _ = views[index].project(points[visible])
        size = np.asarray(views[index].image_shape[::-1])
        polygon = np.asarray(window['polygon']) / 100 * size
        eligible &= Path(polygon).contains_points(projected, radius=3)
        projections[index] = projected / size * 100
    ordered = np.flatnonzero(eligible)
    ordered = ordered[np.argsort(distance[ordered], kind='stable')[:limit]]
    return [
        {'point_id': int(visible[i]), 'view': vi,
         'xy': (uv[visible[i]] / width_height * 100).tolist(),
         'snap_pixels': float(distance[i]),
         'projections': {str(j): p[i].tolist() for j, p in projections.items()}}
        for i in ordered
    ]
