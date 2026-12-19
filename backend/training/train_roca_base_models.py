"""
Train-Once ROCA Base Models & Smart Template CAD Registry Builder.

Mục tiêu kiến trúc:
  - Huấn luyện MỘT LẦN (Train-Once) bộ model nền tảng để hiểu cấu trúc chung của ốp lưng:
      1. CaseSemanticSegNet       -> backend/models/roca_weights/case_segmentation.pth
      2. ROCADepthEstimator       -> backend/models/roca_weights/depth_model.pth
      3. ROCANOCAlignmentNetwork  -> backend/models/roca_weights/noc_alignment_model.pth
      4. ROCAGeometryRetrievalModel -> backend/models/roca_weights/cad_retrieval_model.pth
  - Đăng ký toàn bộ Smart Template CADs (ClearTPU, ShockproofArmor, Leather, Silicone)
    cho tất cả các dòng máy trong PHONE_SPEC_LIBRARY vào CaseCADDatabase
    (backend/models/case_cad/index.json) với geometry_embedding đã index sẵn.
  - Khi Admin thêm mẫu ốp mới, hệ thống chỉ SUY LUẬN (Zero-Retrain Inference).
"""

import argparse
import json
import os
import shutil
import sys
from typing import Dict, List, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import trimesh

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend.services.roca.cad_retrieval_service import (
    CaseCADDatabase,
    CaseCADEntry,
    ROCAGeometryRetrievalModel,
    voxelize_mesh_32,
)
from backend.services.roca.depth_projection import depth_to_camera_points
from backend.services.roca.depth_service import ROCADepthEstimator, masked_berhu_loss
from backend.services.roca.export_service import export_normalized_glb
from backend.services.roca.noc_prediction_service import ROCANOCAlignmentNetwork
from backend.services.roca.segmentation_service import CaseSemanticSegNet
from backend.services.roca.template_cad_service import (
    PHONE_SPEC_LIBRARY,
    TEMPLATE_GROUP_PROFILES,
    build_smart_template_case_mesh,
)
from backend.training.synthetic_roca_dataset import random_rotation_matrix


