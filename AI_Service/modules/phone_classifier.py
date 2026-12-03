# AI_Service/modules/phone_classifier.py
import os
import sys
try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except ImportError:
    cv2 = None
    np = None
import re

PHONE_MODELS = {
    "iphone-x": {
        "id": "iphone-x",
        "name": "iPhone X / Xs (iPhone 10)",
        "device_code": "IPX01",
        "case_model_url": "/models/cases/iphone-x/scene.gltf"
    },
    "iphone-11": {
        "id": "iphone-11",
        "name": "iPhone 11",
        "device_code": "IP11",
        "case_model_url": ""
    },
    "iphone-11-prm": {
        "id": "iphone-11-prm",
        "name": "iPhone 11 Pro Max",
        "device_code": "IP11PM",
        "case_model_url": ""
    },
    "iphone-12": {
        "id": "iphone-12",
        "name": "iPhone 12",
        "device_code": "IP12",
        "case_model_url": ""
    },
    "iphone-12-prm": {
        "id": "iphone-12-prm",
        "name": "iPhone 12 Pro Max",
        "device_code": "IP12PM",
        "case_model_url": ""
    },
    "iphone-13": {
        "id": "iphone-13",
        "name": "iPhone 13",
        "device_code": "IP13",
        "case_model_url": ""
    },
    "iphone-13-prm": {
        "id": "iphone-13-prm",
        "name": "iPhone 13 Pro Max",
        "device_code": "IP13PM",
        "case_model_url": ""
    },
    "iphone-14-prm": {
        "id": "iphone-14-prm",
        "name": "iPhone 14 Pro Max",
        "device_code": "IP14PM",
        "case_model_url": ""
    },
    "iphone-15-pro": {
        "id": "iphone-15-pro",
        "name": "iPhone 15 Pro",
        "device_code": "IP01",
        "case_model_url": ""
    },
    "iphone-16-pro-max": {
        "id": "iphone-16-pro-max",
        "name": "iPhone 16 Pro Max",
        "device_code": "IP05",
        "case_model_url": ""
    },
    "iphone-17-prm": {
        "id": "iphone-17-prm",
        "name": "iPhone 17 Pro Max",
        "device_code": "IP17PM",
        "case_model_url": ""
    },
    "iphone-18-prm": {
        "id": "iphone-18-prm",
        "name": "iPhone 18 Pro Max",
        "device_code": "IP18PM",
        "case_model_url": ""
    },
    "redmi-note-10-pro": {
        "id": "redmi-note-10-pro",
        "name": "Xiaomi Redmi Note 10 Pro",
        "device_code": "RMN10P",
        "case_model_url": ""
    }
}

REFERENCE_TEMPLATES = []
_ORB_DETECTOR = None

def _get_orb():
    global _ORB_DETECTOR
    if _ORB_DETECTOR is None and cv2 is not None:
        _ORB_DETECTOR = cv2.ORB_create(nfeatures=400)
    return _ORB_DETECTOR

def _extract_top_camera_orb(bgr_img):
    """Trích xuất ORB descriptors ở nửa trên (vùng camera) để kháng nứt/bể phần lưng dưới."""
    orb = _get_orb()
    if orb is None or bgr_img is None or bgr_img.size == 0:
        return None
    h, w = bgr_img.shape[:2]
    tw = 320
    th = max(60, int(tw * (h / float(max(1, w)))))
    resized = cv2.resize(bgr_img, (tw, th), interpolation=cv2.INTER_AREA)
    top_roi = resized[0:int(th * 0.52), :]
    gray = cv2.cvtColor(top_roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.medianBlur(gray, 3)  # Giảm nhiễu vết nứt mảnh
    _, des = orb.detectAndCompute(gray, None)
    return des

def _build_template_entry(fname, model_id, im):
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (64, 64))
    orb_des = _extract_top_camera_orb(im)
    return (fname, model_id, hist, small, orb_des)

