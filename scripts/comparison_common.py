"""Small manifest/path and invertible input adapters for offline comparisons."""
from pathlib import Path

import numpy as np


def case_folder(root, manifest, sid):
    return Path(root) / manifest.get('case_subdir', 'scannet') / sid


def assets_folder(root, manifest):
    return Path(manifest.get('assets_root', root))


def transform_points(points, transform, inverse=False):
    if not transform:
        return np.asarray(points)
    center = np.asarray(transform['center'], dtype=np.float64)
    rotation = np.asarray(transform['rotation_row'], dtype=np.float64)
    scale = float(transform['scale'])
    if scale <= 0 or not np.isfinite(scale):
        raise ValueError('Invalid normalization scale')
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-7) or not np.isclose(np.linalg.det(rotation), 1):
        raise ValueError('Input frame transform must be a proper rotation')
    p = np.asarray(points, dtype=np.float64)
    return (p * scale) @ rotation.T + center if inverse else (p - center) @ rotation / scale
