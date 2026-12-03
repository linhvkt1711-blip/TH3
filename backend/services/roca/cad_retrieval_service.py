import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import trimesh


def voxelize_points_trilinear(points: torch.Tensor, grid_size: int = 32) -> torch.Tensor:
    """
    Pure PyTorch differentiable trilinear voxelization of NOC points in [-0.5, 0.5]^3
    into a [1, 1, 32, 32, 32] occupancy density grid in [0, 1] (no PyTorch3D needed).
    """
    grid = torch.zeros(grid_size * grid_size * grid_size, device=points.device, dtype=torch.float32)
    if points.numel() == 0:
        return grid.view(1, 1, grid_size, grid_size, grid_size)

    coords = (points.clamp(-0.5, 0.5) + 0.5) * float(grid_size - 1)
    x0 = torch.floor(coords[:, 0]).long().clamp(0, grid_size - 1)
    y0 = torch.floor(coords[:, 1]).long().clamp(0, grid_size - 1)
    z0 = torch.floor(coords[:, 2]).long().clamp(0, grid_size - 1)
    x1 = (x0 + 1).clamp(0, grid_size - 1)
    y1 = (y0 + 1).clamp(0, grid_size - 1)
    z1 = (z0 + 1).clamp(0, grid_size - 1)

    dx = coords[:, 0] - x0.float()
    dy = coords[:, 1] - y0.float()
    dz = coords[:, 2] - z0.float()

    for cx, wx in ((x0, 1.0 - dx), (x1, dx)):
        for cy, wy in ((y0, 1.0 - dy), (y1, dy)):
            for cz, wz in ((z0, 1.0 - dz), (z1, dz)):
                idx = (cx * grid_size + cy) * grid_size + cz
                grid.index_add_(0, idx, (wx * wy * wz).float())

    grid = grid.view(1, 1, grid_size, grid_size, grid_size)
    max_val = grid.max().clamp(min=1e-6)
    return (grid / max_val).clamp(0.0, 1.0)


def voxelize_mesh_32(mesh: trimesh.Trimesh, grid_size: int = 32) -> np.ndarray:
    """Voxelize a canonical CAD mesh into a 32x32x32 binary occupancy grid."""
    pts, _ = trimesh.sample.sample_surface(mesh, 4096)
    mins = pts.min(axis=0)
    maxs = pts.max(axis=0)
    extents = np.maximum(maxs - mins, 1e-6)
    norm_pts = (pts - (mins + maxs) / 2.0) / extents.max()  # fit inside [-0.5, 0.5]^3
    coords = np.clip((norm_pts + 0.5) * (grid_size - 1), 0, grid_size - 1).astype(int)
    occ = np.zeros((grid_size, grid_size, grid_size), dtype=np.float32)
    occ[coords[:, 0], coords[:, 1], coords[:, 2]] = 1.0
    return occ


class Voxel3DCNN(nn.Module):
    """Symmetric 3D CNN encoder for 32^3 voxelized NOCs or CAD occupancy grids (ROCA Eq. 13-14)."""

    def __init__(self, out_dim: int = 256):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv3d(1, 16, kernel_size=3, stride=2, padding=1),  # 16^3
            nn.BatchNorm3d(16),
            nn.ReLU(inplace=True),
            nn.Conv3d(16, 32, kernel_size=3, stride=2, padding=1),  # 8^3
            nn.BatchNorm3d(32),
            nn.ReLU(inplace=True),
            nn.Conv3d(32, 64, kernel_size=3, stride=2, padding=1),  # 4^3
            nn.BatchNorm3d(64),
            nn.ReLU(inplace=True),
            nn.Flatten(),
            nn.Linear(64 * 4 * 4 * 4, out_dim),
        )

    def forward(self, voxel_grid: torch.Tensor) -> torch.Tensor:
        return self.net(voxel_grid)


class ProxyCompletionDecoder(nn.Module):
    """3DUpCNN decoder for auxiliary proxy completion objective (ROCA Eq. 16)."""

    def __init__(self, embed_dim: int = 256):
        super().__init__()
        self.fc = nn.Linear(embed_dim, 64 * 4 * 4 * 4)
        self.up = nn.Sequential(
            nn.ConvTranspose3d(64, 32, kernel_size=4, stride=2, padding=1),  # 8^3
            nn.ReLU(inplace=True),
            nn.ConvTranspose3d(32, 16, kernel_size=4, stride=2, padding=1),  # 16^3
            nn.ReLU(inplace=True),
            nn.ConvTranspose3d(16, 1, kernel_size=4, stride=2, padding=1),   # 32^3
        )

    def forward(self, z: torch.Tensor) -> torch.Tensor:
        h = F.relu(self.fc(z)).view(-1, 64, 4, 4, 4)
        return self.up(h)


