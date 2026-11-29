from __future__ import annotations

import csv
import json

from PIL import Image

from scripts import evaluate_ocr as benchmark_module
from scripts.evaluate_ocr import evaluate_manifest, load_manifest, summarize


def test_summarize_reports_coverage_and_exact_amount_recognition():
    records = [
        {"amount_detected": True, "exact_amount_match": True, "unexpected_amount_count": 0, "amount_candidate_count": 1, "confidence": 90},
        {"amount_detected": True, "exact_amount_match": False, "unexpected_amount_count": 1, "amount_candidate_count": 1, "confidence": 80},
        {"amount_detected": False, "exact_amount_match": False, "unexpected_amount_count": 0, "amount_candidate_count": 0, "confidence": None},
    ]

    metrics = summarize(records)

    assert metrics["sample_count"] == 3
    assert metrics["samples_with_amount_detected"] == 2
    assert metrics["exact_visible_amount_matches"] == 1
    assert metrics["wrong_amount_only_samples"] == 1
    assert metrics["samples_with_no_amount_detected"] == 1
    assert metrics["unexpected_amount_candidates"] == 1
    assert metrics["samples_with_unexpected_amount_candidates"] == 1
    assert metrics["unexpected_candidate_sample_rate"] == 0.3333
    assert metrics["total_amount_candidates"] == 2
    assert metrics["expected_amount_candidate_precision"] == 0.5
    assert metrics["exact_amount_match_rate"] == 0.3333
    assert metrics["amount_read_coverage_rate"] == 0.6667
    assert metrics["exact_match_rate_when_amount_detected"] == 0.5
    assert metrics["mean_ocr_confidence"] == 85


def _make_manifest(
    tmp_path, *, image_relative_path="images/test/sample.jpg",
    synthetic_only="True", expected_amount_consistency_status="not_applicable",
):
    image_path = tmp_path / image_relative_path
    image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 160), "white").save(image_path, format="JPEG")

    manifest = tmp_path / "manifest.csv"
    fields = [
        "sample_id", "split", "path", "variant", "layout_id",
        "amount_format_id", "typography_profile_id", "visible_amount_idr",
        "expected_amount_consistency_status", "synthetic_only",
    ]
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerow({
            "sample_id": "sample_001_clean",
            "split": "test",
            "path": image_relative_path,
            "variant": "clean",
            "layout_id": "classic_card",
            "amount_format_id": "rp_dot_space",
            "typography_profile_id": "standard_bold",
            "visible_amount_idr": "250000",
            "expected_amount_consistency_status": expected_amount_consistency_status,
            "synthetic_only": synthetic_only,
        })
    return manifest


