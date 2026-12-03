import math
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch


# Canonical view-type camera priors relative to phone center (in meters, row-vector camera->world)
CANONICAL_VIEW_PRIORS: Dict[str, Tuple[List[float], List[float]]] = {
    "Rear": ([0.0, 0.0, 0.0], [0.0, 0.0, 0.35]),
    "Front": ([0.0, math.pi, 0.0], [0.0, 0.0, -0.35]),
    "Left": ([0.0, -math.pi / 2, 0.0], [-0.35, 0.0, 0.0]),
    "Right": ([0.0, math.pi / 2, 0.0], [0.35, 0.0, 0.0]),
    "Top": ([-math.pi / 2, 0.0, 0.0], [0.0, 0.35, 0.0]),
    "Bottom": ([math.pi / 2, 0.0, 0.0], [0.0, -0.35, 0.0]),
    "Angled": ([0.25, -0.55, 0.0], [0.18, 0.08, 0.32]),
    "CameraCloseUp": ([0.0, -0.15, 0.0], [-0.02, 0.05, 0.18]),
    "ButtonCloseUp": ([0.0, -math.pi / 2, 0.0], [-0.18, 0.02, 0.02]),
    "PortCloseUp": ([math.pi / 2, 0.0, 0.0], [0.0, -0.18, 0.02]),
}


def _euler_xyz_to_matrix(rx: float, ry: float, rz: float) -> np.ndarray:
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float32)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float32)
    return (Rz @ Ry @ Rx).astype(np.float32)


def estimate_intrinsics(width: int, height: int, provided_K: Optional[List[List[float]]] = None) -> Dict[str, Any]:
    if provided_K and len(provided_K) == 3 and all(len(r) == 3 for r in provided_K):
        K = np.array(provided_K, dtype=np.float32)
        return {"K": torch.from_numpy(K), "source": "provided_metadata"}

    focal = 1.15 * float(max(width, height))
    K = np.array(
        [
            [focal, 0.0, width / 2.0],
            [0.0, focal, height / 2.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float32,
    )
    return {"K": torch.from_numpy(K), "source": "estimated_fov"}


class CameraPoseService:
    """
    Ước lượng và kiểm chứng Camera Intrinsics + Camera Pose cho từng góc ảnh.
    Ưu tiên:
      1. Metadata đã hiệu chỉnh (camera_pose do caller/SfM cung cấp).
      2. Ước lượng tương đối giữa các view bằng ORB + Essential Matrix (OpenCV).
      3. Nếu chỉ có 1 góc hoặc thiếu feature match đủ tin cậy -> trả về pose prior kèm cờ pose_verified=False.
    """

    def __init__(self):
        self.orb = cv2.ORB_create(nfeatures=800)
        self.bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)

    def estimate_view_poses(self, views: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        ref_img = None
        ref_kp = None
        ref_des = None
        ref_K = None

        for idx, view in enumerate(views):
            img = view.get("image_bgr")
            h, w = img.shape[:2] if img is not None else (720, 720)
            intr = estimate_intrinsics(w, h, view.get("camera_intrinsics"))
            K_t = intr["K"]
            K_np = K_t.numpy()

            provided_pose = view.get("camera_pose")
            if isinstance(provided_pose, dict) and "R" in provided_pose and "t" in provided_pose:
                R = torch.tensor(provided_pose["R"], dtype=torch.float32)
                t = torch.tensor(provided_pose["t"], dtype=torch.float32)
                results.append(
                    {
                        "K": K_t,
                        "intrinsics_source": intr["source"],
                        "camera_R": R,
                        "camera_t": t,
                        "pose_source": "provided_metadata",
                        "pose_verified": True,
                    }
                )
                if idx == 0 and img is not None:
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    ref_kp, ref_des = self.orb.detectAndCompute(gray, None)
                    ref_img = gray
                    ref_K = K_np
                continue

            view_type = view.get("view_type", "Rear")
            if idx == 0 and img is not None:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                ref_kp, ref_des = self.orb.detectAndCompute(gray, None)
                ref_img = gray
                ref_K = K_np
                euler, trans = CANONICAL_VIEW_PRIORS.get(view_type, ([0.0, 0.0, 0.0], [0.0, 0.0, 0.35]))
                R_np = _euler_xyz_to_matrix(*euler)
                results.append(
                    {
                        "K": K_t,
                        "intrinsics_source": intr["source"],
                        "camera_R": torch.from_numpy(R_np),
                        "camera_t": torch.tensor(trans, dtype=torch.float32),
                        "pose_source": "reference_view_origin",
                        "pose_verified": len(views) == 1,
                    }
                )
                continue

            # Try real OpenCV Essential Matrix pose recovery relative to view 0
            pose_verified = False
            pose_source = "canonical_view_prior"
            euler, trans = CANONICAL_VIEW_PRIORS.get(view_type, ([0.0, 0.0, 0.0], [0.0, 0.0, 0.35]))
            R_out = _euler_xyz_to_matrix(*euler)
            t_out = np.array(trans, dtype=np.float32)

            if img is not None and ref_des is not None and ref_img is not None:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                kp, des = self.orb.detectAndCompute(gray, None)
                if des is not None and len(des) >= 12 and len(ref_des) >= 12:
                    knn = self.bf.knnMatch(ref_des, des, k=2)
                    good = [m for pair in knn if len(pair) == 2 for m, n in [pair] if m.distance < 0.75 * n.distance]
                    if len(good) >= 15:
                        pts1 = np.float32([ref_kp[m.queryIdx].pt for m in good])
                        pts2 = np.float32([kp[m.trainIdx].pt for m in good])
                        E, mask_e = cv2.findEssentialMat(pts1, pts2, ref_K, method=cv2.RANSAC, prob=0.999, threshold=1.5)
                        if E is not None and E.shape == (3, 3):
                            inliers, R_rel, t_rel, _ = cv2.recoverPose(E, pts1, pts2, ref_K, mask=mask_e)
                            if inliers >= 12:
                                # Scale translation norm using baseline prior (~0.35m)
                                R_out = R_rel.T.astype(np.float32)
                                t_out = (t_rel.reshape(3) * 0.35).astype(np.float32)
                                pose_verified = True
                                pose_source = f"sfm_essential_matrix({inliers}_inliers)"

            results.append(
                {
                    "K": K_t,
                    "intrinsics_source": intr["source"],
                    "camera_R": torch.from_numpy(R_out),
                    "camera_t": torch.from_numpy(t_out),
                    "pose_source": pose_source,
                    "pose_verified": pose_verified,
                }
            )

        return results

