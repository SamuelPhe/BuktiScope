from __future__ import annotations

from contextlib import asynccontextmanager
from functools import partial
from urllib.parse import unquote

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .analyzer import MAX_UPLOAD_BYTES, AnalysisError, Analyzer

analyzer = Analyzer.create()
MAX_CONCURRENT_ANALYSES = 2


@asynccontextmanager
async def lifespan(application: FastAPI):
    # Batasi seluruh alur upload dan analisis agar buffer gambar tidak menumpuk
    # tanpa batas ketika beberapa pengguna mengirim bukti secara bersamaan.
    application.state.analysis_limiter = anyio.CapacityLimiter(MAX_CONCURRENT_ANALYSES)
    try:
        yield
    finally:
        # Shutdown cleanup uses the same lock as active analysis workers.
        with analyzer.state_lock:
            analyzer.seen_hashes.clear()
            analyzer.seen_phashes.clear()


app = FastAPI(
    title="BuktiScope API",
    description="Local-first image screening for Indonesian transfer evidence. Not bank verification.",
    version="0.1.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)

    # Protect browser handling of responses without changing the interactive API docs.
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"

    # The application page uses same-origin assets and data URLs for generated previews.
    # Inline styles remain allowed for the small dynamic score-ring CSS variable;
    # inline scripts are not allowed.
    if request.url.path in {"/", "/static/index.html"}:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; connect-src 'self'; "
            "img-src 'self' data:; object-src 'none'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
        )

    # OCR text, hashes, and image metadata should not be stored by browser/proxy caches.
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"

    return response


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse("static/index.html")


@app.get("/api/health")
async def health():
    return {"status": "ok", "name": "BuktiScope", "version": "0.1.0"}


@app.post(
    "/api/analyze",
    summary="Analyze a transfer-evidence image",
    description=(
        "Send raw JPG, PNG, or WEBP bytes as the request body. Optional headers: "
        "X-File-Name, X-Expected-Amount, and URL-encoded X-Expected-Recipient. "
        "The image body is streamed with a 10 MB limit and is not written to an upload file. "
        "At most two analysis requests are processed concurrently per application process."
    ),
    openapi_extra={
        "parameters": [
            {"name": "X-File-Name", "in": "header", "required": False, "schema": {"type": "string"}},
            {"name": "X-Expected-Amount", "in": "header", "required": False, "schema": {"type": "integer", "minimum": 1, "maximum": 10000000000}},
            {"name": "X-Expected-Recipient", "in": "header", "required": False, "schema": {"type": "string", "maxLength": 300}, "description": "URL-encoded recipient text"},
        ],
        "requestBody": {
            "required": True,
            "content": {
                media_type: {"schema": {"type": "string", "format": "binary"}}
                for media_type in ("image/jpeg", "image/png", "image/webp")
            },
        },
    },
)
async def analyze_receipt(request: Request):
    # Validasi dan pembacaan body berada di bawah limiter yang sama. Dengan
    # begitu, paling banyak dua upload besar/analisis berjalan bersamaan.
    async with request.app.state.analysis_limiter:
        return await _analyze_receipt_request(request)


async def _analyze_receipt_request(request: Request):
    # Periksa Content-Length tanpa int() pada string tak tepercaya yang sangat panjang.
    content_length = request.headers.get("content-length")
    if content_length:
        if not content_length.isascii() or not content_length.isdecimal():
            raise HTTPException(status_code=400, detail="Content-Length tidak valid.")
        normalized_length = content_length.lstrip("0") or "0"
        maximum_length = str(MAX_UPLOAD_BYTES)
        if (
            len(normalized_length) > len(maximum_length)
            or (
                len(normalized_length) == len(maximum_length)
                and normalized_length > maximum_length
            )
        ):
            raise HTTPException(status_code=413, detail="Ukuran file melewati batas 10 MB.")

    # Validasi header sebelum membaca body agar input yang salah tidak membuang
    # bandwidth, memori, atau waktu untuk mengunggah gambar.
    expected_amount = None
    amount_header = request.headers.get("x-expected-amount")
    if amount_header:
        if (
            not amount_header.isascii()
            or not amount_header.isdecimal()
            or len(amount_header) > 11
        ):
            raise HTTPException(status_code=400, detail="X-Expected-Amount harus berupa nominal Rupiah yang valid.")

        expected_amount = int(amount_header)
        if not 1 <= expected_amount <= 10_000_000_000:
            raise HTTPException(status_code=400, detail="X-Expected-Amount harus berupa nominal Rupiah yang valid.")

    expected_recipient = unquote(request.headers.get("x-expected-recipient", "")).strip() or None
    if expected_recipient and len(expected_recipient) > 100:
        raise HTTPException(status_code=400, detail="Nama penerima maksimal 100 karakter.")

    filename = unquote(request.headers.get("x-file-name", "upload"))
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Ukuran file melewati batas 10 MB.")
        raw.extend(chunk)

    try:
        # Pillow, NumPy, dan OCR adalah pekerjaan sinkron yang cukup berat.
        # Pindahkan ke thread agar event loop tetap bisa melayani request lain.
        analysis = partial(
            analyzer.analyze,
            raw=bytes(raw),
            filename=filename,
            expected_amount=expected_amount,
            expected_recipient=expected_recipient,
        )
        return await anyio.to_thread.run_sync(analysis)
    except AnalysisError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