def test_evaluate_manifest_writes_minimized_reports(tmp_path):
    manifest = _make_manifest(tmp_path)
    output_dir = tmp_path / "reports"

    def fake_ocr(_image):
        return {"available": True, "text": "TRANSFER SIMULATION Rp 250.000", "confidence": 94.5}

    report = evaluate_manifest(
        manifest, split="test", output_dir=output_dir, ocr_runner=fake_ocr,
    )

    assert report["scope"] == "synthetic_only"
    assert report["metrics"]["sample_count"] == 1
    assert report["metrics"]["exact_visible_amount_matches"] == 1
    assert report["metrics"]["total_amount_candidates"] == 1
    assert report["metrics"]["expected_amount_candidate_precision"] == 1.0
    assert report["metrics"]["exact_amount_match_rate"] == 1.0
    assert report["by_variant"]["clean"]["amount_read_coverage_rate"] == 1.0
    assert report["by_layout"]["classic_card"]["sample_count"] == 1
    assert report["by_layout"]["classic_card"]["exact_visible_amount_matches"] == 1
    assert report["by_amount_format"]["rp_dot_space"]["sample_count"] == 1
    assert report["by_typography_profile"]["standard_bold"]["sample_count"] == 1
    assert report["by_layout_typography"]["classic_card|standard_bold"]["sample_count"] == 1
    assert report["by_layout"]["classic_card"]["ocr_strategy_counts"] == {"custom": 1}
    assert report["by_amount_format"]["rp_dot_space"]["ocr_strategy_counts"] == {"custom": 1}
    assert report["by_typography_profile"]["standard_bold"]["ocr_strategy_counts"] == {"custom": 1}
    assert report["by_layout_typography"]["classic_card|standard_bold"]["ocr_strategy_counts"] == {"custom": 1}
    assert report["ocr_strategy_counts"] == {"custom": 1}
    assert (output_dir / "summary.json").is_file()
    assert (output_dir / "samples.csv").is_file()

    saved = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert "raw_ocr_text" not in saved
    with (output_dir / "samples.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["extracted_amounts_idr"] == "[250000]"
    assert rows[0]["amount_candidate_count"] == "1"
    assert rows[0]["ocr_strategy"] == "custom"
    assert rows[0]["layout_id"] == "classic_card"
    assert rows[0]["amount_format_id"] == "rp_dot_space"
    assert rows[0]["typography_profile_id"] == "standard_bold"


def test_default_benchmark_fallback_receives_expected_amount(monkeypatch, tmp_path):
    manifest = _make_manifest(tmp_path)
    output_dir = tmp_path / "target-aware-reports"
    calls = []

    def fake_fallback(_image, expected_amount=None):
        calls.append(expected_amount)
        return {
            "available": True,
            "text": "TRANSFER AMOUNT Rp 250.000",
            "confidence": 95.0,
            "ocr_strategy": "grayscale_psm6",
        }

    monkeypatch.setattr(benchmark_module, "_run_ocr_with_fallback", fake_fallback)
    report = evaluate_manifest(manifest, split="test", output_dir=output_dir)

    assert calls == [250000]
    assert report["metrics"]["exact_visible_amount_matches"] == 1


def test_evaluate_manifest_reports_decoy_amount_candidates(tmp_path):
    manifest = _make_manifest(tmp_path)
    output_dir = tmp_path / "dense-reports"

    def fake_ocr(_image):
        return {
            "available": True,
            "text": (
                "NOMINAL TRANSFER Rp 250.000 "
                "BIAYA ADMIN Rp 2.500 "
                "TOTAL DEBIT Rp 252.500"
            ),
            "confidence": 92.0,
            "words": [
                {"text": "NOMINAL", "x": 10, "y": 10, "width": 55, "height": 16, "line_key": "1"},
                {"text": "TRANSFER", "x": 70, "y": 10, "width": 65, "height": 16, "line_key": "1"},
                {"text": "Rp", "x": 140, "y": 10, "width": 18, "height": 16, "line_key": "1"},
                {"text": "250.000", "x": 165, "y": 10, "width": 65, "height": 16, "line_key": "1"},
                {"text": "BIAYA", "x": 10, "y": 40, "width": 40, "height": 16, "line_key": "2"},
                {"text": "ADMIN", "x": 55, "y": 40, "width": 42, "height": 16, "line_key": "2"},
                {"text": "Rp", "x": 105, "y": 40, "width": 18, "height": 16, "line_key": "2"},
                {"text": "2.500", "x": 130, "y": 40, "width": 45, "height": 16, "line_key": "2"},
                {"text": "TOTAL", "x": 10, "y": 70, "width": 40, "height": 16, "line_key": "3"},
                {"text": "DEBIT", "x": 55, "y": 70, "width": 40, "height": 16, "line_key": "3"},
                {"text": "Rp", "x": 100, "y": 70, "width": 18, "height": 16, "line_key": "3"},
                {"text": "252.500", "x": 125, "y": 70, "width": 65, "height": 16, "line_key": "3"},
            ],
        }

    report = evaluate_manifest(
        manifest, split="test", output_dir=output_dir, ocr_runner=fake_ocr,
    )

    assert report["metrics"]["exact_visible_amount_matches"] == 1
    assert report["metrics"]["unexpected_amount_candidates"] == 2
    assert report["metrics"]["samples_with_unexpected_amount_candidates"] == 1
    assert report["metrics"]["total_amount_candidates"] == 3
    assert report["metrics"]["expected_amount_candidate_precision"] == 0.3333
    assert report["metrics"]["amount_role_counts"] == {
        "transfer_labeled": 1,
        "amount_labeled": 0,
        "fee_labeled": 1,
        "debit_total_labeled": 1,
        "balance_labeled": 0,
        "unclassified": 0,
    }
    assert report["metrics"]["samples_with_transfer_labeled_amount"] == 1
    assert report["metrics"]["expected_transfer_labeled_amount_matches"] == 1
    assert report["metrics"]["expected_transfer_labeled_candidate_count"] == 1
    assert report["metrics"]["expected_transfer_label_match_rate_when_labeled"] == 1.0
    assert report["metrics"]["transfer_labeled_candidate_precision"] == 1.0
    consistency = report["metrics"]["transaction_amount_consistency"]
    assert consistency["sample_count"] == 1
    assert consistency["samples_checked"] == 1
    assert consistency["consistent_samples"] == 1
    assert consistency["mismatched_samples"] == 0
    assert consistency["consistency_match_rate_when_checked"] == 1.0
    with (output_dir / "samples.csv").open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["amount_consistency_status"] == "consistent"
    assert row["amount_consistency_checked"] == "True"
    assert row["consistency_calculated_debit_total_idr"] == "252500"
    assert row["consistency_detected_debit_total_idr"] == "252500"
    assert row["consistency_difference_idr"] == "0"
    assert json.loads(row["consistency_missing_roles"]) == []
    assert row["amount_candidate_count"] == "3"
    assert row["extracted_amounts_idr"] == "[250000, 2500, 252500]"
    assert json.loads(row["amount_role_counts"]) == {
        "transfer_labeled": 1,
        "amount_labeled": 0,
        "fee_labeled": 1,
        "debit_total_labeled": 1,
        "balance_labeled": 0,
        "unclassified": 0,
    }
    assert json.loads(row["transfer_labeled_amounts_idr"]) == [250000]
    assert row["expected_in_transfer_label"] == "True"
    assert row["expected_transfer_labeled_candidate_count"] == "1"


def test_ocr_benchmark_summarizes_transaction_consistency_states():
    records = [
        {"amount_consistency_status": "consistent", "amount_consistency_checked": True},
        {"amount_consistency_status": "mismatch", "amount_consistency_checked": True},
        {"amount_consistency_status": "ambiguous", "amount_consistency_checked": False},
        {"amount_consistency_status": "insufficient_data", "amount_consistency_checked": False},
        {"amount_consistency_status": "insufficient_confidence", "amount_consistency_checked": False},
        {"amount_consistency_status": "ocr_unavailable", "amount_consistency_checked": False},
    ]

    metrics = benchmark_module.summarize_transaction_amount_consistency(records)

    assert metrics["sample_count"] == 6
    assert metrics["samples_checked"] == 2
    assert metrics["consistent_samples"] == 1
    assert metrics["mismatched_samples"] == 1
    assert metrics["consistency_match_rate_when_checked"] == 0.5
    assert metrics["status_counts"]["ambiguous"] == 1
    assert metrics["status_counts"]["insufficient_data"] == 1
    assert metrics["status_counts"]["insufficient_confidence"] == 1
    assert metrics["status_counts"]["ocr_unavailable"] == 1



def test_evaluate_manifest_detects_a_ground_truth_mismatch(tmp_path):
    manifest = _make_manifest(
        tmp_path, expected_amount_consistency_status="mismatch",
    )
    output_dir = tmp_path / "mismatch-reports"

    def fake_ocr(_image):
        return {
            "available": True,
            "text": (
                "NOMINAL TRANSFER Rp 250.000 "
                "BIAYA ADMIN Rp 2.500 "
                "TOTAL DEBIT Rp 253.000"
            ),
            "confidence": 92.0,
            "words": [
                {"text": "NOMINAL", "x": 10, "y": 10, "width": 55, "height": 16, "line_key": "1"},
                {"text": "TRANSFER", "x": 70, "y": 10, "width": 65, "height": 16, "line_key": "1"},
                {"text": "Rp", "x": 140, "y": 10, "width": 18, "height": 16, "line_key": "1"},
                {"text": "250.000", "x": 165, "y": 10, "width": 65, "height": 16, "line_key": "1"},
                {"text": "BIAYA", "x": 10, "y": 40, "width": 40, "height": 16, "line_key": "2"},
                {"text": "ADMIN", "x": 55, "y": 40, "width": 42, "height": 16, "line_key": "2"},
                {"text": "Rp", "x": 105, "y": 40, "width": 18, "height": 16, "line_key": "2"},
                {"text": "2.500", "x": 130, "y": 40, "width": 45, "height": 16, "line_key": "2"},
                {"text": "TOTAL", "x": 10, "y": 70, "width": 40, "height": 16, "line_key": "3"},
                {"text": "DEBIT", "x": 55, "y": 70, "width": 40, "height": 16, "line_key": "3"},
                {"text": "Rp", "x": 100, "y": 70, "width": 18, "height": 16, "line_key": "3"},
                {"text": "253.000", "x": 125, "y": 70, "width": 65, "height": 16, "line_key": "3"},
            ],
        }

    report = evaluate_manifest(
        manifest, split="test", output_dir=output_dir, ocr_runner=fake_ocr,
    )

    consistency = report["metrics"]["transaction_amount_consistency"]
    detection = consistency["synthetic_mismatch_detection"]
    assert consistency["mismatched_samples"] == 1
    assert detection["true_positives"] == 1
    assert detection["false_negatives"] == 0
    assert detection["mismatch_recall"] == 1.0
    with (output_dir / "samples.csv").open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["expected_amount_consistency_status"] == "mismatch"
    assert row["amount_consistency_status"] == "mismatch"
    assert row["consistency_difference_idr"] == "500"


def test_ocr_benchmark_scores_mismatch_detection_and_false_positives():
    records = [
        {"expected_amount_consistency_status": "consistent", "amount_consistency_status": "consistent"},
        {"expected_amount_consistency_status": "mismatch", "amount_consistency_status": "mismatch"},
        {"expected_amount_consistency_status": "mismatch", "amount_consistency_status": "consistent"},
        {"expected_amount_consistency_status": "consistent", "amount_consistency_status": "mismatch"},
        {"expected_amount_consistency_status": "mismatch", "amount_consistency_status": "insufficient_data"},
    ]

    metrics = benchmark_module.summarize_transaction_amount_consistency(records)
    detection = metrics["synthetic_mismatch_detection"]

    assert detection["labelled_samples"] == 5
    assert detection["classified_samples"] == 4
    assert detection["unassessed_samples"] == 1
    assert detection["true_positives"] == 1
    assert detection["false_positives"] == 1
    assert detection["false_negatives"] == 1
    assert detection["true_negatives"] == 1
    assert detection["mismatch_precision"] == 0.5
    assert detection["mismatch_recall"] == 0.5
    assert detection["false_positive_rate"] == 0.5


def test_manifest_rejects_non_synthetic_rows(tmp_path):
    manifest = _make_manifest(tmp_path, synthetic_only="False")
    try:
        load_manifest(manifest, split="test")
    except ValueError as error:
        assert "synthetic_only=true" in str(error)
    else:
        raise AssertionError("Expected non-synthetic rows to be rejected")


def test_manifest_rejects_paths_outside_dataset_root(tmp_path):
    manifest = _make_manifest(tmp_path, image_relative_path="../outside.jpg")
    try:
        load_manifest(manifest, split="test")
    except ValueError as error:
        assert "escapes the dataset directory" in str(error)
    else:
        raise AssertionError("Expected escaping paths to be rejected")


def test_manifest_rejects_missing_selected_split(tmp_path):
    manifest = _make_manifest(tmp_path)
    try:
        load_manifest(manifest, split="train")
    except ValueError as error:
        assert "No synthetic samples" in str(error)
    else:
        raise AssertionError("Expected an empty selected split to be rejected")
