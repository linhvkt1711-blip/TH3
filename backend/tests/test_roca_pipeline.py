import os
import sys
import tempfile

import numpy as np
import pytest
import torch
import trimesh

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend.schemas.case_upload_schema import ALLOWED_VIEW_TYPES, CaseImageInput, CaseJobRequest
from backend.services.roca.alignment_service import (
    build_alignment_payload,
    make_case_to_phone_transform,
    row_transform_to_threejs_matrix4,
    transform_case_mesh,
)
from backend.services.roca.cad_retrieval_service import (
    CADRetrievalService,
    CaseCADDatabase,
    CaseCADEntry,
    ROCAGeometryRetrievalModel,
    voxelize_mesh_32,
)
from backend.services.roca.depth_projection import depth_to_camera_points
from backend.services.roca.depth_service import DepthEstimationService, masked_berhu_loss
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
from backend.services.roca.noc_prediction_service import (
    NOCPredictionService,
    ROCANOCAlignmentNetwork,
)
from backend.services.roca.segmentation_service import CaseSegmentationService
from backend.services.roca.weighted_procrustes import weighted_procrustes
from backend.training.synthetic_roca_dataset import (
    random_rotation_matrix,
    render_synthetic_case_sample,
    train_retrieval_proxy_step,
)


def _make_synthetic_phone_photo(w: int = 320, h: int = 480) -> np.ndarray:
    img = np.full((h, w, 3), 230, dtype=np.uint8)
    # Draw phone case silhouette
    img[60:420, 70:250] = (55, 65, 90)
    # Draw dark camera island in top-left of phone back
    img[75:145, 85:155] = (18, 18, 22)
    return img


# 1. Multi-view upload schema
def test_schema_and_multiview_upload_validation():
    assert set(["Rear", "Front", "Left", "Right", "Top", "Bottom", "Angled", "CameraCloseUp", "ButtonCloseUp", "PortCloseUp"]).issubset(set(ALLOWED_VIEW_TYPES))
    req = CaseJobRequest(
        case_product_id=1,
        sku="TEST-01",
        name="Test Case",
        images=[
            CaseImageInput(image_id=1, file_url="/a.jpg", local_path="a.jpg", view_type="Rear"),
            CaseImageInput(image_id=2, file_url="/b.jpg", local_path="b.jpg", view_type="Left"),
        ],
    )
    assert len(req.images) == 2
    assert req.images[1].view_type == "Left"


# 2. Image quality & view classification
def test_view_type_and_image_quality_analysis():
    sharp = _make_synthetic_phone_photo()
    blurry = np.full_like(sharp, 128)
    q_sharp = evaluate_image_quality(sharp)
    q_blur = evaluate_image_quality(blurry)
    assert q_sharp["quality_score"] > q_blur["quality_score"]
    assert q_sharp["width"] == 320 and q_sharp["height"] == 480


# 3. Phone recognition does not auto-confirm low confidence / unknown
def test_phone_recognition_honesty_low_confidence(tmp_path):
    blank = np.full((240, 240, 3), 200, dtype=np.uint8)
    p = tmp_path / "blank.png"
    import cv2
    cv2.imwrite(str(p), blank)

    rec = ProductRecognitionService(yolo_model=None)
    summary = rec.recognize_multiview([{"local_path": str(p), "view_type": "Rear"}])
    assert summary["confirmed_model_id"] is None
    assert summary["requires_manual_confirmation"] is True


# 4. Segmentation masks separation
def test_segmentation_masks_and_separation():
    img = _make_synthetic_phone_photo()
    seg_svc = CaseSegmentationService(weights_path=None)
    assert seg_svc.training_status()["trained"] is False

    out = seg_svc.segment_image(img, bbox=[65, 55, 255, 425], view_type="Rear")
    masks = out["masks"]
    expected_keys = {
        "phone_body_mask",
        "case_mask",
        "camera_mask",
        "button_mask",
        "port_mask",
        "background_mask",
        "visible_boundary_mask",
    }
    assert expected_keys == set(masks.keys())
    # Ensure phone_body_mask and case_mask are strictly disjoint
    overlap = np.logical_and(masks["case_mask"] > 0, masks["phone_body_mask"] > 0)
    assert int(np.sum(overlap)) == 0
    assert out["segmentation_status"] == "HeuristicUntrained"


