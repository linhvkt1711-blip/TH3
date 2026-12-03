from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ModelTrainingStatus(BaseModel):
    component: str
    trained: bool
    weights_path: Optional[str] = None
    note: str = ""


class ImageAnalysisResult(BaseModel):
    image_id: int
    view_type: str
    image_quality_score: float
    width: int
    height: int
    blur_score: float
    brightness: float
    segmentation_status: str
    processing_status: str
    case_mask_url: Optional[str] = None
    phone_mask_url: Optional[str] = None
    camera_mask_url: Optional[str] = None
    button_mask_url: Optional[str] = None
    port_mask_url: Optional[str] = None
    background_mask_url: Optional[str] = None
    visible_boundary_mask_url: Optional[str] = None
    depth_map_url: Optional[str] = None
    noc_map_url: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)


class PhoneCandidate(BaseModel):
    model_id: str
    model_name: str
    brand: str = ""
    device_code: str = ""
    confidence: float


class RecognitionSummary(BaseModel):
    candidates: List[PhoneCandidate] = Field(default_factory=list)
    confirmed_model_id: Optional[str] = None
    requires_manual_confirmation: bool = True
    detected_case_type: str = "Unknown"
    detected_color: str = "Unknown"
    detected_pattern: str = "Unknown"
    notes: List[str] = Field(default_factory=list)


class RetrievalResult(BaseModel):
    status: str  # Retrieved | NeedsReview | InsufficientData
    cad_id: Optional[str] = None
    similarity: Optional[float] = None
    mesh_url: Optional[str] = None
    canonical_orientation: str = "Y-up,+Z-back"
    note: str = ""