class ROCAGeometryRetrievalModel(nn.Module):
    """
    ROCA Section 3.4:
      z_i = MLP(e_i) + 3DCNN(Voxelize(q_i))
      z_tilde = 3DCNN_CAD(G)
      Trained with Triplet Loss (margin=0.5) + BCE Completion Proxy Loss.
    """

    def __init__(self, shape_dim: int = 512, embed_dim: int = 256):
        super().__init__()
        self.shape_mlp = nn.Sequential(
            nn.Linear(shape_dim, 1024),
            nn.ReLU(inplace=True),
            nn.Linear(1024, embed_dim),
        )
        self.noc_3dcnn = Voxel3DCNN(embed_dim)
        self.cad_3dcnn = Voxel3DCNN(embed_dim)  # Separate weights (different domain)
        self.completion_decoder = ProxyCompletionDecoder(embed_dim)

    def encode_observation(self, shape_code: torch.Tensor, noc_points: torch.Tensor) -> torch.Tensor:
        vox = voxelize_points_trilinear(noc_points).to(shape_code.device)
        z = self.shape_mlp(shape_code.unsqueeze(0)) + self.noc_3dcnn(vox)
        return F.normalize(z, p=2, dim=-1)

    def encode_cad_grid(self, cad_grid: torch.Tensor) -> torch.Tensor:
        return F.normalize(self.cad_3dcnn(cad_grid), p=2, dim=-1)

    def compute_losses(
        self,
        z_anchor: torch.Tensor,
        z_pos: torch.Tensor,
        z_neg: torch.Tensor,
        gt_pos_grid: torch.Tensor,
    ) -> Dict[str, torch.Tensor]:
        d_pos = torch.sum((z_anchor - z_pos) ** 2, dim=-1)
        d_neg = torch.sum((z_anchor - z_neg) ** 2, dim=-1)
        triplet_loss = torch.clamp(d_pos - d_neg + 0.5, min=0.0).mean()
        comp_logits = self.completion_decoder(z_anchor)
        comp_loss = F.binary_cross_entropy_with_logits(comp_logits, gt_pos_grid)
        return {
            "triplet_loss": triplet_loss,
            "completion_loss": comp_loss,
            "total_loss": triplet_loss + comp_loss,
        }


@dataclass
class CaseCADEntry:
    cad_id: str
    product_id: Optional[int]
    mesh_path: str
    mesh_url: str
    canonical_orientation: str
    bounding_box_mm: List[float]
    scale_metadata: Dict[str, float]
    compatible_phone_models: List[str] = field(default_factory=list)
    geometry_embedding: Optional[List[float]] = None
    texture_url: Optional[str] = None
    source_info: str = "Unknown"