# 5. Depth projection strictly respects case_mask
def test_depth_projection_masked_only():
    H, W = 64, 64
    depth = torch.full((H, W), 0.40, dtype=torch.float32)
    mask = torch.zeros((H, W), dtype=torch.uint8)
    mask[16:32, 20:40] = 1
    K = torch.tensor([[100.0, 0.0, 32.0], [0.0, 100.0, 32.0], [0.0, 0.0, 1.0]])

    pixels, points = depth_to_camera_points(depth, mask, K, stride=2)
    assert pixels.shape[0] > 0
    assert points.shape[0] == pixels.shape[0]
    # Every projected pixel must lie inside mask
    for u, v in pixels.long().tolist():
        assert int(mask[v, u]) == 1
    # Verify pinhole formula X = (u - cx) * Z / fx
    u0, v0 = pixels[0]
    x0, y0, z0 = points[0]
    assert torch.isclose(z0, torch.tensor(0.40))
    assert torch.isclose(x0, (u0 - 32.0) * 0.40 / 100.0, atol=1e-5)
    assert torch.isclose(y0, (v0 - 32.0) * 0.40 / 100.0, atol=1e-5)


# 6. NOC prediction bounds & untrained reporting
def test_noc_prediction_unit_cube_and_untrained_guard():
    untrained_noc = NOCPredictionService(weights_path=None)
    assert untrained_noc.training_status()["trained"] is False

    net = ROCANOCAlignmentNetwork(feat_channels=128, shape_dim=512)
    net.eval()
    roi_feat = torch.randn(1, 128, 32, 32)
    roi_mask = torch.ones(1, 1, 32, 32)
    with torch.no_grad():
        e_i = net.aggregator(roi_feat, roi_mask).squeeze(0)
        pts = torch.randn(40, 3) * 0.05 + torch.tensor([0.0, 0.0, 0.35])
        probs = torch.ones(40)
        out = net.predict_noc_and_weights(e_i, pts, probs)
    assert out["q"].shape == (40, 3)
    assert float(out["q"].min()) >= -0.5 - 1e-6
    assert float(out["q"].max()) <= 0.5 + 1e-6
    assert float(out["weights"].min()) >= 0.0 and float(out["weights"].max()) <= 1.0


# 7. CAD Retrieval & Triplet + Completion training step
def test_cad_retrieval_triplet_and_untrained_guard(tmp_path):
    db = CaseCADDatabase(str(tmp_path / "cad_index.json"))
    retrieval_untrained = CADRetrievalService(db, weights_path=None)
    res = retrieval_untrained.retrieve(torch.zeros(512), torch.zeros(10, 3))
    assert res["status"] == "NeedsReview"
    assert res["mesh_url"] is None

    # Train 2-epoch proxy step on 2 distinct synthetic CADs
    m1 = build_estimated_parametric_case_mesh(146.6, 70.6, 8.25, 1.2)
    m2 = build_estimated_parametric_case_mesh(163.0, 77.6, 8.25, 2.0)
    w_path = str(tmp_path / "cad_retrieval.pth")
    loss = train_retrieval_proxy_step([m1, m2], epochs=2, save_path=w_path)
    assert loss >= 0.0
    assert os.path.isfile(w_path)

    retrieval = CADRetrievalService(db, weights_path=w_path)
    assert retrieval.trained is True
    with torch.no_grad():
        g1 = torch.from_numpy(voxelize_mesh_32(m1)).unsqueeze(0).unsqueeze(0)
        emb1 = retrieval.model.encode_cad_grid(g1).squeeze(0).tolist()
    db.register_entry(
        CaseCADEntry(
            cad_id="case_15pro",
            product_id=1,
            mesh_path="case_15pro.glb",
            mesh_url="/models/cases/case_15pro.glb",
            canonical_orientation="Y-up,+Z-back",
            bounding_box_mm=[73.0, 149.0, 9.45],
            scale_metadata={"x": 0.073, "y": 0.149, "z": 0.00945},
            compatible_phone_models=["iphone-15-pro"],
            geometry_embedding=emb1,
        )
    )
    # Query with identical observation embedding
    pts, _ = trimesh.sample.sample_surface(m1, 256)
    noc_t = torch.from_numpy(np.clip(pts / m1.extents, -0.5, 0.5).astype(np.float32))
    out = retrieval.retrieve(torch.ones(512) * 0.1, noc_t, phone_slug="iphone-15-pro")
    assert out["status"] in ("Retrieved", "NeedsReview")


