from typing import Any, Dict, List
import numpy as np


def make_case_to_phone_transform(
    case_rotation: np.ndarray,
    case_translation: np.ndarray,
    phone_rotation: np.ndarray,
    phone_translation: np.ndarray,
) -> Dict[str, np.ndarray]:
    """
    Convert world-space case and phone transforms into phone-local coordinates.
    Row-vector convention: world = local @ R + t.
    """
    phone_rotation_inv = phone_rotation.T

    relative_rotation = case_rotation @ phone_rotation_inv
    relative_translation = (case_translation - phone_translation) @ phone_rotation_inv

    return {
        "rotation": relative_rotation,
        "translation": relative_translation,
    }


def transform_case_mesh(
    case_vertices: np.ndarray,
    rotation: np.ndarray,
    translation: np.ndarray,
    scale: np.ndarray,
) -> np.ndarray:
    """Apply scale, row-vector rotation, and translation to case mesh vertices."""
    scaled = case_vertices * scale.reshape(1, 3)
    transformed = scaled @ rotation + translation.reshape(1, 3)
    return transformed


def row_transform_to_threejs_matrix4(
    rotation: np.ndarray,
    translation: np.ndarray,
    scale: np.ndarray,
) -> List[float]:
    """
    Convert row-vector transform: v_out = (v * s) @ R + t
    into Three.js column-major Matrix4 (16 floats), where Three.js applies M * v_col.
    Since (v_row * s) @ R = R^T * diag(s) * v_col, the upper-left 3x3 is R^T * diag(s)
    and the translation column is t.
    """
    R_col = rotation.T @ np.diag(scale.reshape(3))
    M = np.eye(4, dtype=np.float64)
    M[:3, :3] = R_col
    M[:3, 3] = translation.reshape(3)
    # Three.js Matrix4.elements stores column-major order (transpose of row-major M)
    return M.T.reshape(16).tolist()


def build_alignment_payload(
    case_rotation: np.ndarray,
    case_translation: np.ndarray,
    case_scale: np.ndarray,
    phone_rotation: np.ndarray,
    phone_translation: np.ndarray,
) -> Dict[str, Any]:
    rel = make_case_to_phone_transform(
        case_rotation, case_translation, phone_rotation, phone_translation
    )
    threejs_mat = row_transform_to_threejs_matrix4(
        rel["rotation"], rel["translation"], case_scale
    )
    return {
        "relative_rotation": rel["rotation"].tolist(),
        "relative_translation": rel["translation"].tolist(),
        "scale": case_scale.reshape(3).tolist(),
        "threejs_matrix": threejs_mat,
    }

