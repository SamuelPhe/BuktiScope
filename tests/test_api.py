from __future__ import annotations

import asyncio
import io

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from PIL import Image

from app.main import _analyze_receipt_request, app, analyzer


def make_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (120, 160), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["name"] == "BuktiScope"


def test_analyze_endpoint_returns_risk_report():
    analyzer.seen_hashes.clear()
    analyzer.seen_phashes.clear()
    with TestClient(app) as client:
        response = client.post(
            "/api/analyze",
            content=make_png(),
            headers={
                "Content-Type": "image/png",
                "X-File-Name": "receipt.png",
                "X-Expected-Amount": "250000",
                "X-Expected-Recipient": "SAMPLE%20MERCHANT",
            },
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"low_risk", "review", "high_risk"}
    assert "findings" in payload
    assert "sha256" in payload["image"]
    assert "bukan bukti" in payload["disclaimer"]


def test_analyze_rejects_non_image_upload():
    with TestClient(app) as client:
        response = client.post(
            "/api/analyze",
            content=b"hello",
            headers={"Content-Type": "text/plain", "X-File-Name": "not-image.txt"},
        )
    assert response.status_code == 400


def test_analyze_rejects_oversized_request_body():
    with TestClient(app) as client:
        response = client.post(
            "/api/analyze",
            content=b"x" * (10 * 1024 * 1024 + 1),
            headers={"Content-Type": "image/png"},
        )
    assert response.status_code == 413


def test_invalid_amount_header_is_rejected():
    with TestClient(app) as client:
        response = client.post(
            "/api/analyze",
            content=make_png(),
            headers={"Content-Type": "image/png", "X-Expected-Amount": "-1"},
        )
    assert response.status_code == 400



def test_oversized_amount_header_is_rejected_without_server_error():
    # Python limits very long decimal-to-integer conversions; reject the value
    # before calling int() so the API returns a client error instead of HTTP 500.
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/analyze",
            content=make_png(),
            headers={
                "Content-Type": "image/png",
                "X-Expected-Amount": "9" * 4301,
            },
        )
    assert response.status_code == 400


def test_analysis_runs_outside_the_event_loop(monkeypatch):
    # CPU-heavy OCR and image work must not block FastAPI's async event loop.
    execution_context = []

    def fake_analyze(**kwargs):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            execution_context.append("worker")
        else:
            execution_context.append("event_loop")
        return {"status": "low_risk"}

    monkeypatch.setattr(analyzer, "analyze", fake_analyze)
    with TestClient(app) as client:
        response = client.post(
            "/api/analyze",
            content=make_png(),
            headers={"Content-Type": "image/png"},
        )

    assert response.status_code == 200
    assert execution_context == ["worker"], "analyzer must run outside the async event loop"


def test_invalid_amount_header_is_rejected_before_reading_body():
    class TrackingRequest:
        headers = {"x-expected-amount": "-1"}
        consumed = False

        async def stream(self):
            self.consumed = True
            yield make_png()

    request = TrackingRequest()
    with pytest.raises(HTTPException) as error:
        asyncio.run(_analyze_receipt_request(request))

    assert error.value.status_code == 400
    assert request.consumed is False


def test_invalid_recipient_header_is_rejected_before_reading_body():
    class TrackingRequest:
        headers = {"x-expected-recipient": "A" * 101}
        consumed = False

        async def stream(self):
            self.consumed = True
            yield make_png()

    request = TrackingRequest()
    with pytest.raises(HTTPException) as error:
        asyncio.run(_analyze_receipt_request(request))

    assert error.value.status_code == 400
    assert request.consumed is False


def test_oversized_content_length_is_rejected_before_reading_body():
    class TrackingRequest:
        headers = {"content-length": "999999999999999999999999999999"}
        consumed = False

        async def stream(self):
            self.consumed = True
            yield make_png()

    request = TrackingRequest()
    with pytest.raises(HTTPException) as error:
        asyncio.run(_analyze_receipt_request(request))

    assert error.value.status_code == 413
    assert request.consumed is False



def test_security_headers_and_api_no_store_policy():
    with TestClient(app) as client:
        home = client.get("/")
        static_home = client.get("/static/index.html")
        health = client.get("/api/health")

    assert home.headers["x-content-type-options"] == "nosniff"
    assert home.headers["x-frame-options"] == "DENY"
    assert home.headers["referrer-policy"] == "no-referrer"
    assert home.headers["cross-origin-resource-policy"] == "same-origin"
    policy = home.headers["content-security-policy"]
    assert static_home.headers["content-security-policy"] == policy
    assert "default-src 'self'" in policy
    assert "script-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert health.headers["cache-control"] == "no-store"