# 8. Weighted Procrustes exact synthetic pose recovery (with outliers down-weighted)
def test_weighted_procrustes_synthetic_pose_recovery():
    rng = np.random.default_rng(123)
    torch.manual_seed(123)

    q = torch.rand(200, 3, dtype=torch.float64) - 0.5
    scale_gt = torch.tensor([0.073, 0.149, 0.010], dtype=torch.float64)
    R_gt = torch.from_numpy(random_rotation_matrix(rng)).double()
    t_gt = torch.tensor([0.025, -0.018, 0.36], dtype=torch.float64)

    p = (q * scale_gt.unsqueeze(0)) @ R_gt + t_gt.unsqueeze(0)
    weights = torch.ones(200, dtype=torch.float64)

    # Corrupt 20 points as gross outliers with zero confidence weight
    p[:20] += torch.tensor([0.5, -0.4, 0.3], dtype=torch.float64)
    weights[:20] = 0.0

    res = weighted_procrustes(q, p, weights, scale_gt)
    rot_err = float(torch.norm(res["rotation"] - R_gt))
    trans_err = float(torch.norm(res["translation"] - t_gt))
    assert rot_err < 1e-5
    assert trans_err < 1e-5
    assert float(res["weighted_error"]) < 1e-5
    assert torch.isclose(torch.det(res["rotation"]), torch.tensor(1.0, dtype=torch.float64), atol=1e-5)


# 9. Multi-view fusion & MAD outlier rejection
def test_multiview_fusion_and_outlier_rejection():
    rng = np.random.default_rng(7)
    q_full = torch.rand(120, 3, dtype=torch.float64) - 0.5
    scale_gt = torch.tensor([0.072, 0.148, 0.010], dtype=torch.float64)
    R_case = torch.from_numpy(random_rotation_matrix(rng)).double()
    t_case = torch.tensor([0.01, 0.02, 0.03], dtype=torch.float64)
    p_world = (q_full * scale_gt) @ R_case + t_case

    views = []
    for k in range(3):
        sl = slice(k * 40, (k + 1) * 40)
        cam_R = torch.from_numpy(random_rotation_matrix(rng)).double()
        cam_t = torch.tensor([0.1 * k, -0.05, 0.35], dtype=torch.float64)
        # world = p_cam @ cam_R + cam_t => p_cam = (world - cam_t) @ cam_R.T
        p_cam = (p_world[sl] - cam_t) @ cam_R.T
        w = torch.ones(40, dtype=torch.float64)
        if k == 0:
            p_cam[0] += torch.tensor([1.0, 1.0, 1.0], dtype=torch.float64)  # gross outlier
        views.append({"q": q_full[sl], "p_camera": p_cam, "weights": w, "camera_R": cam_R, "camera_t": cam_t})

    merged = merge_multiview_correspondences(views)
    q_in, p_in, w_in = filter_correspondence_outliers(merged["q"], merged["p"], merged["weights"], scale_gt)
    assert q_in.shape[0] < 120  # outlier rejected

    wp = weighted_procrustes(q_in, p_in, w_in, scale_gt)
    assert float(torch.norm(wp["rotation"] - R_case)) < 1e-4
    assert float(torch.norm(wp["translation"] - t_case)) < 1e-4