def render_textured_synthetic_sample(
    mesh_mm: trimesh.Trimesh,
    img_size: int = 160,
    rng: np.random.Generator = None,
) -> Dict[str, np.ndarray]:
    """
    Render a synthetic multi-view sample with realistic case color, background clutter,
    camera-cutout phone region (class 2), case body (class 1), depth (m), and NOC [-0.5, 0.5]^3.
    """
    if rng is None:
        rng = np.random.default_rng(42)

    mesh_m = mesh_mm.copy()
    mesh_m.apply_scale(0.001)
    pts_local, _ = trimesh.sample.sample_surface(mesh_m, 4500)
    ext = np.maximum(mesh_m.extents, 1e-6)
    noc_gt = np.clip(pts_local / ext.reshape(1, 3), -0.5, 0.5).astype(np.float32)

    scale_gt = ext.astype(np.float32)
    R_gt = random_rotation_matrix(rng)
    t_gt = np.array(
        [rng.uniform(-0.025, 0.025), rng.uniform(-0.025, 0.025), rng.uniform(0.30, 0.42)],
        dtype=np.float32,
    )
    p_cam = (noc_gt * scale_gt.reshape(1, 3)) @ R_gt + t_gt.reshape(1, 3)

    focal = float(img_size) * 1.2
    cx = img_size / 2.0
    cy = img_size / 2.0
    K = np.array([[focal, 0.0, cx], [0.0, focal, cy], [0.0, 0.0, 1.0]], dtype=np.float32)

    z = p_cam[:, 2]
    valid = z > 0.05
    u = np.round((p_cam[valid, 0] / z[valid]) * focal + cx).astype(int)
    v = np.round((p_cam[valid, 1] / z[valid]) * focal + cy).astype(int)
    z_v = z[valid]
    noc_v = noc_gt[valid]

    bg_val = int(rng.integers(190, 245))
    rgb = np.full((img_size, img_size, 3), bg_val, dtype=np.uint8)
    depth = np.zeros((img_size, img_size), dtype=np.float32)
    case_mask = np.zeros((img_size, img_size), dtype=np.uint8)
    seg_label = np.zeros((img_size, img_size), dtype=np.int64)  # 0=bg, 1=case, 2=phone/cam
    noc_map = np.zeros((img_size, img_size, 3), dtype=np.float32)

    base_color = rng.integers(30, 220, size=3, dtype=np.int32)
    order = np.argsort(z_v)
    for idx in order:
        px, py = u[idx], v[idx]
        if 0 <= px < img_size and 0 <= py < img_size:
            if case_mask[py, px] == 0 or z_v[idx] < depth[py, px]:
                case_mask[py, px] = 255
                seg_label[py, px] = 1
                depth[py, px] = z_v[idx]
                noc_map[py, px] = noc_v[idx]
                shade = float(np.clip(1.15 - (z_v[idx] - 0.30) * 1.8, 0.55, 1.25))
                col = np.clip(base_color * shade, 10, 250).astype(np.uint8)
                rgb[py, px] = col

    # Close sparse projection holes so mask & RGB look solid
    kernel = np.ones((3, 3), np.uint8)
    case_mask = cv2.morphologyEx(case_mask, cv2.MORPH_CLOSE, kernel)
    seg_label[case_mask > 0] = 1
    rgb = cv2.inpaint(rgb, ((case_mask > 0) & (depth == 0)).astype(np.uint8) * 255, 2, cv2.INPAINT_TELEA)
    if np.any(depth > 0):
        # Fill tiny raster holes in depth with local dilation
        dil_d = cv2.dilate(depth, kernel)
        fill_hole = (case_mask > 0) & (depth == 0) & (dil_d > 0)
        depth[fill_hole] = dil_d[fill_hole]

    # Mark inner camera cutout pocket as phone/camera (class 2) if visible
    ys, xs = np.where(case_mask > 0)
    if len(xs) > 20:
        x1, x2 = int(xs.min()), int(xs.max())
        y1, y2 = int(ys.min()), int(ys.max())
        cw = max(4, int((x2 - x1) * 0.28))
        ch = max(4, int((y2 - y1) * 0.22))
        cx1 = x1 + int((x2 - x1) * 0.12)
        cy1 = y1 + int((y2 - y1) * 0.10)
        rgb[cy1:cy1 + ch, cx1:cx1 + cw] = [20, 22, 26]
        seg_label[cy1:cy1 + ch, cx1:cx1 + cw] = 2
        case_mask[cy1:cy1 + ch, cx1:cx1 + cw] = 0

    return {
        "rgb": rgb,
        "case_mask": case_mask,
        "seg_label": seg_label,
        "depth": depth,
        "noc_map": noc_map,
        "K": K,
        "R_gt": R_gt,
        "t_gt": t_gt,
        "scale_gt": scale_gt,
    }


