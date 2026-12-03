from __future__ import annotations

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


ALLOWED_VIEW_TYPES = [
    "Rear",
    "Front",
    "Left",
    "Right",
    "Top",
    "Bottom",
    "Angled",
    "CameraCloseUp",
    "ButtonCloseUp",
    "PortCloseUp",
]


class CaseImageInput(BaseModel):
    image_id: int
    file_url: str
    local_path: str
    view_type: str = "Rear"
    camera_intrinsics: Optional[List[List[float]]] = None
    camera_pose: Optional[Dict[str, object]] = None


class ReferenceDimensions(BaseModel):
    phone_length_mm: Optional[float] = None
    phone_width_mm: Optional[float] = None
    phone_thickness_mm: Optional[float] = None
    case_thickness_mm: Optional[float] = None
    camera_cutout_size: Optional[str] = None
    button_positions: Optional[str] = None
    port_positions: Optional[str] = None


class PhoneTargetInfo(BaseModel):
    phone_model_id: Optional[int] = None
    brand: str = ""
    model: str = ""
    variant: str = ""
    slug: str = ""
    device_code: str = ""
    phone_3d_path: Optional[str] = None
    confirmed_same_phone: bool = False


class CaseJobRequest(BaseModel):
    case_product_id: int
    sku: str = ""
    name: str = ""
    case_type: str = "Silicone"
    color: str = ""
    material: str = ""
    job_type: str = Field(
        default="AnalyzeImages",
        description="AnalyzeImages | Recognition | Reconstruction | ROCAAlignment | ValidateFit",
    )
    images: List[CaseImageInput] = Field(default_factory=list)
    phone_target: PhoneTargetInfo = Field(default_factory=PhoneTargetInfo)
    reference_dimensions: ReferenceDimensions = Field(default_factory=ReferenceDimensions)
    uploaded_case_3d_path: Optional[str] = None
    uploaded_cad_template_path: Optional[str] = None
    uploaded_phone_3d_path: Optional[str] = None