# 10. Case-to-phone relative transform & Three.js matrix equivalence
def test_case_to_phone_transform_and_threejs_matrix():
    rng = np.random.default_rng(99)
    R_phone = random_rotation_matrix(rng).astype(np.float64)
    t_phone = np.array([0.05, -0.02, 0.40], dtype=np.float64)
    R_case = random_rotation_matrix(rng).astype(np.float64)
    t_case = np.array([0.06, -0.01, 0.39], dtype=np.float64)
    scale = np.array([1.02, 1.02, 1.05], dtype=np.float64)

    payload = build_alignment_payload(R_case, t_case, scale, R_phone, t_phone)
    rel_R = np.array(payload["relative_rotation"])
    rel_t = np.array(payload["relative_translation"])
    M_three = np.array(payload["threejs_matrix"]).reshape(4, 4).T  # column-major -> row-major 4x4

    verts = np.random.randn(20, 3) * 0.05
    v_row = transform_case_mesh(verts, rel_R, rel_t, scale)

    verts_hom = np.hstack([verts, np.ones((20, 1))])
    v_three = (M_three @ verts_hom.T).T[:, :3]
    assert np.allclose(v_row, v_three, atol=1e-6)


# 11. Mesh collision & Fit validation
def test_fit_validation_collision_and_clearance():
    validator = FitValidationService()
    phone_mm = trimesh.creation.box(extents=[70.6, 146.6, 8.25])
    good_case_mm = build_estimated_parametric_case_mesh(146.6, 70.6, 8.25, 1.2)
    res_good = validator.validate(phone_mm, good_case_mm, reconstruction_is_estimated=True)
    assert res_good["collision_count"] == 0
    assert res_good["final_status"] == "Needs Review"  # never Verified when estimated/unverified cutouts

    # Penetrating case smaller than phone -> must be Rejected
    bad_case_mm = trimesh.creation.box(extents=[50.0, 100.0, 5.0])
    res_bad = validator.validate(phone_mm, bad_case_mm, reconstruction_is_estimated=False)
    assert res_bad["collision_count"] > 0
    assert res_bad["final_status"] == "Rejected"


# 12. GLB export & millimeter normalization
def test_glb_export_and_mm_normalization(tmp_path):
    box_m = trimesh.creation.box(extents=[0.072, 0.148, 0.010])
    src_obj = tmp_path / "case_m.obj"
    box_m.export(str(src_obj))

    norm_mm = load_and_normalize_mesh(str(src_obj), unit_hint="auto")
    assert np.allclose(sorted(norm_mm.extents), [10.0, 72.0, 148.0], atol=0.1)

    out_glb = tmp_path / "out.glb"
    meta = export_normalized_glb(norm_mm, str(out_glb))
    assert os.path.isfile(str(out_glb))
    assert meta["dimensions_mm"]["length_y"] == pytest.approx(148.0, abs=0.2)

    reloaded = trimesh.load(str(out_glb), force="mesh")
    assert len(reloaded.vertices) > 0