def init_reference_templates():
    global REFERENCE_TEMPLATES
    if REFERENCE_TEMPLATES:
        return
    ref_mapping = {
        "Iphone X (2).jpg": "iphone-x",
        "iphone x.jpg": "iphone-x",
        "iPhone 11.jpg": "iphone-11",
        "iPhone 11 Pro Max.jpg": "iphone-11-prm",
        "iPhone 12.jpg": "iphone-12",
        "iPhone 12 Pro Max.jpg": "iphone-12-prm",
        "iPhone 12 Pro Max (2).jpg": "iphone-12-prm",
        "iphone 13.jpg": "iphone-13",
        "iphone 13 (1).jpg": "iphone-13",
        "iPhone 13 (2).jpg": "iphone-13",
        "iphone 13 pro max.jpg": "iphone-13-prm",
        "iphone 14 pro max.png": "iphone-14-prm",
        "iphone 15 pro.jpg": "iphone-15-pro",
        "iPhone 15.jpg": "iphone-15-pro",
        "iPhone 16 Pro Max.jpg": "iphone-16-pro-max",
        "iPhone 16.jpg": "iphone-16-pro-max",
        "iphone 17 pro max.png": "iphone-17-prm",
        "iphone 18 pro max.png": "iphone-18-prm",
        "iphone 18 pro.png": "iphone-18-prm"
    }
    extracted_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "user_uploaded_extracted")
    if os.path.exists(extracted_dir):
        for fname, model_id in ref_mapping.items():
            p = os.path.join(extracted_dir, fname)
            if os.path.exists(p):
                im = cv2.imread(p)
                if im is not None:
                    REFERENCE_TEMPLATES.append(_build_template_entry(fname, model_id, im))

        # Tự động nạp thêm ảnh mẫu Redmi Note 10 Pro nếu có trong user_uploaded_extracted/ hoặc thư mục con redmi-note-10-pro/
        extra_dirs = [
            (extracted_dir, lambda f: "redmi" in f.lower()),
            (os.path.join(extracted_dir, "redmi-note-10-pro"), lambda f: f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
        ]
        for folder, pred in extra_dirs:
            if os.path.isdir(folder):
                for fname in os.listdir(folder):
                    if pred(fname) and fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                        p = os.path.join(folder, fname)
                        im = cv2.imread(p)
                        if im is not None:
                            REFERENCE_TEMPLATES.append(_build_template_entry(fname, "redmi-note-10-pro", im))

def match_reference_template(image):
    init_reference_templates()
    if not REFERENCE_TEMPLATES:
        return None, 0.0

    try:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
        test_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        test_small = cv2.resize(test_gray, (64, 64))
        test_orb_des = _extract_top_camera_orb(image)
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False) if test_orb_des is not None else None

        best_score = -1.0
        best_id = None
        for _, mid, ref_hist, ref_small, ref_orb_des in REFERENCE_TEMPLATES:
            color_sim = cv2.compareHist(hist, ref_hist, cv2.HISTCMP_CORREL)
            shape_sim = cv2.matchTemplate(test_small, ref_small, cv2.TM_CCOEFF_NORMED)[0][0]
            total_score = 0.5 * color_sim + 0.5 * shape_sim

            # Nếu ảnh bị nứt/bể phần dưới, ORB ở vùng camera trên vẫn cứu được điểm khớp cục bộ
            if bf is not None and ref_orb_des is not None and len(ref_orb_des) >= 10 and len(test_orb_des) >= 10:
                try:
                    knn = bf.knnMatch(test_orb_des, ref_orb_des, k=2)
                    good = [m for pair in knn if len(pair) == 2 for m, n in [pair] if m.distance < 0.75 * n.distance]
                    orb_score = min(1.0, len(good) / 28.0)
                    if orb_score > 0.45:
                        total_score = max(total_score, 0.30 * color_sim + 0.70 * orb_score)
                except Exception:
                    pass

            if total_score > best_score:
                best_score = total_score
                best_id = mid

        if best_score >= 0.70:
            return best_id, best_score
    except Exception as e:
        print(f"Lỗi match template: {e}")

    return None, 0.0

GENERIC_PHONE_LABELS = {
    "cellphone", "mobilephone", "smartphone", "phone", "remote", "laptop", "book"
}

