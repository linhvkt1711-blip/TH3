"""Evaluate trained ROCA checkpoints on the persisted held-out synthetic test split."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Dict, List

import cv2
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import torch

ROOT_DIR = Path(__file__).resolve().parents[2]

from backend.services.roca.correspondence_service import CorrespondenceService
from backend.services.roca.depth_service import DepthEstimationService
from backend.services.roca.noc_prediction_service import NOCPredictionService
from backend.services.roca.segmentation_service import CaseSegmentationService
from backend.services.roca.weighted_procrustes import weighted_procrustes

PHONE_NAMES = {
    "iphone-x": "iPhone X",
    "iphone-13": "iPhone 13",
    "iphone-15-pro": "iPhone 15 Pro",
    "iphone-16-pro-max": "iPhone 16 Pro Max",
}
MAX_TRANSLATION_ERROR_MM = 2.0
MAX_ROTATION_ERROR_DEG = 2.0
MAX_SCALE_RELATIVE_ERROR_PERCENT = 10.0


def _rotation_error_degrees(estimated: np.ndarray, expected: np.ndarray) -> float:
    relative = estimated @ expected.T
    cosine = np.clip((np.trace(relative) - 1.0) / 2.0, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosine)))


def _evaluate_sample(
    sample: Dict[str, np.ndarray],
    slug: str,
    template_group: str,
    sample_index: int,
    segmentation: CaseSegmentationService,
    depth_estimator: DepthEstimationService,
    correspondence_service: CorrespondenceService,
) -> Dict[str, object]:
    image_bgr = cv2.cvtColor(sample["rgb"], cv2.COLOR_RGB2BGR)
    segmentation_result = segmentation.segment_image(image_bgr, view_type="Rear")
    case_mask = segmentation_result["masks"]["case_mask"]
    depth_result = depth_estimator.infer_depth(image_bgr)

    correspondences = correspondence_service.build_view_correspondences(
        depth=depth_result["depth"],
        feat_d=depth_result["features_d"],
        case_mask=case_mask,
        K=torch.from_numpy(sample["K"]),
    )
    row: Dict[str, object] = {
        "phone_slug": slug,
        "phone_name": PHONE_NAMES[slug],
        "template_group": template_group,
        "sample_index": sample_index,
        "correspondence_status": correspondences.get("status", "unknown"),
        "correspondence_count": (
            int(correspondences["p_camera"].shape[0])
            if correspondences.get("status") == "ok"
            else 0
        ),
        "translation_error_mm": None,
        "rotation_error_deg": None,
        "scale_relative_error_percent": None,
        "passed_9dof_thresholds": False,
    }
    if correspondences.get("status") != "ok":
        return row

    result = weighted_procrustes(
        correspondences["q"],
        correspondences["p_camera"],
        correspondences["weights"],
        correspondences["scale"],
    )
    estimated_rotation = result["rotation"].detach().cpu().numpy()
    estimated_translation = result["translation"].detach().cpu().numpy()
    estimated_scale = result["scale"].detach().cpu().numpy()

    translation_error_mm = float(
        np.linalg.norm(estimated_translation - sample["t_gt"]) * 1000.0
    )
    rotation_error_deg = _rotation_error_degrees(estimated_rotation, sample["R_gt"])
    scale_relative_error_percent = float(
        np.max(np.abs(estimated_scale - sample["scale_gt"]) / sample["scale_gt"]) * 100.0
    )
    passed = (
        translation_error_mm <= MAX_TRANSLATION_ERROR_MM
        and rotation_error_deg <= MAX_ROTATION_ERROR_DEG
        and scale_relative_error_percent <= MAX_SCALE_RELATIVE_ERROR_PERCENT
    )
    row.update(
        {
            "translation_error_mm": translation_error_mm,
            "rotation_error_deg": rotation_error_deg,
            "scale_relative_error_percent": scale_relative_error_percent,
            "passed_9dof_thresholds": passed,
        }
    )
    return row


def _summarize_phone(slug: str, rows: List[Dict[str, object]]) -> Dict[str, object]:
    phone_rows = [row for row in rows if row["phone_slug"] == slug]
    valid_rows = [row for row in phone_rows if row["correspondence_status"] == "ok"]
    passed = sum(bool(row["passed_9dof_thresholds"]) for row in phone_rows)
    return {
        "phone_slug": slug,
        "phone_name": PHONE_NAMES[slug],
        "samples": len(phone_rows),
        "valid_alignments": len(valid_rows),
        "alignment_accuracy_percent": 100.0 * passed / len(phone_rows),
        "mean_translation_error_mm": (
            float(np.mean([float(row["translation_error_mm"]) for row in valid_rows]))
            if valid_rows
            else None
        ),
        "mean_rotation_error_deg": (
            float(np.mean([float(row["rotation_error_deg"]) for row in valid_rows]))
            if valid_rows
            else None
        ),
        "mean_scale_relative_error_percent": (
            float(
                np.mean(
                    [float(row["scale_relative_error_percent"]) for row in valid_rows]
                )
            )
            if valid_rows
            else None
        ),
    }


def run_benchmark(
    output_dir: Path,
    dataset_dir: Path,
    weights_dir: Path,
) -> tuple[Path, Path]:
    expected_weights = (
        weights_dir / "case_segmentation.pth",
        weights_dir / "depth_model.pth",
        weights_dir / "noc_alignment_model.pth",
    )
    missing = [str(path) for path in expected_weights if not path.is_file()]
    if missing:
        raise FileNotFoundError("Required trained checkpoints not found: " + ", ".join(missing))

    test_data_path = dataset_dir / "test.npz"
    if not test_data_path.is_file():
        raise FileNotFoundError(
            f"Held-out test data not found: {test_data_path}. "
            "Run train_roca_base_models.py to generate the persisted splits."
        )

    device = "cuda" if torch.cuda.is_available() else "cpu"
    segmentation = CaseSegmentationService(str(expected_weights[0]), device)
    depth_estimator = DepthEstimationService(str(expected_weights[1]), device)
    noc_service = NOCPredictionService(str(expected_weights[2]), device)
    if not segmentation.custom_case_head_trained or not depth_estimator.trained or not noc_service.trained:
        raise RuntimeError("One or more trained alignment checkpoints failed to load.")
    correspondence_service = CorrespondenceService(noc_service)

    rows: List[Dict[str, object]] = []
    fields = (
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
    with np.load(test_data_path, allow_pickle=False) as test_data:
        for index, slug_value in enumerate(test_data["phone_slug"]):
            slug = str(slug_value)
            if slug not in PHONE_NAMES:
                continue
            sample = {field: test_data[field][index] for field in fields}
            rows.append(
                _evaluate_sample(
                    sample,
                    slug,
                    str(test_data["template_group"][index]),
                    int(test_data["sample_index"][index]),
                    segmentation,
                    depth_estimator,
                    correspondence_service,
                )
            )
    if not rows:
        raise RuntimeError(
            f"No supported iPhone samples found in held-out split: {test_data_path}"
        )

    summaries = [
        _summarize_phone(slug, rows)
        for slug in PHONE_NAMES
        if any(row["phone_slug"] == slug for row in rows)
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "alignment_training_data_by_phone.csv"
    image_path = output_dir / "alignment_training_data_by_phone.png"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    names = [str(summary["phone_name"]) for summary in summaries]
    positions = np.arange(len(names))
    fig, axes = plt.subplots(2, 2, figsize=(14, 9))
    accuracy_axis, translation_axis, rotation_axis, scale_axis = axes.flat

    accuracies = [float(summary["alignment_accuracy_percent"]) for summary in summaries]
    accuracy_axis.bar(positions, accuracies, color="#4472C4")
    accuracy_axis.set_ylim(0, 105)
    accuracy_axis.set_ylabel("Mẫu đạt đủ ngưỡng 9-DoF (%)")
    accuracy_axis.set_title("Tỷ lệ căn chỉnh đạt")
    accuracy_axis.set_xticks(positions, names, rotation=20, ha="right")
    for index, summary in enumerate(summaries):
        accuracy_axis.text(
            index,
            2,
            f"{float(summary['alignment_accuracy_percent']):.0f}%\n"
            f"({sum(bool(row['passed_9dof_thresholds']) for row in rows if row['phone_slug'] == summary['phone_slug'])}/"
            f"{summary['samples']})",
            ha="center",
            va="bottom",
            fontsize=9,
        )

    error_plots = (
        (
            translation_axis,
            "mean_translation_error_mm",
            "Sai số tịnh tiến trung bình (mm)",
            "#ED7D31",
            "Tịnh tiến",
        ),
        (
            rotation_axis,
            "mean_rotation_error_deg",
            "Sai số góc xoay trung bình (°)",
            "#70AD47",
            "Góc xoay",
        ),
        (
            scale_axis,
            "mean_scale_relative_error_percent",
            "Sai số scale tương đối trung bình (%)",
            "#A5A5A5",
            "Scale",
        ),
    )
    for axis, key, ylabel, color, title in error_plots:
        values = [
            float(summary[key]) if summary[key] is not None else 0.0
            for summary in summaries
        ]
        bars = axis.bar(positions, values, color=color)
        axis.set_ylabel(ylabel)
        axis.set_title(title)
        axis.set_xticks(positions, names, rotation=20, ha="right")
        axis.bar_label(bars, fmt="%.1f", padding=3, fontsize=8)

    for axis in axes.flat:
        axis.grid(axis="y", linestyle="--", alpha=0.35)
        axis.set_axisbelow(True)
    fig.suptitle("So sánh độ chính xác căn chỉnh 9-DoF theo dòng iPhone", fontsize=15)
    fig.text(
        0.5,
        0.015,
        (
            f"{len(rows)} mẫu giữ riêng theo template CAD; "
            f"đạt khi t ≤ {MAX_TRANSLATION_ERROR_MM:g} mm, "
            f"góc xoay ≤ {MAX_ROTATION_ERROR_DEG:g}°, "
            f"sai số scale tối đa ≤ {MAX_SCALE_RELATIVE_ERROR_PERCENT:g}%. "
            "Tập synthetic held-out; chưa đo ảnh thật hoặc AI_Service nhận diện."
        ),
        ha="center",
        fontsize=8,
    )
    fig.tight_layout(rect=(0, 0.06, 1, 0.96))
    fig.savefig(image_path, dpi=180)
    plt.close(fig)
    return image_path, csv_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "roca_training_data",
        help="Directory containing the persisted test.npz split.",
    )
    parser.add_argument(
        "--weights-dir",
        type=Path,
        default=ROOT_DIR / "backend" / "models" / "roca_weights_candidate",
        help="Directory containing candidate alignment checkpoints.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "alignment_test_data_results",
        help="Directory for the held-out PNG chart and per-sample CSV.",
    )
    args = parser.parse_args()

    image_path, csv_path = run_benchmark(
        args.output_dir,
        args.dataset_dir,
        args.weights_dir,
    )
    print(f"Chart: {image_path}")
    print(f"Results: {csv_path}")
    print("Scope: trained backend ROCA alignment stages on held-out CAD-template samples.")
    print("This is synthetic test-set accuracy, not real-image accuracy.")


if __name__ == "__main__":
    main()