# 13. Three.js viewer contract + FastAPI ROCA router + synthetic depth/berHu check
def test_studio_threejs_rendering_contract_and_api():
    studio_path = os.path.join(ROOT_DIR, "Views", "TryOn3D", "Studio.cshtml")
    js_path = os.path.join(ROOT_DIR, "wwwroot", "js", "tryon-studio.js")
    with open(studio_path, "r", encoding="utf-8") as f:
        studio_html = f.read()
    with open(js_path, "r", encoding="utf-8") as f:
        studio_js = f.read()

    assert "setCameraPresetView('front')" in studio_html
    assert "setCameraPresetView('back')" in studio_html
    assert "dockVerificationBadge" in studio_html
    assert "setCameraPresetView(preset)" in studio_js
    assert "fitFbxCameraOpening" in studio_js

    # Test synthetic sample + berHu loss
    m = build_estimated_parametric_case_mesh(146.6, 70.6, 8.25, 1.2)
    m.apply_scale(0.001)
    sample = render_synthetic_case_sample(m, img_size=64)
    assert sample["depth"].shape == (64, 64)
    assert float(sample["noc_map"].min()) >= -0.5 and float(sample["noc_map"].max()) <= 0.5
    loss_val = masked_berhu_loss(
        torch.from_numpy(sample["depth"]).unsqueeze(0).unsqueeze(0) + 0.01,
        torch.from_numpy(sample["depth"]).unsqueeze(0).unsqueeze(0),
        torch.from_numpy(sample["mask"] > 0).unsqueeze(0).unsqueeze(0),
    )
    assert float(loss_val) > 0.0

    # Test FastAPI ROCA router handlers & async background job manager end-to-end
    from fastapi import FastAPI
    from backend.api_router import get_job_status, get_models_status, init_roca_router, submit_reconstruction_job

    app = FastAPI()
    app.include_router(init_roca_router())
    body = get_models_status()
    assert len(body["models"]) >= 5

    # Submit a real background job with synthetic Rear image + reference dims (using trained base models -> Zero-Retrain!)
    import cv2, time
    with tempfile.TemporaryDirectory() as td:
        img_path = os.path.join(td, "rear.png")
        cv2.imwrite(img_path, _make_synthetic_phone_photo())
        job_req = CaseJobRequest(
            case_product_id=999,
            sku="SYNTH-999",
            name="Synthetic Test Case",
            case_type="ShockproofArmor",
            job_type="ValidateFit",
            images=[CaseImageInput(image_id=1, file_url="/rear.png", local_path=img_path, view_type="Rear")],
            phone_target={"slug": "iphone-15-pro", "brand": "Apple", "model": "iPhone 15 Pro"},
            reference_dimensions={"phone_length_mm": 146.6, "phone_width_mm": 70.6, "phone_thickness_mm": 8.25, "case_thickness_mm": 2.4},
        )
        created = submit_reconstruction_job(job_req)
        assert created["success"] is True
        job_id = created["job_id"]
        for _ in range(120):
            st = get_job_status(job_id)
            if st["status"] in ("Completed", "NeedsReview", "InsufficientData", "Failed"):
                break
            time.sleep(0.1)
        assert st["status"] in ("Completed", "NeedsReview")
        assert st["result"]["fit_validation"]["collision_count"] == 0
        assert st["result"]["alignment"]["status"] == "Aligned"
        assert st["result"]["case_3d_asset"]["template_group"] == "ShockproofArmor"
        assert st["result"]["case_3d_asset"]["mesh_url"].endswith(".glb")


# 14. Smart Template CAD groups + Geometry/Appearance separation & Geometry Reuse
def test_smart_template_and_geometry_appearance_reuse(tmp_path):
    from backend.services.roca.appearance_service import AppearanceExtractionService, apply_appearance_and_export_glb
    from backend.services.roca.template_cad_service import (
        GeometryCacheManager,
        PHONE_SPEC_LIBRARY,
        build_rounded_phone_proxy_mesh,
    )

    spec = PHONE_SPEC_LIBRARY["iphone-15-pro"]
    phone_mm = build_rounded_phone_proxy_mesh(
        spec["width_mm"], spec["length_mm"], spec["thickness_mm"], spec["corner_radius_mm"]
    )
    validator = FitValidationService()
    cache = GeometryCacheManager(str(tmp_path / "geom_cache"))
    app_svc = AppearanceExtractionService()

    # Build Silicone geometry once (new)
    g1 = cache.get_or_build_geometry("iphone-15-pro", "Silicone")
    assert g1["reused_geometry"] is False
    # Same phone + same template group (different color/texture only) -> MUST reuse geometry
    g2 = cache.get_or_build_geometry("iphone-15-pro", "Silicone")
    assert g2["reused_geometry"] is True
    assert g1["geometry_signature"] == g2["geometry_signature"]
    # Different template group (ShockproofArmor with reinforced corners) -> MUST build new geometry
    g3 = cache.get_or_build_geometry("iphone-15-pro", "ShockproofArmor")
    assert g3["reused_geometry"] is False
    assert g3["geometry_signature"] != g1["geometry_signature"]

    for g_res in (g1, g3):
        fit = validator.validate(
            phone_mm,
            g_res["mesh_mm"],
            phone_dims_mm={"camera_box": spec["camera"]},
            reference_dims={"camera_cutout_size": "35x36mm"},
            reconstruction_is_estimated=False,
        )
        assert fit["collision_count"] == 0
        assert fit["camera_alignment"] == "ClearCutout"

    # Extract appearance texture & export PBR GLB
    img = _make_synthetic_phone_photo()
    mask = np.zeros(img.shape[:2], dtype=np.uint8)
    mask[60:420, 70:250] = 255
    tex_path = str(tmp_path / "app_tex.png")
    app_info = app_svc.extract_appearance_and_texture(
        [{"image_bgr": img, "case_mask": mask, "view_type": "Rear"}],
        template_group="ClearTPU",
        output_texture_path=tex_path,
    )
    assert os.path.isfile(tex_path)
    out_glb = str(tmp_path / "final_case.glb")
    glb_meta = apply_appearance_and_export_glb(g1["mesh_mm"], app_info, out_glb)
    assert os.path.isfile(out_glb)
    assert glb_meta["vertex_count"] > 0