def detect_phone_bbox(image, yolo_model=None):
    """
    Phát hiện vị trí điện thoại trong ảnh.
    Hỗ trợ:
    1. Nếu yolo_model là custom weights đã train dòng máy:
       Trả về bounding box và class_id trực tiếp với độ chính xác cao.
    2. Nếu yolo_model là weights gốc COCO:
       Tìm box nhãn 'cell phone' / 'remote' với threshold tối ưu.
    3. Fallback Contour detection ở giữa khung hình.
    4. Fallback khung ngắm trung tâm nếu camera chụp góc hẹp.

    Trả về: (best_box, best_conf, recognized_model_id)
    """
    h, w = image.shape[:2]
    best_box = None
    best_conf = 0.0
    recognized_model_id = None

    if yolo_model is not None:
        try:
            # Ngưỡng 0.15 giúp bắt nhạy cả ảnh camera thực tế và ảnh tải lên
            results = yolo_model(image, conf=0.15, verbose=False)
            if results and len(results[0].boxes) > 0:
                boxes = results[0].boxes
                names = results[0].names
                candidates = []

                for i in range(len(boxes)):
                    cls_id = int(boxes.cls[i].item())
                    name = names.get(cls_id, "") if isinstance(names, dict) else names[cls_id]
                    norm_name = str(name).lower().strip()
                    conf = float(boxes.conf[i].item())
                    xyxy = [int(v) for v in boxes.xyxy[i].tolist()]
                    bx1, by1, bx2, by2 = xyxy
                    bw = max(1, bx2 - bx1)
                    bh = max(1, by2 - by1)
                    ar = max(bw, bh) / float(min(bw, bh))

                    # Trường hợp A: Model YOLO đã được huấn luyện riêng từng dòng điện thoại
                    if norm_name in PHONE_MODELS:
                        score = conf + 0.50 + (0.20 if 1.2 <= ar <= 3.0 else 0.0)
                        candidates.append((xyxy, conf, score, norm_name))

                    elif norm_name.startswith(("iphone-", "samsung-")):
                        score = conf + 0.50 + (0.20 if 1.2 <= ar <= 3.0 else 0.0)
                        candidates.append((xyxy, conf, score, norm_name))

                    # Trường hợp B: Model YOLO COCO chung (cell phone, remote)
                    elif re.sub(r"[^a-z0-9]", "", norm_name) in GENERIC_PHONE_LABELS:
                        score = conf + (0.35 if 1.2 <= ar <= 3.0 else 0.0)
                        candidates.append((xyxy, conf, score, None))

                if candidates:
                    candidates.sort(key=lambda x: x[2], reverse=True)
                    best_box = candidates[0][0]
                    best_conf = candidates[0][1]
                    recognized_model_id = candidates[0][3]
        except Exception as e:
            print(f"Lỗi inference YOLO bbox: {e}")

    # Contour fallback is only used when YOLO is unavailable; a loaded model
    # with no detections must not turn a background or person into a phone.
    if best_box is None and yolo_model is None:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (7, 7), 0)
        edges = cv2.Canny(blurred, 30, 100)

        mask = np.zeros_like(edges)
        cx1, cy1 = int(w * 0.08), int(h * 0.06)
        cx2, cy2 = int(w * 0.92), int(h * 0.94)
        mask[cy1:cy2, cx1:cx2] = 255
        edges = cv2.bitwise_and(edges, mask)

        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        valid_rects = []
        for c in contours:
            area = cv2.contourArea(c)
            if area > (w * h * 0.06):
                bx, by, bw, bh = cv2.boundingRect(c)
                ar = max(bw, bh) / float(min(bw, bh))
                if 1.3 <= ar <= 2.8:
                    valid_rects.append(([bx, by, bx + bw, by + bh], area))

        if valid_rects:
            valid_rects.sort(key=lambda x: x[1], reverse=True)
            best_box = valid_rects[0][0]
            best_conf = 0.85

    # Fallback an toàn cho ảnh tải lên trực tiếp (toàn bộ khung hình)
    if best_box is None:
        best_box = [0, 0, w, h]
        best_conf = 0.80

    return best_box, best_conf, recognized_model_id

