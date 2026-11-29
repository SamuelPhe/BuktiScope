from __future__ import annotations

from app.analyzer import _assess_transaction_amount_consistency


def _region(role: str, amount: int, label: str) -> dict:
    return {
        "amount_idr": amount,
        "amount_role": role,
        "context_label": label,
        "context_position": "same_line",
    }


def _complete_regions(total_debit: int = 252_500) -> list[dict]:
    return [
        _region("transfer_labeled", 250_000, "NOMINAL TRANSFER"),
        _region("fee_labeled", 2_500, "BIAYA ADMIN"),
        _region("debit_total_labeled", total_debit, "TOTAL DEBIT"),
    ]


def test_amount_consistency_accepts_exact_transfer_fee_and_debit_sum():
    result = _assess_transaction_amount_consistency(_complete_regions(), confidence=92)

    assert result["status"] == "consistent"
    assert result["checked"] is True
    assert result["transfer_amount_idr"] == 250_000
    assert result["fee_amount_idr"] == 2_500
    assert result["calculated_debit_total_idr"] == 252_500
    assert result["detected_debit_total_idr"] == 252_500
    assert result["difference_idr"] == 0


def test_amount_consistency_reports_mismatch_without_assuming_fraud():
    result = _assess_transaction_amount_consistency(
        _complete_regions(total_debit=253_000), confidence=92
    )

    assert result["status"] == "mismatch"
    assert result["checked"] is True
    assert result["difference_idr"] == 500


def test_amount_consistency_requires_all_three_explicit_labels():
    regions = _complete_regions()[:2]
    result = _assess_transaction_amount_consistency(regions, confidence=92)

    assert result["status"] == "insufficient_data"
    assert result["checked"] is False
    assert result["missing_roles"] == ["debit_total_labeled"]


def test_amount_consistency_rejects_ambiguous_duplicate_roles():
    regions = _complete_regions() + [
        _region("fee_labeled", 3_000, "BIAYA TRANSFER")
    ]
    result = _assess_transaction_amount_consistency(regions, confidence=92)

    assert result["status"] == "ambiguous"
    assert result["checked"] is False
    assert result["ambiguous_roles"] == ["fee_labeled"]


def test_amount_consistency_reports_when_ocr_is_unavailable():
    result = _assess_transaction_amount_consistency(
        _complete_regions(), confidence=None, ocr_available=False
    )

    assert result["status"] == "ocr_unavailable"
    assert result["checked"] is False


def test_amount_consistency_requires_sufficient_ocr_confidence():
    result = _assess_transaction_amount_consistency(
        _complete_regions(), confidence=39.9
    )

    assert result["status"] == "insufficient_confidence"
    assert result["checked"] is False


def test_amount_consistency_ignores_unlabelled_candidates():
    regions = _complete_regions() + [
        {
            "amount_idr": 10_000_000,
            "amount_role": "transfer_labeled",
            "context_label": None,
            "context_position": None,
        }
    ]
    result = _assess_transaction_amount_consistency(regions, confidence=92)

    assert result["status"] == "consistent"
    assert result["transfer_amount_idr"] == 250_000
    assert result["role_counts"]["transfer_labeled"] == 1