def test_case_texture_removes_source_camera_and_preserves_artwork(tmp_path):
    from PIL import Image
    from backend.services.roca.appearance_service import AppearanceExtractionService

    image = np.full((480, 240, 3), (40, 40, 40), dtype=np.uint8)
    image[20:460, 50:190] = (180, 180, 180)
    image[40:100, 58:82] = (8, 8, 8)
    image[210:245, 120:155] = (0, 0, 240)

    case_mask = np.zeros(image.shape[:2], dtype=np.uint8)
    case_mask[20:460, 50:190] = 255
    camera_mask = np.zeros_like(case_mask)
    camera_mask[40:100, 58:82] = 255
    output_path = str(tmp_path / "phone_neutral_texture.png")

    AppearanceExtractionService().extract_appearance_and_texture(
        [{
            "image_bgr": image,
            "case_mask": case_mask,
            "camera_mask": camera_mask,
            "view_type": "Rear",
        }],
        template_group="Silicone",
        output_texture_path=output_path,
    )

    texture = np.asarray(Image.open(output_path).convert("RGB"))
    source_camera_center = (int((70 - 50) / 139 * 511), int((70 - 20) / 439 * 1023))
    camera_patch = texture[
        source_camera_center[1] - 4:source_camera_center[1] + 5,
        source_camera_center[0] - 4:source_camera_center[0] + 5,
    ]
    assert float(camera_patch.mean()) > 40.0

    artwork_center = (int((137 - 50) / 139 * 511), int((227 - 20) / 439 * 1023))
    artwork_patch = texture[
        artwork_center[1] - 4:artwork_center[1] + 5,
        artwork_center[0] - 4:artwork_center[0] + 5,
    ]
    assert float(artwork_patch[:, :, 0].mean()) > 150.0
    assert float(artwork_patch[:, :, 1].mean()) < 50.0


def test_case_texture_uses_phone_outline_when_segmentation_includes_background(tmp_path):
    from PIL import Image
    from backend.services.roca.appearance_service import AppearanceExtractionService

    image = np.full((480, 480, 3), (35, 35, 35), dtype=np.uint8)
    image[35:445, 155:325] = (180, 180, 180)
    image[130:150, 250:270] = (0, 0, 240)
    full_frame_mask = np.full(image.shape[:2], 255, dtype=np.uint8)
    output_path = str(tmp_path / "phone_outline_texture.png")

    AppearanceExtractionService().extract_appearance_and_texture(
        [{"image_bgr": image, "case_mask": full_frame_mask, "view_type": "Rear"}],
        template_group="Silicone",
        output_texture_path=output_path,
    )

    texture = np.asarray(Image.open(output_path).convert("RGB"))
    artwork_patch = texture[255:275, 305:330]
    assert float(artwork_patch[:, :, 0].mean()) > 150.0
    assert float(artwork_patch[:, :, 1].mean()) < 50.0