def _segment_tight_phone(region):
    """Tách khung điện thoại theo khoảng cách màu LAB giữa tâm ảnh và đường viền."""
    h, w = region.shape[:2]
    if h < 40 or w < 40:
        return None
    try:
        lab = cv2.cvtColor(region, cv2.COLOR_BGR2LAB).astype(np.float32)
        border = np.vstack([
            lab[0:max(4, int(h * 0.06)), :, :].reshape(-1, 3),
            lab[:, 0:max(4, int(w * 0.06)), :].reshape(-1, 3),
            lab[:, min(w - 1, int(w * 0.94)):w, :].reshape(-1, 3),
        ])
        b_med = np.median(border, axis=0)
        best = None
        best_area = 0.0
        for sx_f, sy_f in ((0.50, 0.48), (0.45, 0.48), (0.55, 0.48)):
            cx1, cy1 = max(0, int(w * (sx_f - 0.10))), max(0, int(h * (sy_f - 0.10)))
            cx2, cy2 = min(w, int(w * (sx_f + 0.10))), min(h, int(h * (sy_f + 0.10)))
            center_patch = lab[cy1:cy2, cx1:cx2].reshape(-1, 3)
            if center_patch.size == 0:
                continue
            c_med = np.median(center_patch, axis=0)
            if float(np.linalg.norm(c_med - b_med)) < 12.0:
                continue
            dist_c = np.linalg.norm(lab - c_med, axis=2)
            dist_b = np.linalg.norm(lab - b_med, axis=2)
            mask = ((dist_c < dist_b * 0.95) & (dist_c < 45.0)).astype(np.uint8) * 255
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                if cv2.pointPolygonTest(c, (w * sx_f, h * sy_f), False) >= 0:
                    bx, by, bw, bh = cv2.boundingRect(c)
                    area = float(bw * bh)
                    ar = bh / float(max(1, bw))
                    if area > w * h * 0.14 and 1.38 <= ar <= 2.45 and area > best_area:
                        best_area = area
                        best = (bx, by, bw, bh)
        if best is not None:
            bx, by, bw, bh = best
            pad_x = max(2, int(bw * 0.02))
            pad_y = max(2, int(bh * 0.02))
            return region[
                max(0, by - pad_y):min(h, by + bh + pad_y),
                max(0, bx - pad_x):min(w, bx + bw + pad_x)
            ]
    except Exception:
        pass
    return None


def _refine_phone_crop(image, bbox=None):
    """Thu gọn vùng cắt quanh thân điện thoại, loại bỏ nền áo/chăn/phông xung quanh."""
    h_img, w_img = image.shape[:2]
    if bbox is not None:
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w_img, x2), min(h_img, y2)
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            crop = image
    else:
        crop = image

    tight = _segment_tight_phone(crop)
    if tight is not None:
        return tight

    # Nếu bbox YOLO bị phình vuông (dính mặt/áo trong webcam), thử tách trực tiếp từ toàn khung hình (khung ngắm trung tâm)
    ch, cw = crop.shape[:2]
    if bbox is not None and (max(ch, cw) / float(max(1, min(ch, cw)))) < 1.38:
        full_tight = _segment_tight_phone(image)
        if full_tight is not None:
            return full_tight

    return crop


