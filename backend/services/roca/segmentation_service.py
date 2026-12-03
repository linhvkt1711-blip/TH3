import os
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision.models.detection import maskrcnn_resnet50_fpn


class CaseSemanticSegNet(nn.Module):
    """
    Train-once lightweight encoder-decoder segmenting:
      0 = background, 1 = case_surface, 2 = phone_body_or_camera
    """

    def __init__(self, num_classes: int = 3):
        super().__init__()
        self.enc1 = nn.Sequential(
            nn.Conv2d(3, 16, 3, padding=1),
            nn.BatchNorm2d(16),
            nn.ReLU(inplace=True),
            nn.Conv2d(16, 16, 3, padding=1),
            nn.ReLU(inplace=True),
        )
        self.enc2 = nn.Sequential(
            nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
        )
        self.enc3 = nn.Sequential(
            nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
        )
        self.up2 = nn.ConvTranspose2d(64, 32, kernel_size=2, stride=2)
        self.dec2 = nn.Sequential(nn.Conv2d(64, 32, 3, padding=1), nn.ReLU(inplace=True))
        self.up1 = nn.ConvTranspose2d(32, 16, kernel_size=2, stride=2)
        self.head = nn.Sequential(
            nn.Conv2d(32, 16, 3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(16, num_classes, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        e1 = self.enc1(x)
        e2 = self.enc2(e1)
        e3 = self.enc3(e2)
        d2 = self.dec2(torch.cat([self.up2(e3), e2], dim=1))
        out = self.head(torch.cat([self.up1(d2), e1], dim=1))
        return out


class CaseSegmentationService:
    """
    Phân đoạn ảnh ốp lắp trên điện thoại thành:
      - phone_body_mask
      - case_mask
      - camera_mask
      - button_mask
      - port_mask
      - background_mask
      - visible_boundary_mask

    Lưu ý trung thực: Mask R-CNN COCO chỉ phân biệt lớp 'cell phone' tổng quát,
    chưa có nhãn tách riêng bề mặt điện thoại vs bề mặt ốp trừ khi load custom weights.
    Khi chưa có custom weights, service tách vùng camera/viền/thân bằng hình học + biên
    và ghi rõ segmentation_status='heuristic_untrained_case_head' để Admin kiểm tra.
    """

    COCO_CELL_PHONE_LABEL = 77

    def __init__(self, weights_path: Optional[str] = None, device: Optional[str] = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.weights_path = weights_path
        self.custom_case_head_trained = bool(weights_path and os.path.isfile(weights_path))
        self._maskrcnn = None
        self._seg_net: Optional[CaseSemanticSegNet] = None
        if self.custom_case_head_trained:
            self.load_weights(weights_path)

    def load_weights(self, weights_path: str):
        net = CaseSemanticSegNet(num_classes=3).to(self.device)
        net.load_state_dict(torch.load(weights_path, map_location=self.device))
        net.eval()
        self._seg_net = net
        self.weights_path = weights_path
        self.custom_case_head_trained = True

    def _get_maskrcnn(self):
        if self._maskrcnn is None:
            try:
                model = maskrcnn_resnet50_fpn(weights="DEFAULT")
                model.to(self.device)
                model.eval()
                self._maskrcnn = model
            except Exception:
                self._maskrcnn = False
        return self._maskrcnn if self._maskrcnn is not False else None

    def training_status(self) -> Dict[str, Any]:
        return {
            "component": "CaseSegmentationService (Phone vs Case Instance Head)",
            "trained": self.custom_case_head_trained,
            "weights_path": self.weights_path if self.custom_case_head_trained else None,
            "note": (
                "Custom phone/case segmentation weights loaded."
                if self.custom_case_head_trained
                else "Chưa có checkpoint huấn luyện tách riêng case_mask vs phone_body_mask; "
                "đang dùng Mask R-CNN COCO + phân tách hình học camera/viền (cần Admin review)."
            ),
        }

    def segment_image(
        self,
        image_bgr: np.ndarray,
        bbox: Optional[List[int]] = None,
        view_type: str = "Rear",
        output_dir: Optional[str] = None,
        file_prefix: str = "img",
        use_pretrained_maskrcnn: bool = False,
    ) -> Dict[str, Any]:
        h, w = image_bgr.shape[:2]
        foreground_mask = np.zeros((h, w), dtype=np.uint8)
        used_maskrcnn = False

        if self._seg_net is not None and self.custom_case_head_trained:
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (160, 160))
            t = torch.from_numpy(resized).permute(2, 0, 1).float().unsqueeze(0).to(self.device) / 255.0
            with torch.no_grad():
                logits = self._seg_net(t)
                logits_full = F.interpolate(logits, size=(h, w), mode="bilinear", align_corners=False)
                pred_cls = torch.argmax(logits_full, dim=1).squeeze(0).cpu().numpy()
            nn_fg = ((pred_cls == 1) | (pred_cls == 2)).astype(np.uint8) * 255
            if np.sum(nn_fg > 0) > h * w * 0.04:
                foreground_mask = nn_fg
                nn_phone = (pred_cls == 2).astype(np.uint8) * 255
                if np.any(nn_phone > 0):
                    # Store neural phone/camera cue to refine phone_body_mask below
                    self._last_nn_phone = nn_phone
                else:
                    self._last_nn_phone = None
            else:
                self._last_nn_phone = None
        else:
            self._last_nn_phone = None

        if use_pretrained_maskrcnn and not np.any(foreground_mask):
            model = self._get_maskrcnn()
            if model is not None:
                rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
                tensor = torch.from_numpy(rgb).permute(2, 0, 1).float().to(self.device) / 255.0
                with torch.no_grad():
                    preds = model([tensor])[0]
                labels = preds["labels"].cpu().numpy()
                scores = preds["scores"].cpu().numpy()
                masks = preds["masks"].cpu().numpy()
                best_idx = None
                best_score = 0.0
                for i, (lbl, sc) in enumerate(zip(labels, scores)):
                    if int(lbl) == self.COCO_CELL_PHONE_LABEL and float(sc) > 0.45 and float(sc) > best_score:
                        best_score = float(sc)
                        best_idx = i
                if best_idx is not None:
                    foreground_mask = (masks[best_idx, 0] > 0.5).astype(np.uint8) * 255
                    used_maskrcnn = True

        if not np.any(foreground_mask):
            # GrabCut / contour foreground isolation inside detected bounding box
            rect = None
            if bbox and len(bbox) == 4:
                x1, y1, x2, y2 = [int(v) for v in bbox]
                x1, y1 = max(1, x1), max(1, y1)
                x2, y2 = min(w - 2, x2), min(h - 2, y2)
                if x2 > x1 + 10 and y2 > y1 + 10:
                    rect = (x1, y1, x2 - x1, y2 - y1)
            if rect is None:
                rect = (max(1, int(w * 0.08)), max(1, int(h * 0.06)), max(10, int(w * 0.84)), max(10, int(h * 0.88)))

            try:
                gc_mask = np.zeros((h, w), np.uint8)
                bgd = np.zeros((1, 65), np.float64)
                fgd = np.zeros((1, 65), np.float64)
                cv2.grabCut(image_bgr, gc_mask, rect, bgd, fgd, 2, cv2.GC_INIT_WITH_RECT)
                fg = np.where((gc_mask == 2) | (gc_mask == 0), 0, 255).astype(np.uint8)
                if np.sum(fg > 0) > h * w * 0.04:
                    foreground_mask = fg
                else:
                    foreground_mask[rect[1]:rect[1] + rect[3], rect[0]:rect[0] + rect[2]] = 255
            except Exception:
                foreground_mask[rect[1]:rect[1] + rect[3], rect[0]:rect[0] + rect[2]] = 255

        # Separate camera cutout / screen / ports / buttons from case body
        camera_mask = np.zeros((h, w), dtype=np.uint8)
        phone_body_mask = np.zeros((h, w), dtype=np.uint8)
        button_mask = np.zeros((h, w), dtype=np.uint8)
        port_mask = np.zeros((h, w), dtype=np.uint8)

        ys, xs = np.where(foreground_mask > 0)
        if len(xs) > 0:
            fx1, fx2 = int(xs.min()), int(xs.max())
            fy1, fy2 = int(ys.min()), int(ys.max())
            fw, fh = max(1, fx2 - fx1), max(1, fy2 - fy1)

            gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
            if view_type in ("Rear", "Angled", "CameraCloseUp"):
                # Detect dark/high-contrast camera island in upper region to exclude phone camera lenses from case_mask
                cam_y2 = fy1 + int(fh * 0.42)
                cam_x1 = fx1 + int(fw * 0.05)
                cam_x2 = fx1 + int(fw * 0.55)
                roi = gray[fy1:cam_y2, cam_x1:cam_x2]
                if roi.size > 0:
                    _, dark = cv2.threshold(cv2.medianBlur(roi, 5), 85, 255, cv2.THRESH_BINARY_INV)
                    cnts, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    for c in cnts:
                        area = cv2.contourArea(c)
                        if (fw * fh * 0.015) <= area <= (fw * fh * 0.25):
                            bx, by, bw, bh = cv2.boundingRect(c)
                            camera_mask[fy1 + by:fy1 + by + bh, cam_x1 + bx:cam_x1 + bx + bw] = 255
                    camera_mask = cv2.bitwise_and(camera_mask, foreground_mask)
                    phone_body_mask = camera_mask.copy()
            elif view_type == "Front":
                # Front view: inner rectangle is phone screen, outer rim is case lip
                pad_x = max(2, int(fw * 0.06))
                pad_y = max(2, int(fh * 0.04))
                phone_body_mask[fy1 + pad_y:max(fy1 + pad_y, fy2 - pad_y), fx1 + pad_x:max(fx1 + pad_x, fx2 - pad_x)] = 255
                phone_body_mask = cv2.bitwise_and(phone_body_mask, foreground_mask)
            elif view_type in ("Left", "Right", "ButtonCloseUp"):
                # Side view: button protrusion region along upper-middle side
                by1, by2 = fy1 + int(fh * 0.18), fy1 + int(fh * 0.45)
                button_mask[by1:by2, fx1:fx2] = foreground_mask[by1:by2, fx1:fx2]
            elif view_type in ("Bottom", "PortCloseUp"):
                px1, px2 = fx1 + int(fw * 0.35), fx1 + int(fw * 0.65)
                port_mask[fy1:fy2, px1:px2] = foreground_mask[fy1:fy2, px1:px2]

        case_mask = cv2.bitwise_and(foreground_mask, cv2.bitwise_not(phone_body_mask))
        if getattr(self, "_last_nn_phone", None) is not None and not np.any(phone_body_mask):
            phone_body_mask = cv2.bitwise_and(self._last_nn_phone, foreground_mask)
            case_mask = cv2.bitwise_and(foreground_mask, cv2.bitwise_not(phone_body_mask))
        background_mask = cv2.bitwise_not(foreground_mask)
        kernel = np.ones((5, 5), np.uint8)
        visible_boundary_mask = cv2.morphologyEx(case_mask, cv2.MORPH_GRADIENT, kernel)

        masks = {
            "phone_body_mask": phone_body_mask,
            "case_mask": case_mask,
            "camera_mask": camera_mask,
            "button_mask": button_mask,
            "port_mask": port_mask,
            "background_mask": background_mask,
            "visible_boundary_mask": visible_boundary_mask,
        }

        saved_paths: Dict[str, str] = {}
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            for name, m in masks.items():
                fname = f"{file_prefix}_{name}.png"
                fpath = os.path.join(output_dir, fname)
                cv2.imwrite(fpath, m)
                saved_paths[name] = fpath

        return {
            "masks": masks,
            "saved_paths": saved_paths,
            "used_maskrcnn": used_maskrcnn,
            "custom_case_head_trained": self.custom_case_head_trained,
            "segmentation_status": (
                "Completed" if self.custom_case_head_trained else "HeuristicUntrained"
            ),
            "case_pixel_ratio": round(float(np.mean(case_mask > 0)), 4),
            "phone_pixel_ratio": round(float(np.mean(phone_body_mask > 0)), 4),
        }