# 15. Calibrated corners, camera bars, buttons & bottom ports across ALL 14 phones
def test_all_14_phones_calibrated_fit_and_cutouts():
    from backend.services.roca.template_cad_service import (
        PHONE_SPEC_LIBRARY,
        build_rounded_phone_proxy_mesh,
        build_smart_template_case_mesh,
    )

    assert len(PHONE_SPEC_LIBRARY) >= 14
    validator = FitValidationService()
    for slug, spec in PHONE_SPEC_LIBRARY.items():
        phone_mm = build_rounded_phone_proxy_mesh(
            spec["width_mm"], spec["length_mm"], spec["thickness_mm"], spec["corner_radius_mm"]
        )
        for grp in ("ClearTPU", "Silicone", "ShockproofArmor"):
            mesh_mm, meta = build_smart_template_case_mesh(slug, grp)
            fit = validator.validate(
                phone_mm,
                mesh_mm,
                phone_dims_mm={"camera_box": spec["camera"]},
                reconstruction_is_estimated=False,
            )
            assert fit["collision_count"] == 0, f"{slug}/{grp} failed collision check"
            assert fit["camera_alignment"] == "ClearCutout", f"{slug}/{grp} failed camera check"
            # Verify bottom port slot opening around x=0, z=0 on bottom edge (vertices should leave central port gap open)
            v = mesh_mm.vertices
            bottom_center_z = v[(v[:, 1] < -(spec["length_mm"] / 2.0 + 0.2)) & (np.abs(v[:, 0]) < 4.0), 2]
            assert not np.any(np.abs(bottom_center_z) < 0.8), f"{slug}/{grp} bottom port should be open through z=0"

    # iPhone 17/18 Pro Max full-width camera bar check
    assert PHONE_SPEC_LIBRARY["iphone-17-prm"]["camera"]["w"] >= 65.0
    assert PHONE_SPEC_LIBRARY["iphone-18-prm"]["camera"]["w"] >= 65.0


# 16. Optical disambiguation: iPhone X pill+logo overrides YOLO iphone-13 confusion
def test_iphone_x_optical_disambiguation_vs_iphone13_and_redmi():
    from AI_Service.modules.phone_classifier import classify_phone

    # Synthetic white/silver iPhone X rear (bright body, narrow dark vertical pill + center flash + Apple logo)
    img = np.full((640, 360, 3), 232, dtype=np.uint8)
    # Dark outer pad around phone to mimic photo on dark blanket
    canvas = np.full((760, 560, 3), 65, dtype=np.uint8)
    canvas[60:700, 100:460] = img
    # Vertical pill camera top-left inside phone
    canvas[88:208, 128:180] = (20, 20, 22)
    # Bright central flash inside vertical pill
    import cv2
    cv2.circle(canvas, (154, 148), 9, (240, 240, 240), -1)
    # Apple logo in upper center
    cv2.circle(canvas, (280, 250), 26, (30, 30, 34), -1)

    res = classify_phone(canvas, [40, 20, 520, 740], direct_model_id="iphone-13", direct_confidence=0.91)
    assert res is not None
    assert res["model_id"] == "iphone-x"


