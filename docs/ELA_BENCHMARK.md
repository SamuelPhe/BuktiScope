# Synthetic ELA localization benchmark

## Purpose

This benchmark evaluates whether BuktiScope's existing JPEG Error Level Analysis (ELA) hotspots overlap the coarse field box changed in a controlled synthetic receipt. It also measures how often ELA displays hotspots on synthetic images that were not edited.

It is an engineering diagnostic for the current visualization only. A hotspot is not proof of editing, and no hotspot is not proof that an image is genuine.

## Run locally

Generate the synthetic dataset and evaluate its held-out test split:

```bash
python scripts/build_synthetic_dataset.py --output data/synthetic --per-split 10 --seed 20261127
python -m scripts.evaluate_ela --manifest data/synthetic/manifest.csv --split test --output-dir data/ela-benchmark
```

The default test split contains 180 images from ten source receipts. All variants of a source receipt remain in the same split.

## Evaluation method

The benchmark calls the same `_ela_analysis` function used by the application. It does not introduce a second ELA algorithm or change the runtime analyzer. An opt-in diagnostic argument includes the 16 raw tile scores for the benchmark only; ordinary application calls keep the existing compact response.

For the original dataset scenario, edited samples use the manifest's `manipulation_bbox_xyxy`, a coarse rectangle around the changed field. The evaluator measures how much of that rectangle is overlapped by the up-to-three ELA hotspot tiles. The tiles are cells from the application's existing 4×4 grid; their intersections do not overlap.

A second, paired scenario constructs two controlled **post-compression local patches** for every edited sample. It takes the matching clean JPEG from the same source receipt, compresses the edited field crop separately at JPEG quality 72 (moderate) and 35 (severe), pastes each crop onto the clean image, then exports the composite at quality 94. The resulting hotspot coverage is compared with the same field area on the matching untouched clean JPEG. These intentionally create local compression-history differences; they are stress fixtures, not full simulations of real editing software.

For unmodified samples, the evaluator reports the share that has one or more ELA hotspots. This is deliberately called a **hotspot presence rate**, not a false-positive rate: the application does not use ELA as a binary manipulation classifier, and the benchmark has no validated anomaly threshold.

## Metrics

- **Original-pipeline field overlap/coverage:** overlap and mean coverage for the existing pre-encoding edit fixtures.
- **Post-compression patch overlap/coverage:** overlap and mean coverage after adding a separately compressed field patch to a clean JPEG, reported separately for patch qualities 72 and 35.
- **Unthresholded top-three overlap:** coverage by the three highest-scoring tiles before the app's threshold removes low-scoring tiles; this diagnoses whether the threshold or the underlying ranking is the limiting factor.
- **Paired clean coverage and coverage gain:** the same field's hotspot and unthresholded top-three coverage on the untouched clean JPEG, plus the difference after patching at each quality.
- **Hotspot presence rate:** share of unmodified control images that contain at least one hotspot.
- **Mean hotspot count:** average number of hotspots per image, separately for edited and unmodified samples.
- **Per-variant and per-layout summaries:** diagnostic breakdowns that show where the current visualization behaves differently.

These metrics describe coarse spatial overlap. They do not measure pixel-level segmentation, semantic understanding, precision/recall for fraud, or real-world detection performance.

## First baseline result (29 November 2026)

The default held-out test run (seed `20261127`, ten source receipts per split) evaluated 180 images:

| Metric | Result |
|---|---:|
| Edited samples with any hotspot overlap | 0 / 30 (0%) |
| Edited-field mean coverage | 0% |
| Unmodified controls with at least one hotspot | 50 / 150 (33.33%) |
| Mean hotspot count, edited samples | 0.53 |
| Mean hotspot count, unmodified controls | 0.34 |

This is a baseline for the dataset's current edit-generation pipeline, not a general conclusion about ELA. The current generator applies the field replacement to the in-memory receipt image, then saves the complete edited image as JPEG at quality 94. The changed field and the surrounding image therefore receive the same final JPEG encoding pass. This does not model a local patch inserted into an already-compressed JPEG, where the edited region can carry a different compression history.

The result shows that the thresholded hotspot overlay does not localize these pre-encoding field replacements. The benchmark therefore also compares the three highest-scoring tiles **before threshold filtering**:

| Scenario | Top-three tiles overlap the edited field | Mean field coverage |
|---|---:|---:|
| Original pre-encoding edit | 20 / 30 (66.67%) | 15.76% |
| Post-compression patch, quality 72 | 22 / 30 (73.33%) | 17.59% |
| Post-compression patch, quality 35 | 22 / 30 (73.33%) | 17.59% |

The paired clean controls are important: for both patch qualities, the same target field overlaps the top-three tiles on 19 / 30 untouched clean images (63.33%), with mean coverage 15.56%. Patching increases mean coverage by only 2.03 percentage points, and just 3 / 30 samples show any positive coverage gain. The quality-72 and quality-35 stress variants produce the same aggregate results at this 4×4 tile scale.

This suggests the unthresholded ranking often highlights the receipt's normal field/layout structure rather than isolating the local edit. The production threshold then suppresses all edited-field hotspot overlaps in these samples. Neither the raw top-three ranking nor the thresholded overlay currently demonstrates useful discrimination between edited and clean receipts in this controlled test. These are limited synthetic findings, not a universal verdict on ELA. Do not change the risk score based on this benchmark.

## Output and privacy

The script writes:

- `summary.json`: aggregate metrics for the original pipeline and paired post-compression patch, plus breakdowns by variant and fictional layout.
- `samples.csv`: synthetic sample IDs, scenarios, patch quality, class labels, field boxes, thresholded hotspot coverage, unthresholded top-three coverage, paired clean coverage, and hotspot coordinates.

The benchmark does not write image bytes, OCR text, recipient names, or customer evidence to the report. It accepts only manifest rows marked `synthetic_only=true`, validates class labels and edited-field boxes, and rejects image paths that escape the dataset directory.

## GitHub Actions

The **Benchmark synthetic ELA** workflow runs when the ELA implementation, dataset generator, evaluator, or workflow changes on `main`. It can also be run manually with a selected dataset split, source count, and deterministic seed. The report artifact is retained for 14 days.

## Interpretation limits

The dataset contains three fictional, bank-neutral layout families and simple programmatic field replacements for amount, recipient, and date. Its unmodified variants include controlled resizing, recompression, blur, crop/resize, rotation, perspective warp, glare, moiré, noise, and shadow effects. These transformations are not complete simulations of physical screens, cameras, reflections, sensor pipelines, real messaging apps, unknown bank layouts, or sophisticated editing.

A coarse field box may overlap a hotspot even when the exact modified glyph pixels are not localized. Conversely, ordinary edges, text, gradients, and JPEG compression can create hotspots on unmodified images. Treat the report as a way to decide whether the current ELA visualization deserves further research, not as a reason to increase the risk score or label a receipt genuine/fraudulent.

External evaluation would require explicitly consented, de-identified examples with documented provenance and a privacy/security review. Payment must still be confirmed through an official account transaction history or authorized payment provider.