class CaseCADDatabase:
    """Persistent registry of Phone Case CAD models and their geometry embeddings."""

    def __init__(self, index_path: str):
        self.index_path = index_path
        self.entries: Dict[str, CaseCADEntry] = {}
        self.load()

    def load(self):
        if os.path.isfile(self.index_path):
            with open(self.index_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for item in raw:
                entry = CaseCADEntry(**item)
                self.entries[entry.cad_id] = entry

    def save(self):
        os.makedirs(os.path.dirname(self.index_path), exist_ok=True)
        with open(self.index_path, "w", encoding="utf-8") as f:
            json.dump([e.__dict__ for e in self.entries.values()], f, indent=2, ensure_ascii=False)

    def register_entry(self, entry: CaseCADEntry):
        self.entries[entry.cad_id] = entry
        self.save()


class CADRetrievalService:
    """
    Geometry-aware CAD Retrieval.
    Nếu chưa có model embedding huấn luyện hoặc không tìm thấy CAD phù hợp trong ngưỡng tương đồng,
    trả về NeedsReview hoặc InsufficientData — tuyệt đối không chọn CAD ngẫu nhiên.
    """

    SIMILARITY_THRESHOLD = 0.65

    def __init__(
        self,
        cad_db: CaseCADDatabase,
        weights_path: Optional[str] = None,
        device: Optional[str] = None,
    ):
        self.cad_db = cad_db
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.weights_path = weights_path
        self.trained = bool(weights_path and os.path.isfile(weights_path))
        self.model: Optional[ROCAGeometryRetrievalModel] = None
        if self.trained:
            self.load_weights(weights_path)

    def load_weights(self, weights_path: str):
        model = ROCAGeometryRetrievalModel().to(self.device)
        model.load_state_dict(torch.load(weights_path, map_location=self.device))
        model.eval()
        self.model = model
        self.weights_path = weights_path
        self.trained = True

    def training_status(self) -> Dict[str, Any]:
        return {
            "component": "CADRetrievalService (ROCA 3DCNN + Triplet Embedding)",
            "trained": self.trained,
            "weights_path": self.weights_path if self.trained else None,
            "registered_cads": len(self.cad_db.entries),
            "note": (
                "Geometry-aware CAD retrieval model loaded."
                if self.trained
                else "Chưa có checkpoint CAD retrieval (cad_retrieval_model.pth); "
                "chỉ dùng được khi Admin upload trực tiếp model 3D ốp/CAD hoặc sau khi huấn luyện."
            ),
        }

    def retrieve(
        self,
        shape_code: Optional[torch.Tensor],
        noc_points: Optional[torch.Tensor],
        phone_slug: Optional[str] = None,
        uploaded_case_mesh_url: Optional[str] = None,
        template_group: Optional[str] = None,
    ) -> Dict[str, Any]:
        if uploaded_case_mesh_url:
            return {
                "status": "Retrieved",
                "cad_id": "admin_uploaded_case",
                "similarity": 1.0,
                "mesh_url": uploaded_case_mesh_url,
                "canonical_orientation": "Y-up,+Z-back",
                "note": "Sử dụng trực tiếp model 3D / CAD ốp do Admin tải lên.",
            }

        if not self.trained or self.model is None:
            return {
                "status": "NeedsReview",
                "cad_id": None,
                "similarity": None,
                "mesh_url": None,
                "note": "CAD retrieval embedding chưa được huấn luyện; không tự chọn CAD ngẫu nhiên.",
            }

        if shape_code is None or noc_points is None or noc_points.shape[0] < 6:
            return {
                "status": "InsufficientData",
                "cad_id": None,
                "similarity": None,
                "mesh_url": None,
                "note": "Thiếu NOC hoặc shape_code hợp lệ để truy xuất CAD.",
            }

        candidates = [
            e for e in self.cad_db.entries.values()
            if e.geometry_embedding and (not phone_slug or not e.compatible_phone_models or phone_slug in e.compatible_phone_models)
        ]
        if template_group:
            grouped = [e for e in candidates if f"SmartTemplate:{template_group}".lower() in (e.source_info or "").lower()]
            if grouped:
                candidates = grouped
        if not candidates:
            return {
                "status": "InsufficientData",
                "cad_id": None,
                "similarity": None,
                "mesh_url": None,
                "note": "CaseCADDatabase chưa có CAD tương thích đã index embedding.",
            }

        with torch.no_grad():
            z_query = self.model.encode_observation(shape_code.to(self.device), noc_points.to(self.device)).squeeze(0)

        best_entry = None
        best_sim = -1.0
        for entry in candidates:
            z_cad = torch.tensor(entry.geometry_embedding, device=self.device, dtype=torch.float32)
            sim = float(F.cosine_similarity(z_query.unsqueeze(0), z_cad.unsqueeze(0)).item())
            if sim > best_sim:
                best_sim = sim
                best_entry = entry

        if best_entry is None or best_sim < self.SIMILARITY_THRESHOLD:
            return {
                "status": "NeedsReview",
                "cad_id": best_entry.cad_id if best_entry else None,
                "similarity": round(best_sim, 4) if best_entry else None,
                "mesh_url": None,
                "note": f"Không có CAD vượt ngưỡng tương đồng ({self.SIMILARITY_THRESHOLD}); yêu cầu Admin kiểm tra.",
            }

        return {
            "status": "Retrieved",
            "cad_id": best_entry.cad_id,
            "similarity": round(best_sim, 4),
            "mesh_url": best_entry.mesh_url,
            "canonical_orientation": best_entry.canonical_orientation,
            "note": "Truy xuất CAD thành công bằng geometry-aware nearest neighbor.",
        }