def _detect_camera_bump_candidates(resized):
    """Phân tích cụm camera ở nửa trên mặt lưng (loại trừ bóng nền ngoài mép)."""
    r_h, r_w = resized.shape[:2]
    quadrants = [
        ("top_left", resized[0:int(r_h * 0.44), 0:int(r_w * 0.50)]),
        ("top_right", resized[0:int(r_h * 0.44), int(r_w * 0.50):r_w])
    ]

    best_bump = None
    best_redmi_bump = None
    best_ipx_pill = None
    close_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    for quad_name, quad_img in quadrants:
        if quad_img.size == 0:
            continue
        qh, qw = quad_img.shape[:2]
        gray_q = cv2.cvtColor(quad_img, cv2.COLOR_BGR2GRAY)
        smooth_q = cv2.medianBlur(gray_q, 5)
        thresh_q = cv2.adaptiveThreshold(smooth_q, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 15, 3)
        _, dark_q = cv2.threshold(smooth_q, 102, 255, cv2.THRESH_BINARY_INV)

        thresh_q = cv2.morphologyEx(thresh_q, cv2.MORPH_CLOSE, close_kernel)
        dark_q = cv2.morphologyEx(dark_q, cv2.MORPH_CLOSE, close_kernel)

        for m in [dark_q, thresh_q]:
            cnts_q, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts_q:
                bx, by, bw, bh = cv2.boundingRect(c)
                area = bw * bh
                area_ratio = area / float(r_w * r_h)
                w_ratio = bw / float(r_w)
                h_ratio = bh / float(r_h)
                aspect = bh / float(max(1, bw))

                # Bỏ qua dải bóng nền dính sát mép trái/phải kéo dài hết khung trên
                touches_outer_x = (quad_name == "top_left" and bx <= 2) or (quad_name == "top_right" and (bx + bw) >= qw - 2)
                if touches_outer_x and (w_ratio >= 0.22 or (by <= 2 and by + bh >= qh - 2) or h_ratio >= 0.30):
                    continue

                if 0.075 <= w_ratio <= 0.62 and 0.008 <= area_ratio <= 0.30 and aspect >= 0.65:
                    roi = smooth_q[by:by + bh, bx:bx + bw]
                    mid_flash = 0.0
                    top_silver_contrast = 0.0
                    if bh >= 12 and bw >= 8:
                        top_band = roi[0:max(2, int(bh * 0.32)), :]
                        mid_band = roi[int(bh * 0.34):max(int(bh * 0.34) + 1, int(bh * 0.66)), :]
                        bot_band = roi[int(bh * 0.66):bh, :]
                        mid_flash = float(np.max(mid_band)) if mid_band.size else 0.0
                        top_silver_contrast = float(np.percentile(top_band, 85) - np.median(bot_band)) if top_band.size and bot_band.size else 0.0

                    candidate = {
                        "w": bw,
                        "h": bh,
                        "aspect": aspect,
                        "area_ratio": area_ratio,
                        "w_ratio": w_ratio,
                        "h_ratio": h_ratio,
                        "quad": quad_name,
                        "mid_flash": mid_flash,
                        "top_silver_contrast": top_silver_contrast,
                        "bx": bx,
                        "by": by,
                    }

                    # Viên thuốc dọc hẹp đặc trưng iPhone X / Xs (w hẹp <= 0.23, dọc >= 1.52, không chạm mép biên quá lớn)
                    if 1.52 <= aspect <= 3.15 and 0.075 <= w_ratio <= 0.235 and 0.008 <= area_ratio <= 0.085:
                        if best_ipx_pill is None or (mid_flash > best_ipx_pill["mid_flash"] + 15) or (
                            abs(mid_flash - best_ipx_pill["mid_flash"]) <= 15 and area_ratio > best_ipx_pill["area_ratio"]
                        ):
                            best_ipx_pill = candidate

                    # Ứng viên cụm camera chữ nhật 2 tầng dọc Redmi Note 10 Pro (rộng hơn iPhone X, viền bạc trên sáng)
                    if 1.42 <= aspect <= 2.30 and 0.21 <= w_ratio <= 0.44 and area_ratio >= 0.025 and not touches_outer_x:
                        if top_silver_contrast >= 18.0 or mid_flash < 145.0:
                            if best_redmi_bump is None or area_ratio > best_redmi_bump["area_ratio"]:
                                best_redmi_bump = candidate

                    if best_bump is None or area_ratio > best_bump["area_ratio"]:
                        best_bump = candidate

    # Kiểm tra thêm vùng thanh camera ngang rộng (iPhone 17/18 Pro Max) trên toàn nửa trên
    top_full = cv2.cvtColor(resized[0:int(r_h * 0.36), :], cv2.COLOR_BGR2GRAY)
    _, dark_full = cv2.threshold(cv2.medianBlur(top_full, 5), 115, 255, cv2.THRESH_BINARY_INV)
    dark_full = cv2.morphologyEx(dark_full, cv2.MORPH_CLOSE, close_kernel)
    cnts_f, _ = cv2.findContours(dark_full, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    wide_visor_bump = None
    for c in cnts_f:
        bx, by, bw, bh = cv2.boundingRect(c)
        wr = bw / float(r_w)
        ar = bh / float(max(1, bw))
        if 0.55 <= wr <= 0.90 and 0.28 <= ar <= 0.72 and by > 2 and bx > 4 and (bx + bw) < r_w - 4:
            wide_visor_bump = {
                "w": bw, "h": bh, "aspect": ar,
                "area_ratio": (bw * bh) / float(r_w * r_h),
                "w_ratio": wr, "h_ratio": bh / float(r_h),
                "quad": "top_full", "mid_flash": 0.0, "top_silver_contrast": 0.0,
            }
            break

    return best_ipx_pill, best_redmi_bump, wide_visor_bump, best_bump


def _detect_apple_logo_and_text(resized):
    """Nhận diện logo Táo ở giữa mặt lưng (~25-44% chiều cao) và chữ 'iPhone' ở đáy lưng."""
    r_h, r_w = resized.shape[:2]
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)

    has_apple_logo = False
    mid_roi = cv2.medianBlur(gray[int(r_h * 0.18):int(r_h * 0.48), int(r_w * 0.28):int(r_w * 0.72)], 3)
    if mid_roi.size > 0:
        _, mid_dark = cv2.threshold(mid_roi, 125, 255, cv2.THRESH_BINARY_INV)
        _, mid_adapt = cv2.threshold(mid_roi, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        for m in (mid_dark, mid_adapt):
            cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                bx, by, bw, bh = cv2.boundingRect(c)
                wr = bw / float(r_w)
                ar = bh / float(max(1, bw))
                cx_in = (bx + bw / 2.0) / float(max(1, mid_roi.shape[1]))
                if 0.30 <= cx_in <= 0.70 and 0.075 <= wr <= 0.24 and 0.65 <= ar <= 1.45:
                    has_apple_logo = True
                    break
            if has_apple_logo:
                break

    bottom_text_region = gray[int(r_h * 0.65):int(r_h * 0.88), int(r_w * 0.20):int(r_w * 0.80)]
    has_iphone_text = False
    if bottom_text_region.size > 0:
        sobel_x = cv2.Sobel(bottom_text_region, cv2.CV_64F, 1, 0, ksize=3)
        if float(np.mean(np.abs(sobel_x))) > 7.5:
            has_iphone_text = True

    return has_apple_logo, has_iphone_text


def classify_phone(image, bbox, direct_model_id=None, direct_confidence=0.0):
    """
    Phân loại chi tiết dòng điện thoại từ ảnh mặt lưng.
    Kết hợp mô hình học sâu YOLOv8 và kiểm chứng quang học (Optical Feature Verification):
    1. Thu gọn khung cắt quanh thân máy thực tế để loại bỏ nền chăn/áo/camera xung quanh.
    2. So khớp mẫu thực tế chuẩn từ tập dữ liệu người dùng cung cấp.
    3. Kiểm chứng hình học cụm camera + logo Apple + chữ iPhone (ngăn nhầm lẫn iPhone X <-> iPhone 13 <-> Redmi Note 10 Pro).
    4. Nhận diện cụm 2 camera chéo (iPhone 13), 2 camera dọc trong khung vuông (11/12), 3 camera tam giác (Pro Max), thanh ngang (17/18 Pro Max).
    """
    refined = _refine_phone_crop(image, bbox)

    phone = refined.copy()
    ph, pw = phone.shape[:2]

    # Xoay thẳng đứng nếu ảnh đang nằm ngang
    if pw > ph:
        phone = cv2.rotate(phone, cv2.ROTATE_90_CLOCKWISE)
        ph, pw = phone.shape[:2]

    target_w = 360
    target_h = int(target_w * (ph / float(max(1, pw))))
    resized = cv2.resize(phone, (target_w, max(120, target_h)), interpolation=cv2.INTER_AREA)
    r_h, r_w = resized.shape[:2]

    # Phân tích đặc trưng quang học trên thân máy đã cắt chuẩn
    ipx_pill, redmi_bump, wide_visor, best_bump = _detect_camera_bump_candidates(resized)
    has_apple_logo, has_iphone_text = _detect_apple_logo_and_text(resized)

    # Kiểm tra cụm 2 camera chéo (iPhone 13) vs thẳng dọc (iPhone 12/11)
    # Chỉ đánh giá cụm chéo khi KHÔNG phải viên thuốc hẹp iPhone X (hoặc tồn tại cụm vuông đủ rộng)
    cam_roi = resized[int(r_h * 0.03):int(r_h * 0.32), int(r_w * 0.04):int(r_w * 0.45)]
    is_diagonal_camera = False
    has_square_bump = best_bump is not None and (0.75 <= best_bump["aspect"] <= 1.38) and best_bump["w_ratio"] >= 0.24
    if cam_roi.size > 0 and (ipx_pill is None or has_square_bump):
        cam_gray = cv2.medianBlur(cv2.cvtColor(cam_roi, cv2.COLOR_BGR2GRAY), 5)
        circles = cv2.HoughCircles(cam_gray, cv2.HOUGH_GRADIENT, dp=1.2, minDist=20, param1=45, param2=20, minRadius=10, maxRadius=45)
        if circles is not None and len(circles[0]) >= 2:
            c_sorted = sorted(circles[0], key=lambda x: x[1])
            c1, c2 = c_sorted[0], c_sorted[1]
            dx = abs(float(c1[0]) - float(c2[0]))
            dy = abs(float(c1[1]) - float(c2[1]))
            rad_ratio = min(float(c1[2]), float(c2[2])) / max(1.0, max(float(c1[2]), float(c2[2])))
            if dx >= 14 and dy >= 14 and rad_ratio >= 0.65:
                is_diagonal_camera = True

    is_clear_iphone_x = (
        ipx_pill is not None
        and not has_square_bump
        and (has_apple_logo or ipx_pill["mid_flash"] >= 135.0 or has_iphone_text)
    )
    is_clear_redmi = (
        redmi_bump is not None
        and not is_clear_iphone_x
        and not has_apple_logo
    )

    # 0. So khớp mẫu thực tế chuẩn xác (ưu tiên nếu không xung đột với cụm camera đặc trưng)
    matched_id, matched_score = match_reference_template(refined)
    if (not matched_id or matched_score < 0.78) and refined is not image:
        m_raw_id, m_raw_score = match_reference_template(image)
        if m_raw_score > matched_score:
            matched_id, matched_score = m_raw_id, m_raw_score
    if matched_id and matched_id in PHONE_MODELS:
        if matched_score >= 0.78 or not direct_model_id:
            optical_conflict = matched_score < 0.90 and (
                (is_clear_iphone_x and matched_id != "iphone-x")
                or (is_clear_redmi and matched_id.startswith("iphone-"))
            )
            if not optical_conflict:
                info = PHONE_MODELS[matched_id]
                return {
                    "model_id": info["id"],
                    "model_name": info["name"],
                    "device_code": info["device_code"],
                    "case_model_url": info["case_model_url"],
                    "confidence": round(float(matched_score), 4)
                }

    if direct_model_id:
        # 1. Nếu phát hiện rõ viên thuốc dọc hẹp + flash giữa / logo Táo -> sửa YOLO hay nhầm thành iPhone 13/12/11/XR
        if is_clear_iphone_x and direct_model_id in {"iphone-x", "iphone-xr", "iphone-11", "iphone-12", "iphone-13", "iphone-15-pro"}:
            info = PHONE_MODELS["iphone-x"]
            conf_out = max(0.86, float(direct_confidence) if direct_model_id == "iphone-x" else 0.89)
            return {
                "model_id": info["id"],
                "model_name": info["name"],
                "device_code": info["device_code"],
                "case_model_url": info["case_model_url"],
                "confidence": round(min(0.97, conf_out), 4)
            }

        # 2. Chỉ sửa sang Redmi Note 10 Pro nếu đúng là cụm 2 tầng rộng (không phải iPhone X, không có logo Táo)
        if is_clear_redmi and direct_model_id.startswith("iphone-"):
            info = PHONE_MODELS["redmi-note-10-pro"]
            return {
                "model_id": info["id"],
                "model_name": info["name"],
                "device_code": info["device_code"],
                "case_model_url": info["case_model_url"],
                "confidence": round(max(0.84, float(direct_confidence)), 4)
            }

        # 3. Thanh camera ngang rộng (iPhone 17/18 Pro Max)
        if wide_visor is not None and direct_model_id not in {"iphone-17-prm", "iphone-18-prm"}:
            info = PHONE_MODELS["iphone-17-prm"]
            return {
                "model_id": info["id"],
                "model_name": info["name"],
                "device_code": info["device_code"],
                "case_model_url": info["case_model_url"],
                "confidence": round(max(0.83, float(direct_confidence)), 4)
            }

        info = PHONE_MODELS.get(direct_model_id)
        if info is None:
            return None
        return {
            "model_id": info["id"],
            "model_name": info["name"],
            "device_code": info["device_code"],
            "case_model_url": info["case_model_url"],
            "confidence": round(float(direct_confidence), 4)
        }

    if is_clear_iphone_x:
        info = PHONE_MODELS["iphone-x"]
        return {
            "model_id": info["id"],
            "model_name": info["name"],
            "device_code": info["device_code"],
            "case_model_url": info["case_model_url"],
            "confidence": 0.91
        }

    # Nhận diện iPhone 13 (2 camera chéo)
    if is_diagonal_camera:
        info = PHONE_MODELS["iphone-13"]
        return {
            "model_id": info["id"],
            "model_name": info["name"],
            "device_code": info["device_code"],
            "case_model_url": info["case_model_url"],
            "confidence": round(max(float(direct_confidence), 0.86), 4)
        }

    scores = {model_id: 0.0 for model_id in PHONE_MODELS}
    if has_apple_logo:
        for mid in scores:
            if mid.startswith("iphone-"):
                scores[mid] += 0.15
    if has_iphone_text:
        scores["iphone-x"] += 0.45

    detected_bump = best_bump or ipx_pill or redmi_bump or wide_visor
    if detected_bump is not None:
        bump_ar = detected_bump["aspect"]
        w_ratio = detected_bump["w_ratio"]

        if wide_visor is not None:
            scores["iphone-17-prm"] += 0.82
            scores["iphone-18-prm"] += 0.80
        elif ipx_pill is not None:
            scores["iphone-x"] += 0.84
            if has_apple_logo:
                scores["iphone-x"] += 0.10
        elif 0.75 <= bump_ar <= 1.40 and w_ratio >= 0.30:
            scores["iphone-16-pro-max"] += 0.65
            scores["iphone-15-pro"] += 0.60
            scores["iphone-14-prm"] += 0.55
            scores["iphone-13-prm"] += 0.50
            scores["iphone-12-prm"] += 0.45
            scores["iphone-11-prm"] += 0.40
            if (r_h / float(r_w)) >= 2.08:
                scores["iphone-16-pro-max"] += 0.25
        elif 0.85 <= bump_ar <= 1.35 and 0.18 <= w_ratio < 0.30:
            scores["iphone-13"] += 0.60
            scores["iphone-12"] += 0.55
            scores["iphone-11"] += 0.50
        elif is_clear_redmi:
            scores["redmi-note-10-pro"] += 0.85

    if detected_bump is None:
        return None

    best_model_id = max(scores, key=scores.get)
    best_score = min(0.98, scores[best_model_id])
    if best_score < 0.30:
        return None

    info = PHONE_MODELS.get(best_model_id, PHONE_MODELS["iphone-15-pro"])
    return {
        "model_id": info["id"],
        "model_name": info["name"],
        "device_code": info["device_code"],
        "case_model_url": info["case_model_url"],
        "confidence": round(best_score, 4)
    }
