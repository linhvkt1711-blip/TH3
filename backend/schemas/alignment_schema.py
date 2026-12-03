from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class AlignmentOutput(BaseModel):
    status: str  # Aligned | NeedsReview | InsufficientData | Failed
    rotation: List[List[float]]
    translation: List[float]
    scale: List[float]
    relative_rotation: List[List[float]]
    relative_translation: List[float]
    threejs_matrix: List[float]
    alignment_error: Optional[float] = None
    confidence: float = 0.0
    correspondence_count: int = 0
    views_used: int = 0
    note: str = ""


class FitValidationOutput(BaseModel):
    fit_score: float
    collision_count: int
    max_penetration_mm: Optional[float] = None
    clearance_report: Dict[str, Any] = Field(default_factory=dict)
    camera_alignment: str = "Unverified"
    button_alignment: str = "Unverified"
    port_alignment: str = "Unverified"
    geometry_confidence: float = 0.0
    final_status: str = "Insufficient Data"  # Verified | Needs Review | Insufficient Data | Rejected
    warnings: List[str] = Field(default_factory=list)

