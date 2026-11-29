import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_dynamic_result_values_are_escaped_before_markup_insertion():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    for expression in (
        "escapeHtml(riskScore)",
        "escapeHtml(item.points)",
        "escapeHtml(region.x)",
        "escapeHtml(region.y)",
        "escapeHtml(region.width)",
        "escapeHtml(region.height)",
        "escapeHtml(region.mean_difference)",
    ):
        assert expression in source


def test_ela_preview_url_is_validated_before_use_as_an_image_source():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    assert "safePreviewDataUrl" in source
    assert re.search(r"data:image\\?/png;base64", source)


def test_ocr_region_coordinates_are_escaped_before_markup_insertion():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    region_block = source.split("data.ocr.amount_regions || []", 1)[1].split(").join('');", 1)[0]

    for expression in (
        "escapeHtml(region.x)",
        "escapeHtml(region.y)",
        "escapeHtml(region.width)",
        "escapeHtml(region.height)",
    ):
        assert expression in region_block


def test_ocr_overlay_url_is_validated_before_use_as_an_image_source():
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    assert "safeOcrOverlay" in source
    assert "if (safeOcrOverlay)" in source
    assert re.search(r"data:image\\?/jpeg;base64", source)