def train_once_all_base_models(
    workspace_root: str = ROOT_DIR,
    output_weights_dir: Optional[str] = None,
    dataset_dir: Optional[str] = None,
    samples_per_template: int = 16,
    seed: int = 2026,
    register_cads: bool = True,
    prepare_data_only: bool = False,
):
    if samples_per_template < 1:
        raise ValueError("samples_per_template must be at least 1.")
    weights_dir = output_weights_dir or os.path.join(
        workspace_root, "backend", "models", "roca_weights"
    )
    cad_dir = os.path.join(workspace_root, "backend", "models", "case_cad")
    os.makedirs(weights_dir, exist_ok=True)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    rng = np.random.default_rng(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    print("[1/4] Building canonical Smart Template CAD meshes...")
    representative_phones = ["iphone-x", "iphone-13", "iphone-15-pro", "iphone-16-pro-max", "redmi-note-10-pro"]
    cad_meshes: List[trimesh.Trimesh] = []
    for slug in representative_phones:
        for grp in TEMPLATE_GROUP_PROFILES.keys():
            mesh_mm, _ = build_smart_template_case_mesh(slug, grp)
            cad_meshes.append(mesh_mm)

    print(
        f"[2/4] Generating synthetic dataset "
        f"({len(cad_meshes) * samples_per_template} views @ 160x160)..."
    )
    samples: List[Dict[str, np.ndarray]] = []
    sample_metadata: List[Dict[str, str]] = []
    split_by_group: Dict[tuple, str] = {}
    for slug in representative_phones:
        groups = list(TEMPLATE_GROUP_PROFILES.keys())
        rng.shuffle(groups)
        if len(groups) < 3:
            raise RuntimeError("At least three template groups are needed for train/validation/test splits.")
        train_group_count = len(groups) - 2
        split_by_group.update(
            {(slug, group): "train" for group in groups[:train_group_count]}
        )
        split_by_group[(slug, groups[train_group_count])] = "validation"
        for group in groups[train_group_count + 1:]:
            split_by_group[(slug, group)] = "test"

    for slug in representative_phones:
        for group in TEMPLATE_GROUP_PROFILES:
            mesh_mm, _ = build_smart_template_case_mesh(slug, group)
            split = split_by_group[(slug, group)]
            for view_index in range(samples_per_template):
                sample = render_textured_synthetic_sample(mesh_mm, img_size=160, rng=rng)
                rgb = sample["rgb"].astype(np.float32)
                channel_gain = rng.uniform(0.8, 1.2, size=(1, 1, 3))
                contrast = rng.uniform(0.75, 1.25)
                brightness = rng.uniform(-24.0, 24.0)
                noise = rng.normal(0.0, 4.0, size=rgb.shape)
                sample["rgb"] = np.clip(
                    (rgb - 127.5) * contrast * channel_gain + 127.5 + brightness + noise,
                    0,
                    255,
                ).astype(np.uint8)
                samples.append(sample)
                sample_metadata.append(
                    {
                        "phone_slug": slug,
                        "template_group": group,
                        "split": split,
                        "sample_index": str(view_index),
                    }
                )

    dataset_dir = dataset_dir or os.path.join(
        workspace_root, "backend", "training", "roca_training_data"
    )
    os.makedirs(dataset_dir, exist_ok=True)
    split_counts: Dict[str, int] = {}
    sample_fields = (
        "rgb",
        "case_mask",
        "seg_label",
        "depth",
        "noc_map",
        "K",
        "R_gt",
        "t_gt",
        "scale_gt",
    )
    for split in ("train", "validation", "test"):
        split_indices = [
            index
            for index, metadata in enumerate(sample_metadata)
            if metadata["split"] == split
        ]
        split_samples = [samples[index] for index in split_indices]
        split_meta = [sample_metadata[index] for index in split_indices]
        split_counts[split] = len(split_samples)
        if not split_samples:
            raise RuntimeError(f"Synthetic dataset split '{split}' is empty.")
        np.savez_compressed(
            os.path.join(dataset_dir, f"{split}.npz"),
            **{
                field: np.stack([sample[field] for sample in split_samples])
                for field in sample_fields
            },
            phone_slug=np.asarray([item["phone_slug"] for item in split_meta]),
            template_group=np.asarray([item["template_group"] for item in split_meta]),
            sample_index=np.asarray([item["sample_index"] for item in split_meta]),
        )
    with open(os.path.join(dataset_dir, "manifest.json"), "w", encoding="utf-8") as manifest:
        json.dump(
            {
                "seed": seed,
                "samples_per_template": samples_per_template,
                "image_size": 160,
                "split_grouping": "phone_slug + template_group",
                "counts": split_counts,
            },
            manifest,
            indent=2,
        )
    train_samples = [
        sample
        for sample, metadata in zip(samples, sample_metadata)
        if metadata["split"] == "train"
    ]
    validation_samples = [
        sample
        for sample, metadata in zip(samples, sample_metadata)
        if metadata["split"] == "validation"
    ]
    test_samples = [
        sample
        for sample, metadata in zip(samples, sample_metadata)
        if metadata["split"] == "test"
    ]
    print(
        f"  Saved dataset at {dataset_dir}: "
        f"train={len(train_samples)}, validation={len(validation_samples)}, "
        f"test={len(test_samples)}"
    )
    if prepare_data_only:
        return

    # --- Model 1: CaseSemanticSegNet ---
    seg_path = os.path.join(weights_dir, "case_segmentation.pth")
    seg_net = CaseSemanticSegNet(num_classes=3).to(device)
    opt_seg = torch.optim.Adam(seg_net.parameters(), lr=1.5e-3)
    ce_loss = nn.CrossEntropyLoss()
    seg_net.train()
    for epoch in range(4):
        total_seg = 0.0
        for s in train_samples:
            x = torch.from_numpy(s["rgb"]).permute(2, 0, 1).float().unsqueeze(0).to(device) / 255.0
            y = torch.from_numpy(s["seg_label"]).unsqueeze(0).to(device)
            opt_seg.zero_grad()
            loss = ce_loss(seg_net(x), y)
            loss.backward()
            opt_seg.step()
            total_seg += float(loss.item())
        seg_net.eval()
        val_seg = 0.0
        with torch.no_grad():
            for s in validation_samples:
                x = torch.from_numpy(s["rgb"]).permute(2, 0, 1).float().unsqueeze(0).to(device) / 255.0
                y = torch.from_numpy(s["seg_label"]).unsqueeze(0).to(device)
                val_seg += float(ce_loss(seg_net(x), y).item())
        seg_net.train()
        print(
            f"  Seg epoch {epoch + 1}/4 "
            f"train={total_seg / len(train_samples):.4f} "
            f"validation={val_seg / len(validation_samples):.4f}"
        )
    torch.save(seg_net.state_dict(), seg_path)
    seg_net.eval()

    # --- Model 2: ROCADepthEstimator ---
    depth_path = os.path.join(weights_dir, "depth_model.pth")
    depth_net = ROCADepthEstimator(pretrained_backbone=False).to(device)
    opt_depth = torch.optim.Adam(depth_net.parameters(), lr=1e-3)
    depth_net.train()
    for epoch in range(3):
        total_d = 0.0
        for s in train_samples:
            x = torch.from_numpy(s["rgb"]).permute(2, 0, 1).float().unsqueeze(0).to(device) / 255.0
            d_gt = torch.from_numpy(s["depth"]).unsqueeze(0).unsqueeze(0).to(device)
            m_t = torch.from_numpy((s["case_mask"] > 0).astype(np.float32)).unsqueeze(0).unsqueeze(0).to(device)
            opt_depth.zero_grad()
            pred_d, _ = depth_net(x)
            loss = masked_berhu_loss(pred_d, d_gt, m_t)
            loss.backward()
            opt_depth.step()
            total_d += float(loss.item())
        depth_net.eval()
        val_depth = 0.0
        with torch.no_grad():
            for s in validation_samples:
                x = torch.from_numpy(s["rgb"]).permute(2, 0, 1).float().unsqueeze(0).to(device) / 255.0
                d_gt = torch.from_numpy(s["depth"]).unsqueeze(0).unsqueeze(0).to(device)
                m_t = torch.from_numpy((s["case_mask"] > 0).astype(np.float32)).unsqueeze(0).unsqueeze(0).to(device)
                pred_d, _ = depth_net(x)
                val_depth += float(masked_berhu_loss(pred_d, d_gt, m_t).item())
        depth_net.train()
        print(
            f"  Depth epoch {epoch + 1}/3 "
            f"train={total_d / len(train_samples):.4f} "
            f"validation={val_depth / len(validation_samples):.4f}"
        )
    torch.save(depth_net.state_dict(), depth_path)
    depth_net.eval()

    # --- Model 3: ROCANOCAlignmentNetwork ---
    noc_path = os.path.join(weights_dir, "noc_alignment_model.pth")
    noc_net = ROCANOCAlignmentNetwork(feat_channels=128, shape_dim=512).to(device)
    opt_noc = torch.optim.Adam(noc_net.parameters(), lr=1e-3)
    noc_net.train()
    for epoch in range(4):
        total_n = 0.0
        valid_steps = 0
        predicted_input_probability = 0.1 + 0.6 * epoch / 3.0
        for s in train_samples:
            x = torch.from_numpy(s["rgb"]).permute(2, 0, 1).float().unsqueeze(0).to(device) / 255.0
            with torch.no_grad():
                pred_depth, feat_d = depth_net(x)
                use_predicted_inputs = rng.random() < predicted_input_probability
                if use_predicted_inputs:
                    pred_segmentation = seg_net(x).argmax(dim=1).squeeze(0)
                    mask_np = (pred_segmentation == 1).cpu().numpy().astype(np.uint8) * 255
                    depth_input = pred_depth.squeeze(0).squeeze(0)
                else:
                    mask_np = s["case_mask"]
                    depth_input = torch.from_numpy(s["depth"]).to(device)

            if not np.any(mask_np):
                continue
            K_t = torch.from_numpy(s["K"]).to(device)
            pixels, points_p = depth_to_camera_points(
                depth_input,
                torch.from_numpy((mask_np > 0).astype(np.uint8)).to(device),
                K_t,
                stride=4,
            )
            if points_p.shape[0] < 8:
                continue

            roi_feat = F.interpolate(feat_d, size=(32, 32), mode="bilinear", align_corners=False)
            mask_t = torch.from_numpy((mask_np > 0).astype(np.float32)).unsqueeze(0).unsqueeze(0).to(device)
            roi_mask = F.interpolate(mask_t, size=(32, 32), mode="nearest")

            e_i = noc_net.aggregator(roi_feat, roi_mask).squeeze(0)
            out = noc_net.predict_noc_and_weights(
                e_i,
                points_p,
                torch.ones(points_p.shape[0], device=device),
            )

            uv_long = pixels.long()
            noc_gt_pts = torch.from_numpy(s["noc_map"][uv_long[:, 1].cpu().numpy(), uv_long[:, 0].cpu().numpy()]).to(device)
            gt_mask = torch.from_numpy((s["case_mask"] > 0).astype(np.uint8)).to(device)
            gt_depth = torch.from_numpy(s["depth"]).to(device)
            valid_gt = (
                gt_mask[uv_long[:, 1], uv_long[:, 0]].bool()
                & torch.isfinite(gt_depth[uv_long[:, 1], uv_long[:, 0]])
                & (gt_depth[uv_long[:, 1], uv_long[:, 0]] > 0)
            )
            if int(valid_gt.sum().item()) < 6:
                continue
            scale_gt_t = torch.from_numpy(s["scale_gt"]).to(device)
            t_gt_t = torch.from_numpy(s["t_gt"]).to(device)

            loss_noc = F.l1_loss(out["q"][valid_gt], noc_gt_pts[valid_gt])
            loss_weights = F.binary_cross_entropy(
                out["weights"],
                valid_gt.to(dtype=out["weights"].dtype),
            )
            loss_scale = F.l1_loss(out["scale"], scale_gt_t)
            loss_trans = F.smooth_l1_loss(out["t_init"], t_gt_t)
            alignment = noc_net.solve_alignment(
                out["q"], points_p, out["weights"], out["scale"]
            )
            rotation_gt_t = torch.from_numpy(s["R_gt"]).to(device)
            loss_rotation = F.smooth_l1_loss(alignment["rotation"], rotation_gt_t)
            loss_alignment_translation = F.smooth_l1_loss(
                alignment["translation"], t_gt_t
            )
            loss_alignment_points = F.smooth_l1_loss(
                alignment["aligned_points"][valid_gt], points_p[valid_gt]
            )
            loss = (
                loss_noc
                + loss_weights
                + 0.5 * loss_scale
                + 0.5 * loss_trans
                + loss_rotation
                + loss_alignment_translation
                + loss_alignment_points
            )

            opt_noc.zero_grad()
            loss.backward()
            opt_noc.step()
            total_n += float(loss.item())
            valid_steps += 1
        if valid_steps == 0:
            raise RuntimeError(
                f"NOC training epoch {epoch + 1} had no valid correspondence samples."
            )
        print(f"  NOC epoch {epoch + 1}/4 loss={total_n / max(1, valid_steps):.4f}")
    torch.save(noc_net.state_dict(), noc_path)

    # --- Model 4: keep retrieval weights paired with the active CAD embeddings ---
    ret_path = os.path.join(weights_dir, "cad_retrieval_model.pth")
    if register_cads:
        print("[3/4] Training ROCAGeometryRetrievalModel (Triplet + Completion Proxy)...")
        ret_net = ROCAGeometryRetrievalModel().to(device)
        opt_ret = torch.optim.Adam(ret_net.parameters(), lr=1e-3)
        grids = [
            torch.from_numpy(voxelize_mesh_32(m)).unsqueeze(0).unsqueeze(0).to(device)
            for m in cad_meshes
        ]

        ret_net.train()
        for epoch in range(5):
            total_r = 0.0
            for i in range(len(grids)):
                pos_grid = grids[i]
                neg_grid = grids[(i + 1) % len(grids)]
                pts, _ = trimesh.sample.sample_surface(cad_meshes[i], 256)
                ext = np.maximum(cad_meshes[i].extents, 1e-6)
                noc_t = torch.from_numpy(
                    np.clip(pts / ext, -0.5, 0.5).astype(np.float32)
                ).to(device)
                shape_code = torch.zeros(512, device=device)
                shape_code[i % 16] = 1.0

                z_anc = ret_net.encode_observation(shape_code, noc_t)
                z_pos = ret_net.encode_cad_grid(pos_grid)
                z_neg = ret_net.encode_cad_grid(neg_grid)
                losses = ret_net.compute_losses(z_anc, z_pos, z_neg, pos_grid)

                opt_ret.zero_grad()
                losses["total_loss"].backward()
                opt_ret.step()
                total_r += float(losses["total_loss"].item())
            print(f"  CAD Retrieval epoch {epoch + 1}/5 loss={total_r / len(grids):.4f}")
        torch.save(ret_net.state_dict(), ret_path)
        ret_net.eval()
    else:
        active_retrieval_weights = os.path.join(
            workspace_root, "backend", "models", "roca_weights", "cad_retrieval_model.pth"
        )
        if not os.path.isfile(active_retrieval_weights):
            raise FileNotFoundError(
                f"Active CAD retrieval checkpoint not found: {active_retrieval_weights}"
            )
        if os.path.abspath(active_retrieval_weights) != os.path.abspath(ret_path):
            shutil.copy2(active_retrieval_weights, ret_path)

    if register_cads:
        print("[4/4] Registering Smart Template CADs into CaseCADDatabase...")
        cad_db = CaseCADDatabase(os.path.join(cad_dir, "index.json"))
        for slug in PHONE_SPEC_LIBRARY.keys():
            for grp in TEMPLATE_GROUP_PROFILES.keys():
                cad_id = f"tpl_{slug}_{grp.lower()}"
                mesh_mm, _ = build_smart_template_case_mesh(slug, grp)
                glb_rel = f"/uploads/roca_template_cads/{cad_id}.glb"
                glb_abs = os.path.join(workspace_root, "wwwroot", "uploads", "roca_template_cads", f"{cad_id}.glb")
                export_info = export_normalized_glb(mesh_mm, glb_abs)
                with torch.no_grad():
                    g_t = torch.from_numpy(voxelize_mesh_32(mesh_mm)).unsqueeze(0).unsqueeze(0).to(device)
                    emb = ret_net.encode_cad_grid(g_t).squeeze(0).cpu().tolist()
                dims = export_info["dimensions_mm"]
                cad_db.register_entry(
                    CaseCADEntry(
                        cad_id=cad_id,
                        product_id=None,
                        mesh_path=glb_abs,
                        mesh_url=glb_rel,
                        canonical_orientation="Y-up,+Z-back",
                        bounding_box_mm=[dims["width_x"], dims["length_y"], dims["thickness_z"]],
                        scale_metadata={
                            "x": round(dims["width_x"] / 1000.0, 5),
                            "y": round(dims["length_y"] / 1000.0, 5),
                            "z": round(dims["thickness_z"] / 1000.0, 5),
                        },
                        compatible_phone_models=[slug],
                        geometry_embedding=emb,
                        source_info=f"SmartTemplate:{grp}",
                    )
                )
        print(f"Registered {len(cad_db.entries)} Smart Template CADs.")
    print(f"Done! Trained checkpoints saved to {weights_dir}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train ROCA base models on synthetic samples.")
    parser.add_argument("--samples-per-template", type=int, default=16)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument(
        "--prepare-data-only",
        action="store_true",
        help="Generate and persist the grouped train/validation/test data without training models.",
    )
    parser.add_argument(
        "--dataset-dir",
        default=os.path.join(ROOT_DIR, "backend", "training", "roca_training_data"),
    )
    parser.add_argument(
        "--weights-dir",
        default=os.path.join(ROOT_DIR, "backend", "models", "roca_weights_candidate"),
        help="Save candidate checkpoints separately; active checkpoints are not overwritten.",
    )
    parser.add_argument(
        "--register-cads",
        action="store_true",
        help="Also write generated CADs into the active web upload registry.",
    )
    args = parser.parse_args()
    train_once_all_base_models(
        output_weights_dir=args.weights_dir,
        dataset_dir=args.dataset_dir,
        samples_per_template=args.samples_per_template,
        seed=args.seed,
        register_cads=args.register_cads,
        prepare_data_only=args.prepare_data_only,
    )

