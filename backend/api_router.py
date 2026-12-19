import os
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.jobs.process_case_job import CaseReconstructionJobManager
from backend.schemas.case_upload_schema import CaseJobRequest
from backend.services.roca.alignment_service import (
    build_case_phone_correspondences,
    solve_case_to_phone_roca_mount,
)
from backend.services.roca.export_service import export_normalized_glb, load_and_normalize_mesh

router = APIRouter(prefix="/api/roca", tags=["ROCA 3D Case Reconstruction"])

_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_job_manager: Optional[CaseReconstructionJobManager] = None


def init_roca_router(yolo_model=None) -> APIRouter:
    global _job_manager
    if _job_manager is None:
        _job_manager = CaseReconstructionJobManager(_WORKSPACE_ROOT, yolo_model=yolo_model)
    elif yolo_model is not None and _job_manager.recognition_service.yolo_model is None:
        _job_manager.recognition_service.yolo_model = yolo_model
    return router


def get_manager() -> CaseReconstructionJobManager:
    global _job_manager
    if _job_manager is None:
        _job_manager = CaseReconstructionJobManager(_WORKSPACE_ROOT)
    return _job_manager


class NormalizeMeshRequest(BaseModel):
    input_path: str
    output_glb_path: str
    unit_hint: str = "auto"


class AutoBuildProduct3DRequest(BaseModel):
    product_id: int
    image_path: str
    name: str = ""
    case_type_hint: str = ""
    device_code: str = ""
    phone_slug: str = ""


class ComputeMountAlignmentRequest(BaseModel):
    case_bounds: Optional[Dict[str, float]] = None
    phone_bounds: Optional[Dict[str, float]] = None
    camera: Optional[Dict[str, float]] = None
    back_offset: float = 0.0014
    num_iters: int = 3
    q_points: Optional[List[List[float]]] = None
    p_points: Optional[List[List[float]]] = None
    weights: Optional[List[float]] = None
    scale: Optional[List[float]] = None


@router.get("/models-status")
def get_models_status() -> Dict[str, Any]:
    mgr = get_manager()
    return {"models": mgr.get_model_statuses()}


@router.post("/jobs")
def submit_reconstruction_job(req: CaseJobRequest) -> Dict[str, Any]:
    mgr = get_manager()
    job_id = mgr.submit_job(req)
    return {"success": True, "job_id": job_id, "status": "Queued"}


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str) -> Dict[str, Any]:
    mgr = get_manager()
    job = mgr.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/normalize-mesh")
def normalize_mesh_endpoint(req: NormalizeMeshRequest) -> Dict[str, Any]:
    try:
        mesh = load_and_normalize_mesh(req.input_path, unit_hint=req.unit_hint)
        info = export_normalized_glb(mesh, req.output_glb_path)
        return {"success": True, **info}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/auto-build-product-3d")
def auto_build_product_3d_endpoint(req: AutoBuildProduct3DRequest) -> Dict[str, Any]:
    try:
        mgr = get_manager()
        return mgr.auto_build_product_3d(
            product_id=req.product_id,
            image_path=req.image_path,
            name=req.name,
            case_type_hint=req.case_type_hint,
            device_code=req.device_code,
            phone_slug=req.phone_slug,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/compute-mount-alignment")
def compute_mount_alignment_endpoint(req: ComputeMountAlignmentRequest) -> Dict[str, Any]:
    try:
        if req.q_points is not None and req.p_points is not None:
            q = np.asarray(req.q_points, dtype=np.float64)
            p = np.asarray(req.p_points, dtype=np.float64)
            w = np.asarray(req.weights if req.weights is not None else np.ones(len(q)), dtype=np.float64)
            s = np.asarray(req.scale if req.scale is not None else [1.0, 1.0, 1.0], dtype=np.float64)
        elif req.case_bounds is not None and req.phone_bounds is not None:
            q, p, w, s = build_case_phone_correspondences(
                req.case_bounds,
                req.phone_bounds,
                camera=req.camera,
                back_offset=req.back_offset,
            )
        else:
            raise ValueError("Provide either (q_points, p_points) or (case_bounds, phone_bounds).")

        res = solve_case_to_phone_roca_mount(q, p, w, s, num_iters=req.num_iters)
        return {"success": True, **res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


