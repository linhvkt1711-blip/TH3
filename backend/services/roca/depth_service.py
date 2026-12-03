import os
from typing import Any, Dict, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision.models import resnet50
from torchvision.ops import FeaturePyramidNetwork


def masked_berhu_loss(pred: torch.Tensor, target: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """
    Masked reverse Huber (berHu) loss from ROCA Section 3.2.
    pred, target, mask: [B, 1, H, W]
    """
    valid = mask.bool() & torch.isfinite(target) & (target > 0)
    if not torch.any(valid):
        return pred.sum() * 0.0

    diff = torch.abs(pred[valid] - target[valid])
    c = 0.2 * diff.max().detach().clamp(min=1e-6)
    l1 = diff
    l2 = (diff * diff + c * c) / (2.0 * c)
    loss = torch.where(diff <= c, l1, l2)
    return loss.mean()


class MultiScaleFeatureFusion(nn.Module):
    """MFF module concatenating four FPN levels and producing depth feature map F^d."""

    def __init__(self, in_channels: int = 256, out_channels: int = 128):
        super().__init__()
        self.proj = nn.ModuleList(
            [
                nn.Sequential(
                    nn.Conv2d(in_channels, out_channels // 4, kernel_size=3, padding=1),
                    nn.ReLU(inplace=True),
                )
                for _ in range(4)
            ]
        )
        self.fuse = nn.Sequential(
            nn.Conv2d(out_channels, out_channels, kernel_size=3, padding=1),
            nn.ReLU(inplace=True),
        )

    def forward(self, fpn_feats: Dict[str, torch.Tensor]) -> torch.Tensor:
        keys = list(fpn_feats.keys())[:4]
        target_h, target_w = fpn_feats[keys[0]].shape[-2:]
        upsampled = []
        for idx, k in enumerate(keys):
            feat = self.proj[idx](fpn_feats[k])
            if feat.shape[-2:] != (target_h, target_w):
                feat = F.interpolate(feat, size=(target_h, target_w), mode="bilinear", align_corners=False)
            upsampled.append(feat)
        return self.fuse(torch.cat(upsampled, dim=1))


class ROCADepthEstimator(nn.Module):
    """
    ResNet-50-FPN + Multi-scale Feature Fusion (MFF) + PixelShuffle depth head (ROCA Section 3.2).
    """

    def __init__(self, pretrained_backbone: bool = False):
        super().__init__()
        backbone = resnet50(weights="DEFAULT" if pretrained_backbone else None)
        self.stem = nn.Sequential(backbone.conv1, backbone.bn1, backbone.relu, backbone.maxpool)
        self.layer1 = backbone.layer1
        self.layer2 = backbone.layer2
        self.layer3 = backbone.layer3
        self.layer4 = backbone.layer4

        self.fpn = FeaturePyramidNetwork([256, 512, 1024, 2048], 256)
        self.mff = MultiScaleFeatureFusion(256, 128)
        self.depth_head = nn.Sequential(
            nn.Conv2d(128, 64, kernel_size=3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(64, 16, kernel_size=3, padding=1),
            nn.PixelShuffle(4),
            nn.Softplus(),
        )

    def forward(self, x: torch.Tensor):
        c1 = self.layer1(self.stem(x))
        c2 = self.layer2(c1)
        c3 = self.layer3(c2)
        c4 = self.layer4(c3)
        fpn_feats = self.fpn({"0": c1, "1": c2, "2": c3, "3": c4})
        feat_d = self.mff(fpn_feats)
        depth = self.depth_head(feat_d)
        if depth.shape[-2:] != x.shape[-2:]:
            depth = F.interpolate(depth, size=x.shape[-2:], mode="bilinear", align_corners=False)
        return depth, feat_d


class DepthEstimationService:
    """
    Quản lý suy luận Dense Depth Map (mét).
    Không sử dụng depth giả để báo thành công khi chưa có checkpoint đã huấn luyện.
    """

    def __init__(self, weights_path: Optional[str] = None, device: Optional[str] = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.weights_path = weights_path
        self.trained = bool(weights_path and os.path.isfile(weights_path))
        self.model: Optional[ROCADepthEstimator] = None
        if self.trained:
            self.load_weights(weights_path)

    def load_weights(self, weights_path: str):
        model = ROCADepthEstimator(pretrained_backbone=False).to(self.device)
        state = torch.load(weights_path, map_location=self.device)
        model.load_state_dict(state)
        model.eval()
        self.model = model
        self.weights_path = weights_path
        self.trained = True

    def training_status(self) -> Dict[str, Any]:
        return {
            "component": "DepthEstimationService (ResNet50-FPN + MFF)",
            "trained": self.trained,
            "weights_path": self.weights_path if self.trained else None,
            "note": (
                "Metric depth checkpoint loaded."
                if self.trained
                else "Chưa có checkpoint depth được huấn luyện (depth_model.pth). "
                "Cần huấn luyện hoặc cung cấp depth map thực trước khi căn chỉnh tự động."
            ),
        }

    def infer_depth(self, image_bgr: np.ndarray, output_vis_path: Optional[str] = None) -> Dict[str, Any]:
        if not self.trained or self.model is None:
            return {
                "status": "untrained_model",
                "trained": False,
                "depth": None,
                "features_d": None,
                "depth_map_url": None,
                "note": "Depth estimation model chưa có weights huấn luyện; không tạo depth giả.",
            }

        h, w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (224, 224))
        tensor = torch.from_numpy(resized).permute(2, 0, 1).float().unsqueeze(0).to(self.device) / 255.0

        with torch.no_grad():
            depth_t, feat_d = self.model(tensor)
            depth_full = F.interpolate(depth_t, size=(h, w), mode="bilinear", align_corners=False)

        depth_np = depth_full.squeeze().cpu().numpy()
        if output_vis_path:
            os.makedirs(os.path.dirname(output_vis_path), exist_ok=True)
            d_min, d_max = float(np.min(depth_np)), float(np.max(depth_np))
            norm = ((depth_np - d_min) / max(1e-6, d_max - d_min) * 255.0).astype(np.uint8)
            vis = cv2.applyColorMap(norm, cv2.COLORMAP_INFERNO)
            cv2.imwrite(output_vis_path, vis)

        return {
            "status": "ok",
            "trained": True,
            "depth": depth_full.squeeze(0).squeeze(0),  # [H, W] tensor
            "features_d": feat_d,
            "depth_map_path": output_vis_path,
            "min_depth_m": round(float(np.min(depth_np)), 4),
            "max_depth_m": round(float(np.max(depth_np)), 4),
        }

