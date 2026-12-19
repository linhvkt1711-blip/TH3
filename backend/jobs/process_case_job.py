import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import torch
import trimesh

from backend.schemas.case_upload_schema import CaseJobRequest
from backend.services.roca.alignment_service import (
    build_alignment_payload,
    build_case_phone_correspondences,
    solve_case_to_phone_roca_mount,
    transform_case_mesh,
)
from backend.services.roca.appearance_service import (
    AppearanceExtractionService,
    apply_appearance_and_export_glb,
)
from backend.services.roca.cad_retrieval_service import CADRetrievalService, CaseCADDatabase
from backend.services.roca.camera_pose_service import CameraPoseService
from backend.services.roca.correspondence_service import CorrespondenceService
from backend.services.roca.depth_service import DepthEstimationService
from backend.services.roca.detection_service import ProductRecognitionService, evaluate_image_quality
from backend.services.roca.export_service import (
    build_estimated_parametric_case_mesh,
    export_normalized_glb,
    load_and_normalize_mesh,
)
from backend.services.roca.fit_validation_service import FitValidationService
from backend.services.roca.multiview_fusion import (
    filter_correspondence_outliers,
    merge_multiview_correspondences,
)
from backend.services.roca.noc_prediction_service import NOCPredictionService
from backend.services.roca.segmentation_service import CaseSegmentationService
from backend.services.roca.template_cad_service import (
    GeometryCacheManager,
    build_rounded_phone_proxy_mesh,
    resolve_phone_spec,
)
from backend.services.roca.weighted_procrustes import weighted_procrustes


def _resolve_roca_weights_dir(workspace_root: str) -> str:
    configured_dir = os.environ.get("ROCA_WEIGHTS_DIR")
    if configured_dir:
        weights_dir = (
            configured_dir
            if os.path.isabs(configured_dir)
            else os.path.join(workspace_root, configured_dir)
        )
        weights_dir = os.path.abspath(weights_dir)
        if not os.path.isdir(weights_dir):
            raise FileNotFoundError(f"Configured ROCA weights directory not found: {weights_dir}")
        return weights_dir

    weights_dir = os.path.join(workspace_root, "backend", "models", "roca_weights")
    os.makedirs(weights_dir, exist_ok=True)
    return weights_dir


