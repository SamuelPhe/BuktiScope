from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_upload_input_remains_keyboard_accessible():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")

    assert '<label class="dropzone" id="dropzone" for="receipt-file">' in html
    assert '<input id="receipt-file"' in html
    assert ".dropzone input{display:none}" not in css.replace(" ", "")
    assert ".dropzone:focus-within" in css
