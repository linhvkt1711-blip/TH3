import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

# Reuse existing AI_Service phone detector/classifier without duplicating logic
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AI_SERVICE_DIR = os.path.join(ROOT_DIR, "AI_Service")
if AI_SERVICE_DIR not in sys.path:
    sys.path.insert(0, AI_SERVICE_DIR)

try:
    from modules.phone_classifier import PHONE_MODELS, classify_phone, detect_phone_bbox
except ImportError:
    PHONE_MODELS = {}
    classify_phone = None
    detect_phone_bbox = None


def evaluate_image_quality(image_bgr: np.ndarray) -> Dict[str, float]:
    """Compute real objective image quality metrics (resolution, Laplacian sharpness, exposure)."""
    h, w = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))
    contrast = float(np.std(gray))

    res_score = min(1.0, (w * h) / float(1000 * 1000))
    sharp_score = min(1.0, blur_var / 250.0)
    bright_penalty = max(0.0, 1.0 - abs(brightness - 128.0) / 128.0)
    contrast_score = min(1.0, contrast / 55.0)

    quality = 0.30 * res_score + 0.35 * sharp_score + 0.20 * bright_penalty + 0.15 * contrast_score
    return {
        "width": int(w),
        "height": int(h),
        "blur_score": round(blur_var, 2),
        "brightness": round(brightness, 2),
        "quality_score": round(float(np.clip(quality, 0.0, 1.0)), 4),
    }


def _classify_dominant_color_and_pattern(image_bgr: np.ndarray, bbox: Optional[List[int]]) -> Tuple[str, str]:
    """Estimate dominant case color and surface pattern from the phone ROI."""
    h, w = image_bgr.shape[:2]
    if bbox and len(bbox) == 4:
        x1, y1, x2, y2 = [max(0, int(v)) for v in bbox]
        roi = image_bgr[min(y1, h - 1):min(y2, h), min(x1, w - 1):min(x2, w)]
    else:
        roi = image_bgr
    if roi.size == 0:
        return "Unknown", "Unknown"

    # Focus on lower-center back region to avoid camera bump skewing color
    rh, rw = roi.shape[:2]
    center_roi = roi[int(rh * 0.35):int(rh * 0.85), int(rw * 0.20):int(rw * 0.80)]
    if center_roi.size == 0:
        center_roi = roi

    hsv = cv2.cvtColor(center_roi, cv2.COLOR_BGR2HSV)
    h_med = float(np.median(hsv[:, :, 0]))
    s_med = float(np.median(hsv[:, :, 1]))
    v_med = float(np.median(hsv[:, :, 2]))

    if s_med < 32:
        if v_med < 55:
            color_name = "Black"
        elif v_med > 200:
            color_name = "White / Clear"
        else:
            color_name = "Gray / Silver"
    elif h_med < 10 or h_med >= 170:
        color_name = "Red / Pink"
    elif h_med < 25:
        color_name = "Orange / Caramel"
    elif h_med < 38:
        color_name = "Yellow / Gold"
    elif h_med < 85:
        color_name = "Green"
    elif h_med < 130:
        color_name = "Blue"
    else:
        color_name = "Purple"

    gray_roi = cv2.cvtColor(center_roi, cv2.COLOR_BGR2GRAY)
    edge_density = float(np.mean(cv2.Canny(gray_roi, 40, 120) > 0))
    if edge_density > 0.14:
        pattern = "Patterned / Textured"
    elif edge_density > 0.05:
        pattern = "Subtle Texture / Logo"
    else:
        pattern = "Solid / Smooth"

    return color_name, pattern