class CaseReconstructionJobManager:
    """
    Quản lý background jobs cho toàn bộ pipeline:
      AnalyzeImages -> Recognition -> Reconstruction -> ROCAAlignment -> ValidateFit
    Hỗ trợ polling trạng thái, progress, retry và ghi log chi tiết.
    """

    def __init__(self, workspace_root: str, yolo_model=None):
        self.workspace_root = workspace_root
        self.weights_dir = _resolve_roca_weights_dir(workspace_root)
        self.artifacts_dir = os.path.join(workspace_root, "wwwroot", "uploads", "roca_artifacts")
        os.makedirs(self.weights_dir, exist_ok=True)
        os.makedirs(self.artifacts_dir, exist_ok=True)

        self.recognition_service = ProductRecognitionService(yolo_model=yolo_model)
        self.segmentation_service = CaseSegmentationService(
            weights_path=os.path.join(self.weights_dir, "case_segmentation.pth")
        )
        self.depth_service = DepthEstimationService(
            weights_path=os.path.join(self.weights_dir, "depth_model.pth")
        )
        self.camera_pose_service = CameraPoseService()
        self.noc_service = NOCPredictionService(
            weights_path=os.path.join(self.weights_dir, "noc_alignment_model.pth")
        )
        self.correspondence_service = CorrespondenceService(self.noc_service)
        self.cad_db = CaseCADDatabase(
            os.path.join(workspace_root, "backend", "models", "case_cad", "index.json")
        )
        self.cad_retrieval_service = CADRetrievalService(
            self.cad_db,
            weights_path=os.path.join(self.weights_dir, "cad_retrieval_model.pth"),
        )
        self.geometry_cache = GeometryCacheManager(
            os.path.join(workspace_root, "wwwroot", "uploads", "roca_geometry_cache")
        )
        self.appearance_service = AppearanceExtractionService()
        self.fit_validation_service = FitValidationService()

        self._executor = ThreadPoolExecutor(max_workers=2)
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}

    def get_model_statuses(self) -> List[Dict[str, Any]]:
        return [
            {
                "component": "ProductRecognitionService (YOLOv8 + Camera Classifier)",
                "trained": self.recognition_service.yolo_model is not None,
                "weights_path": "AI_Service/weights/yolo_phone_detect.pt",
                "note": "YOLOv8 phone detector + optical camera classifier active.",
            },
            self.segmentation_service.training_status(),
            self.depth_service.training_status(),
            self.noc_service.training_status(),
            self.cad_retrieval_service.training_status(),
        ]

    def submit_job(self, req: CaseJobRequest) -> str:
        job_id = str(uuid.uuid4())
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "case_product_id": req.case_product_id,
                "job_type": req.job_type,
                "status": "Queued",
                "progress": 0,
                "logs": [f"[{datetime.now(timezone.utc).isoformat()}] Job queued: {req.job_type}"],
                "error_message": None,
                "result": None,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "completed_at": None,
            }
        self._executor.submit(self._run_job_with_retry, job_id, req)
        return job_id

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._jobs.get(job_id)

    def _log(self, job_id: str, message: str, progress: Optional[int] = None, status: Optional[str] = None):
        with self._lock:
            job = self._jobs[job_id]
            job["logs"].append(f"[{datetime.now(timezone.utc).isoformat()}] {message}")
            if progress is not None:
                job["progress"] = progress
            if status is not None:
                job["status"] = status

    def _run_job_with_retry(self, job_id: str, req: CaseJobRequest, max_retries: int = 1):
        attempt = 0
        while attempt <= max_retries:
            try:
                self._execute_job(job_id, req)
                return
            except Exception as exc:
                attempt += 1
                self._log(job_id, f"Attempt {attempt} failed: {exc}")
                if attempt > max_retries:
                    with self._lock:
                        self._jobs[job_id]["status"] = "Failed"
                        self._jobs[job_id]["error_message"] = str(exc)
                        self._jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
                else:
                    time.sleep(0.5)

    def _resolve_path(self, path_str: Optional[str]) -> Optional[str]:
        if not path_str:
            return None
        if os.path.isabs(path_str) and os.path.isfile(path_str):
            return path_str
        clean = path_str.lstrip("/\\")
        cand1 = os.path.join(self.workspace_root, "wwwroot", clean)
        if os.path.isfile(cand1):
            return cand1
        cand2 = os.path.join(self.workspace_root, clean)
        if os.path.isfile(cand2):
            return cand2
        return None

    def _execute_job(self, job_id: str, req: CaseJobRequest):
        self._log(job_id, f"Starting {req.job_type} for case #{req.case_product_id}", progress=10, status="Running")
        case_art_dir = os.path.join(self.artifacts_dir, f"case_{req.case_product_id}")
        os.makedirs(case_art_dir, exist_ok=True)
        url_prefix = f"/uploads/roca_artifacts/case_{req.case_product_id}"

        image_analyses: List[Dict[str, Any]] = []
        views_for_pose: List[Dict[str, Any]] = []
        images_meta_for_rec: List[Dict[str, Any]] = []

        # Step 1: Analyze & Segment images
        total_imgs = max(1, len(req.images))
        for idx, img_item in enumerate(req.images):
            local_path = self._resolve_path(img_item.local_path) or self._resolve_path(img_item.file_url)
            if not local_path:
                image_analyses.append(
                    {
                        "image_id": img_item.image_id,
                        "view_type": img_item.view_type,
                        "image_quality_score": 0.0,
                        "segmentation_status": "Failed",
                        "processing_status": "MissingFile",
                        "warnings": [f"Không tìm thấy file ảnh: {img_item.file_url}"],
                    }
                )
                continue

            img_bgr = cv2.imread(local_path)
            if img_bgr is None:
                continue

            qual = evaluate_image_quality(img_bgr)
            det = self.recognition_service.detect_object(img_bgr)
            prefix = f"img_{img_item.image_id}"
            seg = self.segmentation_service.segment_image(
                img_bgr,
                bbox=det["bbox"],
                view_type=img_item.view_type,
                output_dir=case_art_dir,
                file_prefix=prefix,
                use_pretrained_maskrcnn=False,
            )

            views_for_pose.append(
                {
                    "image_id": img_item.image_id,
                    "view_type": img_item.view_type,
                    "image_bgr": img_bgr,
                    "case_mask": seg["masks"]["case_mask"],
                    "camera_mask": seg["masks"]["camera_mask"],
                    "camera_intrinsics": img_item.camera_intrinsics,
                    "camera_pose": img_item.camera_pose,
                }
            )
            images_meta_for_rec.append(
                {
                    "image_id": img_item.image_id,
                    "view_type": img_item.view_type,
                    "local_path": local_path,
                }
            )

            entry = {
                "image_id": img_item.image_id,
                "view_type": img_item.view_type,
                "image_quality_score": qual["quality_score"],
                "width": qual["width"],
                "height": qual["height"],
                "blur_score": qual["blur_score"],
                "brightness": qual["brightness"],
                "segmentation_status": seg["segmentation_status"],
                "processing_status": "Segmented" if req.job_type != "AnalyzeImages" else "Analyzed",
                "case_mask_url": f"{url_prefix}/{prefix}_case_mask.png",
                "phone_mask_url": f"{url_prefix}/{prefix}_phone_body_mask.png",
                "camera_mask_url": f"{url_prefix}/{prefix}_camera_mask.png",
                "button_mask_url": f"{url_prefix}/{prefix}_button_mask.png",
                "port_mask_url": f"{url_prefix}/{prefix}_port_mask.png",
                "background_mask_url": f"{url_prefix}/{prefix}_background_mask.png",
                "visible_boundary_mask_url": f"{url_prefix}/{prefix}_visible_boundary_mask.png",
                "depth_map_url": None,
                "noc_map_url": None,
                "warnings": ([] if seg["custom_case_head_trained"] else ["Segmentation dùng heuristic (chưa có weights tách phone/case chuyên biệt)."]),
            }
            image_analyses.append(entry)
            self._log(job_id, f"Processed image #{img_item.image_id} ({img_item.view_type})", progress=15 + int(25 * (idx + 1) / total_imgs))

        result_payload: Dict[str, Any] = {
            "model_statuses": self.get_model_statuses(),
            "image_analyses": image_analyses,
        }

        if req.job_type == "AnalyzeImages":
            self._finalize(job_id, "Completed", 100, result_payload)
            return

        # Step 2: Zero-Retrain Recognition & Smart Template Group Classification
        rec_summary = self.recognition_service.recognize_multiview(images_meta_for_rec)
        template_cls = self.appearance_service.classify_template_group(
            views_for_pose,
            case_type_hint=req.case_type,
            material_hint=req.material,
        )
        rec_summary["detected_case_type"] = template_cls["template_group"]
        result_payload["recognition"] = rec_summary
        result_payload["template_classification"] = template_cls
        self._log(
            job_id,
            f"Recognition finished: {len(rec_summary['candidates'])} candidate(s), Template={template_cls['template_group']} ({template_cls['confidence']:.2f})",
            progress=50,
        )

        if req.job_type == "Recognition":
            status = "Completed" if rec_summary["confirmed_model_id"] else "NeedsReview"
            self._finalize(job_id, status, 100, result_payload)
            return

        # Step 3: Depth, Camera Pose, NOC, Multi-View ROCA Alignment & Retrieval
        pose_estimates = self.camera_pose_service.estimate_view_poses(views_for_pose)
        view_correspondences: List[Dict[str, Any]] = []
        depth_trained = self.depth_service.trained
        noc_trained = self.noc_service.trained

        for idx, (view, pose_info) in enumerate(zip(views_for_pose, pose_estimates)):
            img_id = view["image_id"]
            depth_vis_path = os.path.join(case_art_dir, f"img_{img_id}_depth.png")
            noc_vis_path = os.path.join(case_art_dir, f"img_{img_id}_noc.png")
            depth_res = self.depth_service.infer_depth(view["image_bgr"], output_vis_path=depth_vis_path)
            if depth_res["status"] == "ok":
                image_analyses[idx]["depth_map_url"] = f"{url_prefix}/img_{img_id}_depth.png"
                corr = self.correspondence_service.build_view_correspondences(
                    depth=depth_res["depth"],
                    feat_d=depth_res["features_d"],
                    case_mask=view["case_mask"],
                    K=pose_info["K"],
                    noc_vis_path=noc_vis_path,
                )
                if corr["status"] == "ok":
                    image_analyses[idx]["noc_map_url"] = f"{url_prefix}/img_{img_id}_noc.png"
                    view_correspondences.append(
                        {
                            **corr,
                            "camera_R": pose_info["camera_R"],
                            "camera_t": pose_info["camera_t"],
                        }
                    )

        uploaded_case_local = self._resolve_path(req.uploaded_case_3d_path or req.uploaded_cad_template_path)
        uploaded_phone_local = self._resolve_path(req.uploaded_phone_3d_path or req.phone_target.phone_3d_path)

        exported_case_info = None
        reconstruction_is_estimated = True
        case_mesh_mm = None

        if uploaded_case_local:
            try:
                case_mesh_mm = load_and_normalize_mesh(uploaded_case_local)
                out_glb = os.path.join(case_art_dir, "normalized_case.glb")
                exported_case_info = export_normalized_glb(case_mesh_mm, out_glb)
                exported_case_info["mesh_url"] = f"{url_prefix}/normalized_case.glb"
                exported_case_info["reconstruction_method"] = "AdminUploadedCAD_Normalized"
                exported_case_info["verification_status"] = "Verified"
                reconstruction_is_estimated = False
                self._log(job_id, "Normalized admin-uploaded case 3D model to canonical mm GLB.", progress=72)
            except Exception as exc:
                self._log(job_id, f"Cannot load uploaded 3D case ({uploaded_case_local}): {exc}")

        # Build or retrieve phone CAD mesh (in mm) + resolve phone spec
        target_slug = (req.phone_target.slug or "").strip().lower()
        if not target_slug and rec_summary.get("confirmed_model_id"):
            target_slug = str(rec_summary["confirmed_model_id"]).strip().lower()

        ref_dict = {
            "phone_length_mm": req.reference_dimensions.phone_length_mm,
            "phone_width_mm": req.reference_dimensions.phone_width_mm,
            "phone_thickness_mm": req.reference_dimensions.phone_thickness_mm,
            "camera_cutout_size": req.reference_dimensions.camera_cutout_size,
        }
        phone_spec = resolve_phone_spec(target_slug or None, ref_dict)

        phone_mesh_mm = None
        if uploaded_phone_local and not uploaded_phone_local.lower().endswith(".fbx"):
            try:
                phone_mesh_mm = load_and_normalize_mesh(uploaded_phone_local)
            except Exception as exc:
                self._log(job_id, f"Phone mesh load note: {exc}")

        ref_len = req.reference_dimensions.phone_length_mm or phone_spec["length_mm"]
        ref_wid = req.reference_dimensions.phone_width_mm or phone_spec["width_mm"]
        ref_thk = req.reference_dimensions.phone_thickness_mm or phone_spec["thickness_mm"]
        if phone_mesh_mm is None and ref_len and ref_wid and ref_thk:
            phone_mesh_mm = build_rounded_phone_proxy_mesh(
                width_mm=ref_wid,
                length_mm=ref_len,
                thickness_mm=ref_thk,
                corner_radius_mm=phone_spec["corner_radius_mm"],
            )
        elif phone_mesh_mm is not None and not (req.reference_dimensions.phone_length_mm and req.reference_dimensions.phone_width_mm and req.reference_dimensions.phone_thickness_mm):
            ref_wid, ref_len, ref_thk = [float(v) for v in phone_mesh_mm.extents]

        template_group = template_cls["template_group"]
        tex_abs = os.path.join(case_art_dir, "appearance_texture.png")
        tex_url = f"{url_prefix}/appearance_texture.png"
        appearance_info = self.appearance_service.extract_appearance_and_texture(
            views_with_masks=views_for_pose,
            template_group=template_group,
            output_texture_path=tex_abs,
            color_hint=req.color or rec_summary.get("detected_color"),
            material_hint=req.material,
        )
        appearance_info["texture_url"] = tex_url
        result_payload["appearance"] = {k: v for k, v in appearance_info.items() if k != "texture_path"}

        if case_mesh_mm is None and req.job_type in ("Reconstruction", "ROCAAlignment", "ValidateFit"):
            geom_res = self.geometry_cache.get_or_build_geometry(
                phone_slug=target_slug or None,
                template_group=template_group,
                phone_dims_mm=ref_dict,
                case_thickness_mm=req.reference_dimensions.case_thickness_mm,
            )
            case_mesh_mm = geom_res["mesh_mm"]
            out_glb = os.path.join(case_art_dir, "reconstructed_case.glb")
            exported_case_info = apply_appearance_and_export_glb(case_mesh_mm, appearance_info, out_glb)
            exported_case_info["mesh_url"] = f"{url_prefix}/reconstructed_case.glb"
            exported_case_info["texture_url"] = tex_url
            exported_case_info["geometry_signature"] = geom_res["geometry_signature"]
            exported_case_info["geometry_mesh_url"] = f"/uploads/roca_geometry_cache/{geom_res['geometry_signature']}.glb"
            exported_case_info["template_group"] = template_group
            exported_case_info["reused_geometry"] = bool(geom_res["reused_geometry"])
            exported_case_info["appearance"] = result_payload["appearance"]
            exported_case_info["reconstruction_method"] = f"SmartTemplateCAD_{template_group}_ZeroRetrain"
            has_verified_phone = bool(target_slug in ("iphone-x", "iphone-11", "iphone-11-prm", "iphone-12", "iphone-12-prm", "iphone-13", "iphone-13-prm", "iphone-14-prm", "iphone-15-pro", "iphone-15-pro-max", "iphone-16-pro-max", "iphone-17-prm", "iphone-18-prm", "redmi-note-10-pro") or (req.reference_dimensions.phone_length_mm and req.reference_dimensions.phone_width_mm))
            exported_case_info["verification_status"] = "Verified" if (has_verified_phone and view_correspondences) else "Estimated"
            reconstruction_is_estimated = not has_verified_phone
            self._log(
                job_id,
                f"SmartTemplate {template_group} GLB exported (reused_geometry={geom_res['reused_geometry']}, sig={geom_res['geometry_signature']}).",
                progress=75,
            )

        retrieval_res = self.cad_retrieval_service.retrieve(
            shape_code=view_correspondences[0]["shape_code"] if view_correspondences else None,
            noc_points=view_correspondences[0]["q"] if view_correspondences else None,
            phone_slug=target_slug or None,
            uploaded_case_mesh_url=exported_case_info["mesh_url"] if uploaded_case_local and exported_case_info else None,
            template_group=template_group,
        )
        result_payload["retrieval"] = retrieval_res
        result_payload["case_3d_asset"] = exported_case_info

        # ROCA Multi-View Weighted Procrustes Alignment
        alignment_out: Dict[str, Any]
        if view_correspondences:
            merged = merge_multiview_correspondences(view_correspondences)
            scale_est = torch.stack([v["scale"] for v in view_correspondences]).mean(dim=0)
            q_in, p_in, w_in = filter_correspondence_outliers(
                merged["q"], merged["p"], merged["weights"], scale_est
            )
            wp = weighted_procrustes(q_in, p_in, w_in, scale_est)
            case_R = wp["rotation"].cpu().numpy()
            case_t = wp["translation"].cpu().numpy()
            case_s = wp["scale"].cpu().numpy()
            # Also solve canonical CAD-to-phone ROCA IRLS Weighted Procrustes mount alignment
            roca_mount = None
            if case_mesh_mm is not None and phone_mesh_mm is not None:
                c_b, p_b = case_mesh_mm.bounds, phone_mesh_mm.bounds
                q_m, p_m, w_m, s_m = build_case_phone_correspondences(
                    {
                        "bodyWidth": float(c_b[1][0] - c_b[0][0]),
                        "bodyHeight": float(c_b[1][1] - c_b[0][1]),
                        "bodyMinZ": float(c_b[0][2]),
                        "bodyMaxZ": float(c_b[1][2]),
                        "bodyCenterX": float(0.5 * (c_b[0][0] + c_b[1][0])),
                        "centerY": float(0.5 * (c_b[0][1] + c_b[1][1])),
                    },
                    {
                        "bodyWidth": float(p_b[1][0] - p_b[0][0]),
                        "bodyHeight": float(p_b[1][1] - p_b[0][1]),
                        "bodyMinZ": float(p_b[0][2]),
                        "bodyMaxZ": float(p_b[1][2]),
                        "bodyCenterX": float(0.5 * (p_b[0][0] + p_b[1][0])),
                        "centerY": float(0.5 * (p_b[0][1] + p_b[1][1])),
                    },
                    camera=phone_spec.get("camera"),
                    back_offset=1.4,
                )
                roca_mount = solve_case_to_phone_roca_mount(q_m, p_m, w_m, s_m, num_iters=3)
            align_payload = build_alignment_payload(
                case_rotation=case_R,
                case_translation=case_t,
                case_scale=np.ones(3, dtype=np.float64),
                phone_rotation=case_R,
                phone_translation=case_t,
            )
            alignment_out = {
                "status": "Aligned",
                "rotation": roca_mount["rotation"] if roca_mount else case_R.tolist(),
                "translation": roca_mount["translation"] if roca_mount else case_t.tolist(),
                "scale": roca_mount["scale"] if roca_mount else case_s.tolist(),
                "relative_rotation": align_payload["relative_rotation"],
                "relative_translation": align_payload["relative_translation"],
                "threejs_matrix": roca_mount["threejs_matrix"] if roca_mount else align_payload["threejs_matrix"],
                "alignment_error": round(float(wp["weighted_error"].item()), 6),
                "mount_weighted_error_mm": roca_mount["weighted_error"] if roca_mount else 0.0,
                "mount_correspondences": roca_mount["correspondence_count"] if roca_mount else 0,
                "mount_algorithm": roca_mount["algorithm"] if roca_mount else "ROCA_WeightedProcrustes",
                "confidence": round(float(w_in.mean().item()), 4),
                "correspondence_count": int(q_in.shape[0]),
                "views_used": len(view_correspondences),
                "note": "Multi-view ROCA Weighted Procrustes + IRLS CAD-to-Phone alignment succeeded (Zero-Retrain Base Model).",
            }
        else:
            identity_payload = build_alignment_payload(
                case_rotation=np.eye(3, dtype=np.float64),
                case_translation=np.zeros(3, dtype=np.float64),
                case_scale=np.ones(3, dtype=np.float64),
                phone_rotation=np.eye(3, dtype=np.float64),
                phone_translation=np.zeros(3, dtype=np.float64),
            )
            missing_reasons = []
            if not depth_trained:
                missing_reasons.append("Depth model chưa huấn luyện")
            if not noc_trained:
                missing_reasons.append("NOC model chưa huấn luyện")
            if not missing_reasons:
                missing_reasons.append("Không đủ 2D-3D correspondence hợp lệ")
            alignment_out = {
                "status": "NeedsReview" if exported_case_info else "InsufficientData",
                "rotation": np.eye(3).tolist(),
                "translation": [0.0, 0.0, 0.0],
                "scale": [1.0, 1.0, 1.0],
                "relative_rotation": identity_payload["relative_rotation"],
                "relative_translation": identity_payload["relative_translation"],
                "threejs_matrix": identity_payload["threejs_matrix"],
                "alignment_error": None,
                "confidence": 0.0,
                "correspondence_count": 0,
                "views_used": 0,
                "note": " | ".join(missing_reasons) + ". Cần ROCA weights hoặc thêm góc ảnh rõ nét.",
            }
        result_payload["alignment"] = alignment_out
        self._log(job_id, f"Alignment status: {alignment_out['status']}", progress=85)

        # Fit Validation
        fit_out = self.fit_validation_service.validate(
            phone_mesh=phone_mesh_mm,
            case_mesh=case_mesh_mm,
            phone_dims_mm={"camera_box": phone_spec["camera"]},
            reference_dims={
                "camera_cutout_size": req.reference_dimensions.camera_cutout_size or f"{phone_spec['camera']['w']:.1f}x{phone_spec['camera']['h']:.1f}mm",
                "button_positions": req.reference_dimensions.button_positions or "TemplateSideButtons",
                "port_positions": req.reference_dimensions.port_positions or "TemplateBottomOpen",
            },
            alignment_error_m=alignment_out.get("alignment_error"),
            reconstruction_is_estimated=reconstruction_is_estimated,
        )
        result_payload["fit_validation"] = fit_out
        self._log(job_id, f"Fit validation complete: {fit_out['final_status']} (score={fit_out['fit_score']})", progress=95)

        overall_status = (
            "Completed"
            if (alignment_out["status"] == "Aligned" and fit_out["final_status"] == "Verified")
            else ("InsufficientData" if fit_out["final_status"] == "Insufficient Data" else "NeedsReview")
        )
        self._finalize(job_id, overall_status, 100, result_payload)

    def _finalize(self, job_id: str, status: str, progress: int, result_payload: Dict[str, Any]):
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = status
            job["progress"] = progress
            job["result"] = result_payload
            job["completed_at"] = datetime.now(timezone.utc).isoformat()
            job["logs"].append(f"[{job['completed_at']}] Job finished with status={status}")

    DEVICE_CODE_TO_SLUG = {
        "IPX01": "iphone-x",
        "IP11": "iphone-11",
        "IP11PM": "iphone-11-prm",
        "IP12": "iphone-12",
        "IP12PM": "iphone-12-prm",
        "IP13": "iphone-13",
        "IP13PM": "iphone-13-prm",
        "IP14PM": "iphone-14-prm",
        "IP01": "iphone-15-pro",
        "IP15PM": "iphone-15-pro-max",
        "IP05": "iphone-16-pro-max",
        "IP17PM": "iphone-17-prm",
        "IP18PM": "iphone-18-prm",
        "RMN10P": "redmi-note-10-pro",
    }

    def auto_build_product_3d(
        self,
        product_id: int,
        image_path: str,
        name: str = "",
        case_type_hint: str = "",
        device_code: str = "",
        phone_slug: str = "",
    ) -> Dict[str, Any]:
        """
        Zero-Retrain synchronous 3D reconstruction for Store Admin Add/Update Product:
          1. Segment product photo & classify Smart Template group (ClearTPU / ShockproofArmor / Leather / Silicone)
          2. Perspective-rectify angled case photo into a phone-neutral 512x1024 UV texture
          3. Reuse or build Smart Template Geometry (mm) & export PBR-textured reconstructed_case.glb
        """
        local_path = self._resolve_path(image_path)
        if not local_path:
            raise FileNotFoundError(f"Không tìm thấy ảnh sản phẩm: {image_path}")

        img_bgr = cv2.imread(local_path)
        if img_bgr is None:
            raise ValueError(f"Không đọc được file ảnh: {local_path}")

        slug = (phone_slug or "").strip().lower()
        if not slug and device_code:
            slug = self.DEVICE_CODE_TO_SLUG.get(device_code.strip().upper(), "")
        if not slug:
            slug = "iphone-15-pro"

        det = self.recognition_service.detect_object(img_bgr)
        prod_dir = os.path.join(self.workspace_root, "wwwroot", "uploads", "roca_products", f"prod_{product_id}")
        os.makedirs(prod_dir, exist_ok=True)
        url_prefix = f"/uploads/roca_products/prod_{product_id}"

        seg = self.segmentation_service.segment_image(
            img_bgr,
            bbox=det["bbox"],
            view_type="Rear",
            output_dir=prod_dir,
            file_prefix="auto",
            use_pretrained_maskrcnn=False,
        )
        views = [
            {
                "image_id": product_id,
                "view_type": "Rear",
                "image_bgr": img_bgr,
                "case_mask": seg["masks"]["case_mask"],
                "camera_mask": seg["masks"]["camera_mask"],
            }
        ]
        # Pass case_type_hint + product name hints so visual armor/clear signals can override generic defaults
        template_cls = self.appearance_service.classify_template_group(
            views,
            case_type_hint=case_type_hint,
            material_hint=name,
        )
        template_group = template_cls["template_group"]

        spec = resolve_phone_spec(slug, None)
        tex_abs = os.path.join(prod_dir, "appearance_texture_v2.png")
        tex_url = f"{url_prefix}/appearance_texture_v2.png"
        appearance_info = self.appearance_service.extract_appearance_and_texture(
            views_with_masks=views,
            template_group=template_group,
            output_texture_path=tex_abs,
            material_hint=case_type_hint,
        )
        appearance_info["texture_url"] = tex_url

        geom_res = self.geometry_cache.get_or_build_geometry(
            phone_slug=slug,
            template_group=template_group,
        )
        case_mesh_mm = geom_res["mesh_mm"]
        glb_abs = os.path.join(prod_dir, "reconstructed_case.glb")
        glb_url = f"{url_prefix}/reconstructed_case.glb"
        export_meta = apply_appearance_and_export_glb(case_mesh_mm, appearance_info, glb_abs)

        phone_mm = build_rounded_phone_proxy_mesh(
            spec["width_mm"], spec["length_mm"], spec["thickness_mm"], spec["corner_radius_mm"]
        )
        fit_out = self.fit_validation_service.validate(
            phone_mesh=phone_mm,
            case_mesh=case_mesh_mm,
            phone_dims_mm={"camera_box": spec["camera"]},
            reference_dims={
                "camera_cutout_size": f"{spec['camera']['w']:.1f}x{spec['camera']['h']:.1f}mm",
                "button_positions": "TemplateSideButtons",
                "port_positions": "TemplateBottomOpen",
            },
            reconstruction_is_estimated=False,
        )

        c_b, p_b = case_mesh_mm.bounds, phone_mm.bounds
        q_m, p_m, w_m, s_m = build_case_phone_correspondences(
            {
                "bodyWidth": float(c_b[1][0] - c_b[0][0]),
                "bodyHeight": float(c_b[1][1] - c_b[0][1]),
                "bodyMinZ": float(c_b[0][2]),
                "bodyMaxZ": float(c_b[1][2]),
                "bodyCenterX": float(0.5 * (c_b[0][0] + c_b[1][0])),
                "centerY": float(0.5 * (c_b[0][1] + c_b[1][1])),
            },
            {
                "bodyWidth": float(p_b[1][0] - p_b[0][0]),
                "bodyHeight": float(p_b[1][1] - p_b[0][1]),
                "bodyMinZ": float(p_b[0][2]),
                "bodyMaxZ": float(p_b[1][2]),
                "bodyCenterX": float(0.5 * (p_b[0][0] + p_b[1][0])),
                "centerY": float(0.5 * (p_b[0][1] + p_b[1][1])),
            },
            camera=spec.get("camera"),
            back_offset=1.4,
        )
        roca_mount = solve_case_to_phone_roca_mount(q_m, p_m, w_m, s_m, num_iters=3)
        align_json_path = os.path.join(prod_dir, "alignment.json")
        with open(align_json_path, "w", encoding="utf-8") as af:
            json.dump(roca_mount, af, ensure_ascii=False, indent=2)

        return {
            "success": True,
            "product_id": product_id,
            "phone_slug": slug,
            "template_group": template_group,
            "template_confidence": template_cls["confidence"],
            "texture_url": tex_url,
            "mesh_url": glb_url,
            "geometry_signature": geom_res["geometry_signature"],
            "reused_geometry": bool(geom_res["reused_geometry"]),
            "dimensions_mm": export_meta["dimensions_mm"],
            "fit_score": fit_out["fit_score"],
            "collision_count": fit_out["collision_count"],
            "roca_mount": roca_mount,
        }

