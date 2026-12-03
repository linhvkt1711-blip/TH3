import os
from typing import Any, Dict, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .weighted_procrustes import weighted_procrustes


class ShapeFeatureAggregator(nn.Module):
    """
    ROCA Eq. (1):
      e_i = MLP(MaxPool(m_i * PixelMLP(f_i^d)))
    """

    def __init__(self, feat_channels: int = 128, hidden_dim: int = 512):
        super().__init__()
        self.pixel_mlp = nn.Sequential(
            nn.Linear(feat_channels, hidden_dim),
            nn.ReLU(inplace=True),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(inplace=True),
        )
        self.region_mlp = nn.Sequential(
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(inplace=True),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(inplace=True),
            nn.Dropout(p=0.30),
        )

    def forward(self, roi_feat: torch.Tensor, roi_mask: torch.Tensor) -> torch.Tensor:
        """
        roi_feat: [B, C, 32, 32]
        roi_mask: [B, 1, 32, 32]
        Returns e_i: [B, 512]
        """
        B, C, H, W = roi_feat.shape
        flat_feat = roi_feat.permute(0, 2, 3, 1).reshape(B, H * W, C)
        pix_emb = self.pixel_mlp(flat_feat)
        flat_mask = roi_mask.permute(0, 2, 3, 1).reshape(B, H * W, 1)
        masked = pix_emb * flat_mask
        pooled = masked.max(dim=1).values
        return self.region_mlp(pooled)


class ROCANOCAlignmentNetwork(nn.Module):
    """
    Complete ROCA Alignment Head (Section 3.3):
      - Scale regression s_i (L1 loss)
      - Initial translation t_init_i (Huber / L2 loss)
      - Dense NOC correspondence prediction q_k in [-0.5, 0.5]^3 (L1 loss)
      - Correspondence weight prediction c_k in (0, 1)
      - Differentiable Weighted Procrustes solver
    """

    def __init__(self, feat_channels: int = 128, shape_dim: int = 512):
        super().__init__()
        self.aggregator = ShapeFeatureAggregator(feat_channels=feat_channels, hidden_dim=shape_dim)
        self.scale_head = nn.Sequential(
            nn.Linear(shape_dim, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, 3),
            nn.Softplus(),
        )
        self.trans_offset_head = nn.Sequential(
            nn.Linear(shape_dim + 3, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, 3),
        )
        self.noc_mlp = nn.Sequential(
            nn.Linear(3 + 3 + shape_dim, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, 3),
            nn.Tanh(),  # bounded to [-1, 1], scaled by 0.5 -> [-0.5, 0.5]^3
        )
        self.weight_mlp = nn.Sequential(
            nn.Linear(shape_dim + 3 + 1 + 3 + 3, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, 1),
            nn.Sigmoid(),
        )

    def predict_noc_and_weights(
        self,
        e_i: torch.Tensor,
        points_p: torch.Tensor,
        mask_probs: torch.Tensor,
    ) -> Dict[str, torch.Tensor]:
        """
        e_i: [512]
        points_p: [N, 3]
        mask_probs: [N]
        """
        scale = self.scale_head(e_i.unsqueeze(0)).squeeze(0)  # [3]
        p_min = points_p.min(dim=0).values
        p_max = points_p.max(dim=0).values
        t_offset = self.trans_offset_head(torch.cat([e_i, p_max - p_min], dim=0).unsqueeze(0)).squeeze(0)
        t_init = 0.5 * (p_max + p_min) + t_offset

        N = points_p.shape[0]
        e_exp = e_i.unsqueeze(0).expand(N, -1)
        s_exp = scale.unsqueeze(0).expand(N, -1)
        p_tilde = points_p - t_init.unsqueeze(0)

        noc_in = torch.cat([p_tilde, s_exp, e_exp], dim=1)
        q = 0.5 * self.noc_mlp(noc_in)  # canonical [-0.5, 0.5]^3

        w_in = torch.cat([e_exp, s_exp, mask_probs.unsqueeze(1), q, p_tilde], dim=1)
        weights = self.weight_mlp(w_in).squeeze(1)

        return {
            "shape_code": e_i,
            "scale": scale,
            "t_init": t_init,
            "q": q,
            "weights": weights,
        }

    def solve_alignment(
        self,
        q: torch.Tensor,
        points_p: torch.Tensor,
        weights: torch.Tensor,
        scale: torch.Tensor,
    ) -> Dict[str, torch.Tensor]:
        return weighted_procrustes(q, points_p, weights, scale)


