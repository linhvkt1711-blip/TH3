from typing import Any, Dict, Optional
import numpy as np
import torch

from .depth_projection import depth_to_camera_points
from .noc_prediction_service import NOCPredictionService


class CorrespondenceService:
    """
    Tạo Dense 2D-to-3D Correspondences (q, p, weights) chỉ từ các pixel nằm trong case_mask
    và có depth hợp lệ.
    """

    def __init__(self, noc_service: NOCPredictionService):
        self.noc_service = noc_service

    def build_view_correspondences(
        self,
        depth: Optional[torch.Tensor],
        feat_d: Optional[torch.Tensor],
        case_mask: np.ndarray,
        K: torch.Tensor,
        stride: int = 4,
        noc_vis_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        if depth is None or feat_d is None:
            return {
                "status": "untrained_model",
                "note": "Thiếu depth hoặc feature map (model depth chưa huấn luyện).",
            }

        mask_t = torch.from_numpy((case_mask > 0).astype(np.uint8)).to(depth.device)
        pixels, points_p = depth_to_camera_points(depth, mask_t, K.to(depth.device), stride=stride)

        if points_p.shape[0] < 6:
            return {
                "status": "insufficient_data",
                "note": "Không đủ pixel hợp lệ trong case_mask để tạo 2D-3D correspondence.",
            }

        noc_out = self.noc_service.predict_for_case_points(
            feat_d=feat_d,
            case_mask=case_mask,
            pixels_uv=pixels,
            points_p=points_p,
            noc_vis_path=noc_vis_path,
        )
        if noc_out.get("status") != "ok":
            return noc_out

        return {
            "status": "ok",
            "pixels": pixels,
            "p_camera": points_p,
            "q": noc_out["q"],
            "weights": noc_out["weights"],
            "scale": noc_out["scale"],
            "t_init": noc_out["t_init"],
            "shape_code": noc_out["shape_code"],
            "noc_map_path": noc_out.get("noc_map_path"),
        }