# 17. Genuine ROCA IRLS Weighted Procrustes CAD-to-Phone mount preserves exact calibrated coordinates
def test_roca_irls_weighted_procrustes_mount_preserves_exact_fit():
    from backend.api_router import ComputeMountAlignmentRequest, compute_mount_alignment_endpoint
    from backend.services.roca.alignment_service import (
        build_case_phone_correspondences,
        solve_case_to_phone_roca_mount,
    )
    from backend.services.roca.weighted_procrustes import irls_weighted_procrustes

    # A) IRLS Weighted Procrustes recovers exact 6DoF pose even with heavy outlier noise despite uniform initial weights
    rng = np.random.default_rng(99)
    q = torch.rand(120, 3, dtype=torch.float64) - 0.5
    s_gt = torch.tensor([0.080, 0.163, 0.010], dtype=torch.float64)
    R_gt = torch.from_numpy(random_rotation_matrix(rng)).double()
    t_gt = torch.tensor([-0.015, 0.022, 0.004], dtype=torch.float64)
    p = (q * s_gt.unsqueeze(0)) @ R_gt + t_gt.unsqueeze(0)
    p[:12] += torch.tensor([0.35, -0.25, 0.40], dtype=torch.float64)
    res_1 = irls_weighted_procrustes(q, p, torch.ones(120, dtype=torch.float64), s_gt, num_iters=1)
    res_irls = irls_weighted_procrustes(q, p, torch.ones(120, dtype=torch.float64), s_gt, num_iters=8)
    assert float(torch.norm(res_irls["rotation"] - R_gt)) < float(torch.norm(res_1["rotation"] - R_gt))
    assert float(torch.norm(res_irls["rotation"] - R_gt)) < 1e-4
    assert float(torch.norm(res_irls["translation"] - t_gt)) < 1e-4

    # B) iPhone 13 Pro Max shifted-Z GLB test: ROCA mount keeps exact bodyCenterX, bodyMaxZ + 0.0014, and R=I
    case_bounds = {
        "bodyWidth": 0.0803, "bodyHeight": 0.1638, "bodyMinZ": -0.0033, "bodyMaxZ": 0.0049,
        "bodyCenterX": 0.0, "centerY": 0.0,
    }
    phone_bounds = {
        "bodyWidth": 0.0770, "bodyHeight": 0.1608, "bodyMinZ": -0.00410, "bodyMaxZ": 0.00282,
        "bodyCenterX": 0.00012, "centerY": 0.0,
    }
    cam = {"x": -0.0168, "y": 0.0572}
    q_c, p_c, w_c, s_c = build_case_phone_correspondences(case_bounds, phone_bounds, camera=cam, back_offset=0.0014)
    mount = solve_case_to_phone_roca_mount(q_c, p_c, w_c, s_c, num_iters=3)
    assert mount["algorithm"] == "ROCA_IRLS_WeightedProcrustes"
    assert mount["weighted_error"] < 1e-4
    assert len(mount["threejs_matrix"]) == 16

    # Verify solved matrix transforms case backplane (z=0.0049) cleanly onto phone back + 1.4mm (0.00422m)
    R_m = np.array(mount["rotation"], dtype=np.float64)
    t_m = np.array(mount["translation"], dtype=np.float64)
    s_vec = np.array(mount["scale"], dtype=np.float64)
    back_pt = (np.array([0.0, 0.0, 0.0049]) * s_vec) @ R_m + t_m
    assert abs(float(back_pt[0]) - 0.00012) < 1e-4
    assert abs(float(back_pt[2]) - (0.00282 + 0.0014)) < 1e-4

    # C) FastAPI endpoint contract
    api_res = compute_mount_alignment_endpoint(
        ComputeMountAlignmentRequest(case_bounds=case_bounds, phone_bounds=phone_bounds, camera=cam)
    )
    assert api_res["success"] is True
    assert api_res["algorithm"] == "ROCA_IRLS_WeightedProcrustes"


def test_roca_weights_directory_can_select_candidate_without_fallback(tmp_path, monkeypatch):
    from backend.jobs.process_case_job import _resolve_roca_weights_dir

    monkeypatch.delenv("ROCA_WEIGHTS_DIR", raising=False)
    default_dir = _resolve_roca_weights_dir(str(tmp_path))
    assert default_dir == str(tmp_path / "backend" / "models" / "roca_weights")

    candidate_dir = tmp_path / "candidate_weights"
    candidate_dir.mkdir()
    monkeypatch.setenv("ROCA_WEIGHTS_DIR", "candidate_weights")
    assert _resolve_roca_weights_dir(str(tmp_path)) == str(candidate_dir)

    monkeypatch.setenv("ROCA_WEIGHTS_DIR", "missing_weights")
    with pytest.raises(FileNotFoundError, match="Configured ROCA weights directory not found"):
        _resolve_roca_weights_dir(str(tmp_path))


