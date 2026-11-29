from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts import evaluate_ela


FIELDS = (
    "sample_id", "split", "path", "variant", "class_label",
    "manipulation_bbox_xyxy", "synthetic_only", "layout_id",
    "quality_transform", "manipulation",
)


def _write_dataset(tmp_path: Path, rows: list[dict[str, str]]) -> Path:
    image_dir = tmp_path / "images" / "test"
    image_dir.mkdir(parents=True)
    for row in rows:
        Image.new("RGB", (64, 64), "white").save(
            tmp_path / row["path"], format="JPEG", quality=94
        )

    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return manifest


def _row(
    sample_id: str,
    class_label: str,
    bbox: str = "",
    path: str | None = None,
) -> dict[str, str]:
    variant = "edited_amount" if class_label == "synthetic_edited" else "clean"
    return {
        "sample_id": sample_id,
        "split": "test",
        "path": path or f"images/test/{sample_id}.jpg",
        "variant": variant,
        "class_label": class_label,
        "manipulation_bbox_xyxy": bbox,
        "synthetic_only": "true",
        "layout_id": "classic_card",
        "quality_transform": "none",
        "manipulation": "amount_replacement" if bbox else "none",
    }


def test_field_coverage_measures_overlap_with_edited_field():
    coverage = evaluate_ela._field_coverage(
        (10, 10, 30, 30),
        [{"x": 10, "y": 10, "width": 10, "height": 20}],
    )
    assert coverage == 0.5


def test_load_manifest_rejects_real_or_unmarked_evidence(tmp_path):
    manifest = _write_dataset(
        tmp_path,
        [{**_row("sample-1", "synthetic_unmodified"), "synthetic_only": "false"}],
    )

    with pytest.raises(ValueError, match="synthetic_only=true"):
        evaluate_ela.load_manifest(manifest)


def test_load_manifest_rejects_paths_outside_dataset(tmp_path):
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow(_row("sample-1", "synthetic_unmodified", path="../../outside.jpg"))

    with pytest.raises(ValueError, match="escapes the dataset directory"):
        evaluate_ela.load_manifest(manifest)


def test_load_manifest_requires_a_box_for_edited_samples(tmp_path):
    manifest = _write_dataset(
        tmp_path,
        [_row("sample-1", "synthetic_edited")],
    )

    with pytest.raises(ValueError, match="missing its manipulation box"):
        evaluate_ela.load_manifest(manifest)


def test_summarize_keeps_edited_overlap_separate_from_control_hotspots():
    summary = evaluate_ela.summarize([
        {
            "class_label": "synthetic_edited",
            "field_coverage": 0.5,
            "hotspot_count": 2,
        },
        {
            "class_label": "synthetic_unmodified",
            "field_coverage": None,
            "hotspot_count": 1,
        },
        {
            "class_label": "synthetic_unmodified",
            "field_coverage": None,
            "hotspot_count": 0,
        },
    ])

    assert summary["sample_count"] == 3
    assert summary["edited"]["field_overlap_rate"] == 1.0
    assert summary["edited"]["mean_field_coverage"] == 0.5
    assert summary["unmodified"]["hotspot_presence_rate"] == 0.5
    assert summary["unmodified"]["mean_hotspot_count"] == 0.5


def test_evaluate_manifest_writes_aggregate_and_sample_reports(tmp_path, monkeypatch):
    manifest = _write_dataset(
        tmp_path,
        [
            _row("a-edited", "synthetic_edited", "[10, 10, 30, 30]"),
            _row("b-control", "synthetic_unmodified"),
        ],
    )
    calls = 0

    def fake_ela(image, image_format):
        nonlocal calls
        calls += 1
        hotspot = (
            {"x": 10, "y": 10, "width": 10, "height": 20}
            if calls == 1
            else {"x": 0, "y": 0, "width": 10, "height": 10}
        )
        return {"available": True, "hotspots": [hotspot]}

    monkeypatch.setattr(evaluate_ela, "_ela_analysis", fake_ela)
    output_dir = tmp_path / "report"

    summary = evaluate_ela.evaluate_manifest(manifest, "test", output_dir)

    assert summary["metrics"]["edited"]["field_overlap_rate"] == 1.0
    assert summary["metrics"]["edited"]["mean_field_coverage"] == 0.5
    assert summary["metrics"]["unmodified"]["hotspot_presence_rate"] == 1.0
    assert json.loads((output_dir / "summary.json").read_text(encoding="utf-8")) == summary
    with (output_dir / "samples.csv").open("r", newline="", encoding="utf-8") as handle:
        sample_rows = list(csv.DictReader(handle))
    assert len(sample_rows) == 2
    assert sample_rows[0]["field_coverage"] == "0.5000"
    assert json.loads(sample_rows[0]["hotspots_json"])[0]["x"] == 10
