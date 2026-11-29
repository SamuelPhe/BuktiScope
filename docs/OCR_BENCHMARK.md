# Synthetic OCR benchmark

## Purpose

This benchmark measures one narrow capability: whether the current Tesseract OCR pipeline can read the **visible Rupiah amount** in BuktiScope's controlled synthetic receipt images.

It is a reproducible engineering diagnostic, not a fraud classifier and not a test of whether money was received. A high OCR score does not prove that an image is genuine; a low OCR score does not imply fraud.

## Run locally

Install Tesseract with Indonesian and English language data, then generate the synthetic dataset and run:

```bash
python scripts/build_synthetic_dataset.py --output data/synthetic --per-split 10 --seed 20261127
python -m scripts.evaluate_ocr --manifest data/synthetic/manifest.csv --split test --output-dir data/ocr-benchmark
```

The default evaluates the held-out `test` split. Use `--split all` only for exploratory checks; do not tune an OCR pipeline against the test split and then present the same result as an independent test.

## Expected amount comparison

When the analyzer receives an expected order amount and OCR recognizes explicit transfer-labeled candidates, only those candidates are used for the amount comparison. A matching value found only beside a fee, debit-total, or balance label is not treated as an order match. If no transfer-labeled candidate is available, the analyzer retains the generic OCR-candidate fallback; the response includes `amount_match_basis` so the caller can distinguish the evidence used.

This remains a text-and-layout heuristic. It does not verify account ownership, settlement, or funds received.

## OCR fallback strategy

The application first runs the grayscale Tesseract pass with page segmentation mode (PSM) 6. When the expected amount is missing but an explicit transfer label was read, it first OCRs a bounded crop just below that label at 2× size; the crop result is mapped back to original-image coordinates. If the target is still missing, it tries unsharp-mask PSM 6 and then grayscale PSM 11 sparse-text mode. The first result that contains the expected amount with Tesseract confidence of at least 40 is retained. Finding an unrelated fee or debit total does not stop fallback. If no target amount is supplied, fallback runs only when the primary pass finds no Rupiah amount. If no pass finds the target, the primary result is retained for review.

The API reports the selected method as `ocr_strategy` (`transfer_label_roi_psm6` identifies the targeted crop pass). Benchmark output includes strategy counts in `summary.json` and a strategy value for each sample in `samples.csv`.

## Metrics

- **Exact amount match rate:** samples where the expected visible amount appears among OCR-extracted `Rp`/`IDR` amounts, divided by all evaluated samples.
- **Amount-read coverage rate:** samples where OCR extracts at least one `Rp`/`IDR` amount, divided by all evaluated samples.
- **Exact match rate when amount detected:** exact matches divided by samples where any amount was detected.
- **Wrong-amount-only samples:** samples where OCR found one or more amounts but did not find the expected visible amount.
- **Unexpected amount candidates:** extracted amount values that differ from the expected visible amount.
- **Samples with unexpected candidates:** number and rate of images where OCR returned at least one non-target monetary value.
- **Expected amount candidate precision:** expected target-amount hits divided by all extracted monetary candidates. A sample with the target amount plus two decoy amounts contributes one expected candidate and two unexpected candidates.
- **Amount-role labels:** a lexical heuristic checks words on the same OCR line as each amount, then looks for a recognized label immediately above an amount when no same-line label exists (for example, `NOMINAL TRANSFER`, `BIAYA ADMIN`, or `TOTAL DEBIT`). It reports explicitly transfer-labeled, generic amount-labeled, fee-labeled, debit-total-labeled, balance-labeled, or unclassified candidates. A generic `NOMINAL` label alone is not treated as proof that the value is a transfer amount.
- **Transfer-label match rate:** among samples with an explicitly transfer-labeled amount candidate, the share where that candidate matches the expected visible amount. This is unavailable when no transfer label was recognized.
- **Transfer-labeled candidate precision:** matching target candidates divided by all candidates associated with an explicit transfer label. Both metrics are lexical checks, not semantic verification of the transaction.
- **Mean OCR confidence:** average Tesseract confidence when the engine returned a numeric value. This is not a calibrated probability of correctness.

- **Transaction amount consistency:** checks `transfer_labeled + fee_labeled = debit_total_labeled` only when OCR confidence is at least 40 and exactly one explicitly labelled candidate is available for each of the three roles. Missing or duplicate roles, low OCR confidence, and unavailable OCR remain unassessed rather than being treated as mismatches.
- **Synthetic mismatch detection:** a paired synthetic fixture deliberately makes the visible debit total Rp500 higher than transfer amount plus the displayed fee. Manifest labels identify the deliberately consistent or inconsistent arithmetic cases. The report compares OCR results with those labels and provides true positives, false positives, false negatives, true negatives, unassessed counts, precision, recall, false-positive rate, and accuracy. These metrics measure only this controlled renderer and must not be interpreted as a bank-specific rule or fraud-detection accuracy.

The report includes aggregate OCR and transaction-consistency metrics, per-variant and per-layout breakdowns, breakdowns by amount format and typography profile, and all nine layout/typography cross-groups in each default split. Each grouped section also reports how often each OCR strategy was used. The manifest's `visible_amount_idr` is the transfer-amount target because the benchmark asks what OCR can read in the image as it exists, including deliberately edited variants. The dense-context fixture deliberately includes admin-fee and total-debit values. Same-line amount-role labels help separate them, but depend on OCR correctly reading the nearby words and are not a universal template parser or proof of transaction semantics. The transaction-consistency metric is only evaluated on samples where all three roles can be read unambiguously; it does not raise the application's risk score.