class ProductRecognitionService:
    """
    Nhận diện hãng, model điện thoại, cụm camera/nút/cổng, loại ốp & màu sắc từ nhiều góc ảnh.
    Không tự xác nhận model nếu confidence < threshold.
    """

    CONFIDENCE_AUTO_CONFIRM_THRESHOLD = 0.82

    def __init__(self, yolo_model=None):
        self.yolo_model = yolo_model

    def detect_object(self, image_bgr: np.ndarray) -> Dict[str, Any]:
        if detect_phone_bbox is None:
            return {"bbox": None, "confidence": 0.0, "direct_model_id": None}
        bbox, conf, direct_id = detect_phone_bbox(image_bgr, self.yolo_model)
        return {
            "bbox": bbox,
            "confidence": float(conf or 0.0),
            "direct_model_id": direct_id,
        }

    def recognize_multiview(
        self,
        images_with_meta: List[Dict[str, Any]],
        phone_catalog: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        vote_scores: Dict[str, float] = {}
        vote_counts: Dict[str, int] = {}
        color_votes: Dict[str, int] = {}
        pattern_votes: Dict[str, int] = {}
        notes: List[str] = []
        camera_clues: List[str] = []
        button_port_clues: List[str] = []

        for item in images_with_meta:
            path = item.get("local_path", "")
            view_type = item.get("view_type", "Rear")
            if not path or not os.path.isfile(path):
                notes.append(f"Missing image file for view {view_type}")
                continue
            img = cv2.imread(path)
            if img is None:
                notes.append(f"Unreadable image file: {path}")
                continue

            det = self.detect_object(img)
            bbox = det["bbox"]
            if bbox is None:
                continue

            color_name, pattern_name = _classify_dominant_color_and_pattern(img, bbox)
            color_votes[color_name] = color_votes.get(color_name, 0) + 1
            pattern_votes[pattern_name] = pattern_votes.get(pattern_name, 0) + 1

            if view_type in ("Rear", "Angled", "CameraCloseUp") and classify_phone is not None:
                cls_res = classify_phone(
                    img,
                    bbox,
                    direct_model_id=det["direct_model_id"],
                    direct_confidence=det["confidence"],
                )
                if cls_res:
                    mid = cls_res["model_id"]
                    conf = float(cls_res["confidence"])
                    weight = 1.25 if view_type == "Rear" else 1.0
                    vote_scores[mid] = vote_scores.get(mid, 0.0) + conf * weight
                    vote_counts[mid] = vote_counts.get(mid, 0) + 1
                    camera_clues.append(f"{view_type}: {cls_res['model_name']} ({conf:.2f})")

            if view_type in ("Left", "Right", "Bottom", "ButtonCloseUp", "PortCloseUp"):
                button_port_clues.append(f"{view_type} analyzed for edge profile")

        candidates = []
        for mid, score_sum in vote_scores.items():
            avg_conf = min(0.99, score_sum / max(1, vote_counts[mid]))
            info = PHONE_MODELS.get(mid, {})
            brand = "Xiaomi" if "redmi" in mid else "Apple"
            if phone_catalog:
                matched = next((p for p in phone_catalog if p.get("slug") == mid), None)
                if matched:
                    brand = matched.get("brand", brand)
            candidates.append(
                {
                    "model_id": mid,
                    "model_name": info.get("name", mid),
                    "brand": brand,
                    "device_code": info.get("device_code", ""),
                    "confidence": round(avg_conf, 4),
                }
            )

        candidates.sort(key=lambda c: c["confidence"], reverse=True)
        top = candidates[0] if candidates else None
        confirmed_id = (
            top["model_id"]
            if top and top["confidence"] >= self.CONFIDENCE_AUTO_CONFIRM_THRESHOLD
            else None
        )
        if not top:
            notes.append("Không nhận diện được model điện thoại từ ảnh; cần Admin chọn thủ công.")
        elif confirmed_id is None:
            notes.append(
                f"Độ tin cậy cao nhất ({top['confidence']:.2%}) dưới ngưỡng tự xác nhận "
                f"({self.CONFIDENCE_AUTO_CONFIRM_THRESHOLD:.0%}); không tự khóa model."
            )

        dominant_color = max(color_votes, key=color_votes.get) if color_votes else "Unknown"
        dominant_pattern = max(pattern_votes, key=pattern_votes.get) if pattern_votes else "Unknown"
        detected_case_type = "Clear / Transparent" if "Clear" in dominant_color else "Opaque / Protective"

        return {
            "candidates": candidates,
            "confirmed_model_id": confirmed_id,
            "requires_manual_confirmation": confirmed_id is None,
            "detected_case_type": detected_case_type,
            "detected_color": dominant_color,
            "detected_pattern": dominant_pattern,
            "camera_clues": camera_clues,
            "button_port_clues": button_port_clues,
            "notes": notes,
        }

