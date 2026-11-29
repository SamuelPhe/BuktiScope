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
