import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.jobs.process_case_job import CaseReconstructionJobManager
from backend.schemas.case_upload_schema import CaseJobRequest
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

