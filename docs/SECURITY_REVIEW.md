# BuktiScope Security & Privacy Review

**Review date:** 2026-11-29  
**Scope:** Static source-code review of the local MVP. This is not a penetration test, formal security assessment, or deployment approval.

## Reviewed areas

- `app/main.py` — request parsing, upload limits, API behavior, and analyzer lifecycle.
- `app/analyzer.py` — image decoding, metadata extraction, OCR subprocess, duplicate fingerprints, and generated previews.
- `static/index.html`, `static/app.js`, and `static/styles.css` — upload UX and rendering of untrusted OCR/metadata-derived values.
- `SECURITY.md` and `docs/ARCHITECTURE.md` — documented data handling and deployment boundaries.

## Controls observed in source

| Area | Observed control | Remaining limitation |
|---|---|---|
| Request body | Streamed in memory with a 10 MB cap | No request rate limit or per-client quota |
| Image decoding | Actual decoded format must be JPEG, PNG, or WEBP; decoded size is limited to 20 MP | Pillow/native image libraries still need routine updates |
| File name | Returned name is reduced to a 100-character safe character set | It is a display label, not a trusted identity |
| OCR process | Tesseract is invoked with an argument list, receives image data through stdin, and each subprocess has a timeout | Several OCR passes may occur; total request duration is not capped by one global deadline |
| Metadata | Only selected software and timestamp values are returned; full EXIF/GPS data is not copied into the response | Selected metadata can still reveal information about the image's origin |
| Image retention | The application does not write the original evidence image to an upload folder or database | OS, reverse proxy, host, or process-manager logging/retention is outside this application's control |
| Browser storage | No `localStorage`, `sessionStorage`, or IndexedDB use was found in the frontend | The current page holds the report in browser memory until it is closed or replaced |
| UI rendering | OCR text and most dynamic strings are rendered using `textContent` or HTML escaping | Continue treating every OCR/metadata-derived value as untrusted |
| Duplicate detection | SHA-256 and perceptual hashes are held in bounded in-memory collections and cleared at process shutdown | The analyzer is a module-level singleton, so requests handled by one process share duplicate history |

## Deployment blockers

The current application is intended for trusted local use. It must not be exposed directly as a public, multi-user service.

1. **No authentication or user isolation.** The API does not identify callers. The module-level analyzer shares duplicate history between requests in the same process. A caller could therefore observe a duplicate/near-duplicate signal caused by another caller's upload.
2. **No rate limiting or concurrency policy.** Repeated image submissions can consume CPU and memory. OCR and image analysis are synchronous work performed inside an async request handler, so a long analysis can block the event loop and delay other requests.
3. **No deployment privacy guarantee.** Reverse proxies, hosts, process managers, browser extensions, and operating systems may retain request metadata or other state independently of this code.
4. **No formal deployment security assessment.** This review did not run a penetration test, dynamic fuzzing campaign, dependency vulnerability audit, TLS/proxy review, or multi-user isolation test.

## Required before any public or multi-user deployment

- Add authentication and isolate analysis state by authenticated user or request/session; alternatively, disable cross-request duplicate tracking.
- Add request rate limits, body/header limits at the reverse proxy, and a bounded concurrency/worker strategy for image and OCR processing.
- Serve only over HTTPS behind a reviewed reverse proxy; define access-log, error-log, and retention rules that do not collect receipt contents or OCR text.
- Review security headers, CORS policy, secrets/configuration, dependency vulnerability reports, and host-level temporary storage.
- Perform abuse testing with malformed images, decompression-bomb cases, repeated large requests, long OCR workloads, and concurrent clients.
- Verify that privacy notices accurately describe all infrastructure outside the application.

## Safe current usage

For the current MVP, run the app on a trusted machine and keep it bound to loopback (127.0.0.1). Do not use it as the only basis for releasing goods, accusing a person of fraud, or deciding that funds have settled. Confirm every payment through the official account transaction history or an authorized payment provider.

## Review conclusion

The source has useful local-processing and input-validation controls, but **it is not production-ready for public or multi-tenant hosting**. The next security milestone is request isolation and bounded resource use, followed by deployment-specific testing. Passing the existing automated tests does not replace those checks.
