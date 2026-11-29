# Architecture notes

## Request flow

1. FastAPI validates content-length, expected amount, and expected recipient headers before consuming the upload. It streams raw image bytes into memory with a 10 MB cap, avoiding multipart temporary-file spooling. A per-process limiter allows at most two active upload/analysis requests.
2. Pillow verifies and decodes the image. The decoded format must be JPG, PNG, or WEBP and the image must not exceed 20 megapixels.
3. The analyzer computes SHA-256 and a 64-bit perceptual hash, inspects basic metadata, and checks exact and visually similar images seen during this process session. Perceptual matches use Hamming distance <= 6 and are informational only; they do not increase risk score.
4. Tesseract OCR (optional) receives a prepared in-memory PNG through stdin and returns TSV through stdout; word coordinates are scaled back to original-image pixels, then words overlapping detected IDR amount expressions are combined into amount-region boxes. The app does not create OCR image temp files.
5. Parsed IDR amounts and optional recipient text are compared with user-supplied order values.
6. JPEG images receive an ELA visualization. The image is divided into a 4x4 grid; up to three tiles with relative difference above median + 2.5 MAD (and a 0.5 intensity floor) are highlighted. Coordinates are reported in original-image pixels. This only guides visual review; normal text, edges, gradients, resizing, and compression can create hotspots. ELA metrics are informational and do not affect the risk score.
7. Synchronous image/OCR work runs in an AnyIO worker thread so the async event loop remains responsive. A per-process limiter bounds concurrent request buffers and analyses to two. Duplicate SHA-256/pHash history reads and writes use a lock because worker threads can run in parallel.
8. A transparent heuristic score and a list of findings are returned as JSON. The browser renders the report.

## Data retention

The uploaded image is streamed into request memory only and is not written to an upload file or database by the application. The OCR subprocess receives image bytes over stdin; it does not receive a temp-file path. The SHA-256 digest and perceptual hash are retained in bounded in-memory collections for exact/near-duplicate checking. They are cleared on process shutdown. Reverse proxies, hosting platforms, or process managers may have their own logging or request-retention behavior and must be configured separately.

## Why no ML classifier in v0.1

A classifier trained on a small or poorly sourced dataset could produce confident-looking but misleading results. The MVP therefore starts with deterministic, inspectable checks. A future model needs documented dataset consent/provenance, a held-out test set, bank/device/channel coverage, and published precision, recall, false-positive, and false-negative rates before it can influence decisions. The synthetic dataset builder keeps all variants from a source receipt in one split, but its simple field replacements are not a proxy for real-world forgeries.

## Risk model

Points are accumulated from file extension mismatch, editing-software metadata, exact duplicate uploads in the current session, expected-amount mismatch when OCR confidence is sufficient, and expected-recipient text not found in OCR. OCR/metadata absence is not scored as suspicious. ELA is displayed but has no points.