## Earlier transaction consistency baseline (29 November 2026; before mismatch fixtures)

The earlier 180-image baseline contained ten internally consistent dense-context examples and no deliberately inconsistent fixture. Its 10/10 consistency result was only a positive arithmetic sanity check; it did not test mismatch recall or false positives.

## Expanded synthetic mismatch test

The generator now adds a second dense-context image per source receipt. Its transfer amount and admin fee remain the same, while the printed total debit is deliberately higher by Rp500. The matching fixture retains the original arithmetic. These variants stay grouped with their source receipt in one split, avoiding source-level leakage between train, validation, and test.

The benchmark evaluates 190 test images by default: ten consistent and ten intentionally mismatched dense-context fixtures, plus 170 samples without all three explicit amount roles. Use the `synthetic_mismatch_detection` block in `summary.json` to review the confusion matrix and the share of labelled samples that remained unassessed. A missing OCR label is not silently counted as a correct result.

The discrepancy is a test input only. It is not a claim that an image is fraudulent, that a payment failed, or that a bank must always calculate debit totals using this exact formula.

### Measured result (29 November 2026)

Tesseract 5.5.0 with Indonesian and English language data produced the following result on the held-out `test` split (seed `20261127`):

| Metric | Result |
|---|---:|
| Test images | 190 |
| Exact target-amount OCR | 190 / 190 (100%) |
| Samples with all three amount roles | 20 |
| Samples assessed by the arithmetic check | 20 / 20 |
| True positives (deliberate mismatches found) | 10 |
| False positives (consistent examples flagged) | 0 |
| False negatives (mismatches missed) | 0 |
| True negatives (consistent examples left unflagged) | 10 |
| Mismatch precision / recall | 100% / 100% |
| False-positive rate | 0% |
| Samples without sufficient amount labels | 170 |

All ten deliberate Rp500 discrepancies were identified, and all ten matching controls were classified as consistent. No labelled example was left unassessed. The remaining 170 images lacked the complete set of transfer, fee, and debit-total labels, so the arithmetic check correctly returned `insufficient_data` for them. Mean OCR confidence across the test split was 93.83; confidence is not a calibrated probability.

This is a narrow result from ten positive and ten negative examples generated by one fictional renderer. It is useful as a regression test for these label patterns, not as an estimate of real-world fraud detection, bank-template coverage, or payment-verification accuracy.

## Archived earlier baseline (29 November 2026)

The default held-out test run (seed `20261127`, Tesseract 5.5.0, 180 images) produced:

| Metric | Result |
|---|---:|
| Samples with all three explicit amount roles | 10 / 180 |
| Samples checked arithmetically | 10 |
| Checked samples with matching sum | 10 / 10 (100%) |
| Checked samples with mismatch | 0 |
| Samples without enough labelled data | 170 |
| OCR confidence on the dense-context group | 94.23 average |

All ten `dense_amount_context` samples had one transfer-labeled amount, one admin-fee amount, and one debit-total amount. OCR read 10/10 target transfer amounts exactly and found the two additional monetary values per sample (20 non-target candidates in total). The role-aware arithmetic check confirmed the visible equation in all ten samples.

This is a narrow, positive sanity baseline: only ten controlled synthetic images exercised the arithmetic check, all generated from the same fictional renderer. It does **not** test the mismatch-detection rate on real bank receipts, nor does a 100% match rate prove real-world reliability. The other 170 samples intentionally did not include all three required roles and were left unassessed rather than guessed. Unit tests separately cover a synthetic 500-Rupiah arithmetic mismatch, missing roles, duplicate candidates, low OCR confidence, and unavailable OCR. The mismatch path remains informational and adds zero risk points.

## Output and privacy

The script writes:
- `summary.json`: engine details, exact-match/coverage/candidate-precision, role-label and transaction-consistency metrics, per-variant, per-layout, per-format, per-typography and layout/typography cross-group metrics, with OCR strategy counts for each group.
- `samples.csv`: sample identifier, layout, amount format, typography profile, variant, expected visible amount, extracted candidates, candidate role counts, transfer-labeled candidate values, arithmetic-check status and values, match flags, selected OCR strategy, and OCR confidence.

Raw OCR text and image bytes are not copied into the report. The script accepts only manifest rows explicitly marked `synthetic_only=true`, validates the selected split, and prevents image paths from escaping the dataset directory.

## GitHub Actions

The **Benchmark synthetic OCR** workflow runs on relevant pull requests and pushes to `main`, or manually from the Actions tab. It regenerates synthetic fixtures, installs Tesseract with Indonesian and English language data, evaluates the selected split (default `test`), and uploads a report artifact retained for 14 days.

## Interpretation limits

The synthetic images use a small number of programmatically rendered layouts, simple field replacements, and controlled image degradation/geometric/capture-condition transforms. The OCR may perform unusually well on them because the same fonts and layout patterns are repeated. These metrics do not estimate performance on real photographs of screens, physical glare/reflections, real display moiré, actual camera sensor pipelines, app-specific exports, unknown bank layouts, or sophisticated image edits. Real-world evaluation requires a consented, de-identified dataset with documented provenance and a privacy/security review.

BuktiScope cannot confirm settlement or account balance from an image. Payment should be confirmed through an official account transaction history or authorized payment provider.