class NOCPredictionService:
    """
    Dự đoán Normalized Object Coordinates (NOC) trong unit cube [-0.5, 0.5]^3 cho vùng case_mask.
    Báo rõ nếu chưa có trained weights; không trả NOC ngẫu nhiên làm kết quả hợp lệ.
    """

    def __init__(self, weights_path: Optional[str] = None, device: Optional[str] = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.weights_path = weights_path
        self.trained = bool(weights_path and os.path.isfile(weights_path))
        self.model: Optional[ROCANOCAlignmentNetwork] = None
        if self.trained:
            self.load_weights(weights_path)

    def load_weights(self, weights_path: str):
        model = ROCANOCAlignmentNetwork().to(self.device)
        state = torch.load(weights_path, map_location=self.device)
        model.load_state_dict(state)
        model.eval()
        self.model = model
        self.weights_path = weights_path
        self.trained = True

    def training_status(self) -> Dict[str, Any]:
        return {
            "component": "NOCPredictionService (ROCA NOC + Weight MLP)",
            "trained": self.trained,
            "weights_path": self.weights_path if self.trained else None,
            "note": (
                "NOC alignment weights loaded."
                if self.trained
                else "Chưa có checkpoint NOC được huấn luyện (noc_alignment_model.pth); "
                "không dự đoán NOC cho vùng điện thoại/nền hoặc sinh NOC giả."
            ),
        }

    def predict_for_case_points(
        self,
        feat_d: torch.Tensor,
        case_mask: np.ndarray,
        pixels_uv: torch.Tensor,
        points_p: torch.Tensor,
        noc_vis_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self.trained or self.model is None:
            return {
                "status": "untrained_model",
                "trained": False,
                "q": None,
                "weights": None,
                "scale": None,
                "t_init": None,
                "shape_code": None,
                "note": "NOC Prediction model chưa được huấn luyện.",
            }

        if points_p.shape[0] < 6:
            return {
                "status": "insufficient_data",
                "trained": True,
                "note": "Số điểm 3D trong case_mask quá ít (< 6 điểm).",
            }

        roi_feat = F.interpolate(feat_d, size=(32, 32), mode="bilinear", align_corners=False)
        mask_t = torch.from_numpy((case_mask > 0).astype(np.float32)).unsqueeze(0).unsqueeze(0).to(self.device)
        roi_mask = F.interpolate(mask_t, size=(32, 32), mode="nearest")

        with torch.no_grad():
            e_i = self.model.aggregator(roi_feat, roi_mask).squeeze(0)
            mask_probs = torch.ones(points_p.shape[0], device=self.device, dtype=torch.float32)
            out = self.model.predict_noc_and_weights(e_i, points_p.to(self.device), mask_probs)

        if noc_vis_path:
            os.makedirs(os.path.dirname(noc_vis_path), exist_ok=True)
            h, w = case_mask.shape[:2]
            vis = np.zeros((h, w, 3), dtype=np.uint8)
            q_np = np.clip((out["q"].cpu().numpy() + 0.5) * 255.0, 0, 255).astype(np.uint8)
            uv_np = pixels_uv.cpu().numpy().astype(int)
            for (u, v), rgb in zip(uv_np, q_np):
                if 0 <= v < h and 0 <= u < w:
                    cv2.circle(vis, (u, v), 2, (int(rgb[2]), int(rgb[1]), int(rgb[0])), -1)
            cv2.imwrite(noc_vis_path, vis)

        return {
            "status": "ok",
            "trained": True,
            **out,
            "noc_map_path": noc_vis_path,
        }

