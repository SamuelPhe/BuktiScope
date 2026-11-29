from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_main_content_has_a_keyboard_skip_link():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")

    assert '<a class="skip-link" href="#main-content">Lewati ke konten utama</a>' in html
    assert '<main class="shell" id="main-content" tabindex="-1">' in html
    assert ".skip-link:focus" in css


def test_upload_input_has_programmatic_help_text():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

    assert 'id="receipt-file"' in html
    assert 'aria-describedby="upload-help upload-error"' in html
    assert 'id="upload-help"' in html
