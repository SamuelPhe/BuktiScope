from __future__ import annotations

import argparse
import csv
import io
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from app.analyzer import _ela_analysis

SPLITS = ("train", "validation", "test")
REQUIRED_COLUMNS = {
    "sample_id", "source_receipt_id", "split", "path", "variant", "class_label",
    "manipulation_bbox_xyxy", "synthetic_only",
}
LIMITATIONS = [
    "This benchmark evaluates a coarse ELA hotspot overlay on controlled synthetic JPEG images only.",
    "A field-level overlap is not pixel-accurate localization and does not establish that an image was edited.",
    "Unmodified images may also contain ELA hotspots because text, edges, resizing, and JPEG compression affect recompression differences.",
    "The synthetic field replacements and quality transforms do not represent real bank receipts or sophisticated image editing.",
    "Results must not be presented as fraud-detection accuracy or evidence that a payment is genuine or fraudulent.",
]


def _parse_bbox(value: str, line_number: int) -> tuple[int, int, int, int] | None:
    """Read the optional field-level manipulation box from the synthetic manifest."""
    if not value.strip():
        return None
    try:
        coordinates = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Manifest row {line_number} has invalid manipulation_bbox_xyxy JSON") from exc
    if (
        not isinstance(coordinates, list)
        or len(coordinates) != 4
        or any(not isinstance(item, int) or isinstance(item, bool) for item in coordinates)
    ):
        raise ValueError(f"Manifest row {line_number} has an invalid manipulation_bbox_xyxy")
    x0, y0, x1, y1 = coordinates
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0:
        raise ValueError(f"Manifest row {line_number} has an invalid manipulation_bbox_xyxy range")
    return x0, y0, x1, y1


def load_manifest(manifest_path: Path, split: str = "test") -> list[dict[str, Any]]:
    """Load synthetic samples and reject paths that escape the dataset directory."""
    if split not in {*SPLITS, "all"}:
        raise ValueError(f"split must be one of {', '.join((*SPLITS, 'all'))}")

    manifest_path = manifest_path.resolve()
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    dataset_root = manifest_path.parent.resolve()

    samples: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with manifest_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS.difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Manifest is missing required columns: {', '.join(sorted(missing))}")

        for line_number, row in enumerate(reader, start=2):
            if str(row.get("synthetic_only", "")).strip().lower() != "true":
                raise ValueError(f"Manifest row {line_number} is not marked synthetic_only=true")

            row_split = str(row.get("split", "")).strip()
            if row_split not in SPLITS:
                raise ValueError(f"Manifest row {line_number} has an unsupported split")

            sample_id = str(row.get("sample_id", "")).strip()
            source_receipt_id = str(row.get("source_receipt_id", "")).strip()
            variant = str(row.get("variant", "")).strip()
            class_label = str(row.get("class_label", "")).strip()
            relative_value = str(row.get("path", "")).strip()
            if not sample_id or not source_receipt_id or not variant or not relative_value:
                raise ValueError(f"Manifest row {line_number} is missing sample metadata")
            if sample_id in seen_ids:
                raise ValueError(f"Duplicate sample_id in manifest: {sample_id}")
            seen_ids.add(sample_id)

            if class_label not in {"synthetic_unmodified", "synthetic_edited"}:
                raise ValueError(f"Manifest row {line_number} has an unsupported class_label")
            bbox = _parse_bbox(str(row.get("manipulation_bbox_xyxy") or ""), line_number)
            if class_label == "synthetic_edited" and bbox is None:
                raise ValueError(f"Edited manifest row {line_number} is missing its manipulation box")
            if class_label == "synthetic_unmodified" and bbox is not None:
                raise ValueError(f"Unmodified manifest row {line_number} must not have a manipulation box")

            relative_path = Path(relative_value)
            image_path = (dataset_root / relative_path).resolve()
            try:
                image_path.relative_to(dataset_root)
            except ValueError as exc:
                raise ValueError(f"Manifest row {line_number} image path escapes the dataset directory") from exc
            if not image_path.is_file():
                raise FileNotFoundError(f"Image listed in manifest does not exist: {relative_path}")

            if split == "all" or row_split == split:
                samples.append({
                    "sample_id": sample_id,
                    "source_receipt_id": source_receipt_id,
                    "split": row_split,
                    "path": relative_path.as_posix(),
                    "image_path": image_path,
                    "variant": variant,
                    "class_label": class_label,
                    "layout_id": str(row.get("layout_id") or ""),
                    "quality_transform": str(row.get("quality_transform") or ""),
                    "manipulation": str(row.get("manipulation") or ""),
                    "manipulation_bbox_xyxy": bbox,
                })

    if not samples:
        raise ValueError(f"No synthetic samples found for split '{split}'")
    return sorted(samples, key=lambda item: item["sample_id"])


def _intersection_area(
    first: tuple[int, int, int, int],
    second: tuple[int, int, int, int],
) -> int:
    """Return the pixel area shared by two xyxy boxes."""
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    return max(0, right - left) * max(0, bottom - top)


def _field_coverage(
    bbox: tuple[int, int, int, int],
    hotspots: list[dict[str, Any]],
) -> float:
    """Measure how much of the coarse edited field intersects the top ELA tiles."""
    field_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    covered_area = 0
    for hotspot in hotspots:
        hotspot_box = (
            int(hotspot["x"]),
            int(hotspot["y"]),
            int(hotspot["x"]) + int(hotspot["width"]),
            int(hotspot["y"]) + int(hotspot["height"]),
        )
        # ELA hotspots are distinct cells in a fixed grid, so their intersections do not overlap.
        covered_area += _intersection_area(bbox, hotspot_box)
    return min(1.0, covered_area / field_area)


def _top_tiles(tile_scores: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the three highest-scoring tiles without applying the app threshold."""
    return sorted(
        tile_scores,
        key=lambda item: (float(item["mean_difference"]), float(item["p95_difference"])),
        reverse=True,
    )[:3]


def _build_postcompression_patch(
    base: Image.Image,
    edited: Image.Image,
    bbox: tuple[int, int, int, int],
    patch_quality: int = 72,
) -> Image.Image:
    """Paste a separately JPEG-compressed field into a JPEG base, then export again."""
    x0, y0, x1, y1 = bbox
    if base.size != edited.size:
        raise ValueError("Base and edited images must have the same dimensions")
    if x0 < 0 or y0 < 0 or x1 > base.width or y1 > base.height:
        raise ValueError("Post-compression patch box is outside the image")

    # The patch gets its own JPEG compression pass before being placed on the base image.
    patch_buffer = io.BytesIO()
    edited.crop(bbox).save(patch_buffer, format="JPEG", quality=patch_quality)
    patch_buffer.seek(0)
    with Image.open(patch_buffer) as compressed_patch:
        composite = base.copy()
        composite.paste(compressed_patch.convert("RGB"), (x0, y0))

    # Re-export the composite so the patch and base share the same final image encoding.
    output = io.BytesIO()
    composite.save(output, format="JPEG", quality=94, optimize=True)
    output.seek(0)
    with Image.open(output) as result:
        return result.convert("RGB")


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Report edited-field overlap and hotspot frequency in unmodified controls."""
    edited = [item for item in records if item["class_label"] == "synthetic_edited"]
    unmodified = [item for item in records if item["class_label"] == "synthetic_unmodified"]

    coverage = [float(item["field_coverage"]) for item in edited]
    # Raw tile scores are opt-in; callers that only test the thresholded summary remain valid.
    raw_top3 = [
        float(item["top3_field_coverage"])
        for item in edited
        if item.get("top3_field_coverage") is not None
    ]
    localized = sum(value > 0 for value in coverage)
    raw_top3_localized = sum(value > 0 for value in raw_top3)
    return {
        "sample_count": len(records),
        "edited": {
            "sample_count": len(edited),
            "samples_with_hotspot_overlap": localized,
            "field_overlap_rate": _rate(localized, len(edited)),
            "samples_with_at_least_10_percent_field_coverage": sum(value >= 0.10 for value in coverage),
            "field_coverage_at_10_percent_rate": _rate(
                sum(value >= 0.10 for value in coverage), len(edited)
            ),
            "mean_field_coverage": round(sum(coverage) / len(coverage), 4) if coverage else None,
            "unthresholded_top3_samples_with_overlap": raw_top3_localized,
            "unthresholded_top3_field_overlap_rate": _rate(raw_top3_localized, len(raw_top3)),
            "unthresholded_top3_mean_field_coverage": (
                round(sum(raw_top3) / len(raw_top3), 4) if raw_top3 else None
            ),
            "mean_hotspot_count": (
                round(sum(int(item["hotspot_count"]) for item in edited) / len(edited), 2)
                if edited else None
            ),
        },
        "unmodified": {
            "sample_count": len(unmodified),
            "samples_with_any_hotspot": sum(int(item["hotspot_count"]) > 0 for item in unmodified),
            "hotspot_presence_rate": _rate(
                sum(int(item["hotspot_count"]) > 0 for item in unmodified), len(unmodified)
            ),
            "mean_hotspot_count": (
                round(sum(int(item["hotspot_count"]) for item in unmodified) / len(unmodified), 2)
                if unmodified else None
            ),
        },
    }


def summarize_postcompression_patch(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare local-patch coverage with each matching unmodified JPEG."""
    patched = [float(item["field_coverage"]) for item in records]
    clean = [float(item["paired_clean_field_coverage"]) for item in records]
    gains = [after - before for after, before in zip(patched, clean)]
    patched_top3 = [float(item["top3_field_coverage"]) for item in records]
    clean_top3 = [float(item["paired_clean_top3_field_coverage"]) for item in records]
    top3_gains = [after - before for after, before in zip(patched_top3, clean_top3)]
    return {
        "sample_count": len(records),
        "patched_samples_with_hotspot_overlap": sum(value > 0 for value in patched),
        "patched_field_overlap_rate": _rate(
            sum(value > 0 for value in patched), len(patched)
        ),
        "patched_mean_field_coverage": (
            round(sum(patched) / len(patched), 4) if patched else None
        ),
        "paired_clean_samples_with_hotspot_overlap": sum(value > 0 for value in clean),
        "paired_clean_field_overlap_rate": _rate(
            sum(value > 0 for value in clean), len(clean)
        ),
        "paired_clean_mean_field_coverage": (
            round(sum(clean) / len(clean), 4) if clean else None
        ),
        "mean_field_coverage_gain": (
            round(sum(gains) / len(gains), 4) if gains else None
        ),
        "samples_with_positive_coverage_gain": sum(value > 0 for value in gains),
        "unthresholded_top3_field_overlap_rate": _rate(
            sum(value > 0 for value in patched_top3), len(patched_top3)
        ),
        "unthresholded_top3_mean_field_coverage": (
            round(sum(patched_top3) / len(patched_top3), 4) if patched_top3 else None
        ),
        "paired_clean_unthresholded_top3_field_overlap_rate": _rate(
            sum(value > 0 for value in clean_top3), len(clean_top3)
        ),
        "paired_clean_unthresholded_top3_mean_field_coverage": (
            round(sum(clean_top3) / len(clean_top3), 4) if clean_top3 else None
        ),
        "unthresholded_top3_mean_coverage_gain": (
            round(sum(top3_gains) / len(top3_gains), 4) if top3_gains else None
        ),
        "samples_with_positive_unthresholded_top3_gain": sum(
            value > 0 for value in top3_gains
        ),
    }


def _write_reports(output_dir: Path, summary: dict[str, Any], records: list[dict[str, Any]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    fields = (
        "scenario", "sample_id", "source_receipt_id", "split", "class_label",
        "variant", "layout_id", "quality_transform", "manipulation",
        "manipulation_bbox_xyxy", "patch_quality", "hotspot_count",
        "field_coverage", "top3_field_coverage",
        "paired_clean_field_coverage", "coverage_gain",
        "paired_clean_top3_field_coverage", "top3_coverage_gain", "hotspots_json",
    )
    with (output_dir / "samples.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            row = {field: record.get(field) for field in fields}
            row["manipulation_bbox_xyxy"] = (
                json.dumps(row["manipulation_bbox_xyxy"])
                if row["manipulation_bbox_xyxy"] is not None else ""
            )
            for metric in (
                "field_coverage", "top3_field_coverage",
                "paired_clean_field_coverage", "coverage_gain",
                "paired_clean_top3_field_coverage", "top3_coverage_gain",
            ):
                row[metric] = (
                    f"{float(row[metric]):.4f}" if row[metric] is not None else ""
                )
            row["hotspots_json"] = json.dumps(record["hotspots"], separators=(",", ":"))
            writer.writerow(row)


def evaluate_manifest(manifest_path: Path, split: str, output_dir: Path) -> dict[str, Any]:
    """Run the existing ELA routine on selected samples and write a compact report."""
    samples = load_manifest(manifest_path, split)
    records: list[dict[str, Any]] = []

    for sample in samples:
        try:
            with Image.open(sample["image_path"]) as source:
                source.verify()
            with Image.open(sample["image_path"]) as source:
                image_format = (source.format or "").upper()
                image = ImageOps.exif_transpose(source).convert("RGB")
        except Exception as exc:
            raise RuntimeError(f"Could not read sample {sample['sample_id']}: {exc}") from exc

        if image_format != "JPEG":
            raise ValueError(f"Sample {sample['sample_id']} is not a JPEG image")
        bbox = sample["manipulation_bbox_xyxy"]
        if bbox and (bbox[2] > image.width or bbox[3] > image.height):
            raise ValueError(f"Sample {sample['sample_id']} has a manipulation box outside the image")

        ela = _ela_analysis(image, image_format, include_tile_scores=True)
        if ela is None or not ela.get("available") or "tile_scores" not in ela:
            raise RuntimeError(f"ELA was unavailable for sample {sample['sample_id']}")
        hotspots = ela.get("hotspots", [])
        records.append({
            **{key: sample[key] for key in (
                "sample_id", "source_receipt_id", "split", "class_label", "variant",
                "layout_id", "quality_transform", "manipulation",
            )},
            "scenario": "single_export_replacement",
            "manipulation_bbox_xyxy": bbox,
            "hotspot_count": len(hotspots),
            "field_coverage": _field_coverage(bbox, hotspots) if bbox else None,
            "top3_field_coverage": (
                _field_coverage(bbox, _top_tiles(ela["tile_scores"])) if bbox else None
            ),
            "tile_scores": ela["tile_scores"],
            "hotspots": hotspots,
        })

    # Build a paired local-patch experiment from each edit and its matching clean source.
    records_by_id = {record["sample_id"]: record for record in records}
    samples_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        samples_by_source[sample["source_receipt_id"]].append(sample)

    patch_records: list[dict[str, Any]] = []
    for source_id, source_samples in sorted(samples_by_source.items()):
        clean_sample = next(
            (item for item in source_samples if item["variant"] == "clean"), None
        )
        edited_samples = [
            item for item in source_samples if item["class_label"] == "synthetic_edited"
        ]
        if edited_samples and clean_sample is None:
            raise ValueError(f"Edited samples for {source_id} have no matching clean source")

        for edited_sample in edited_samples:
            bbox = edited_sample["manipulation_bbox_xyxy"]
            try:
                with Image.open(clean_sample["image_path"]) as source:
                    base_image = ImageOps.exif_transpose(source).convert("RGB")
                with Image.open(edited_sample["image_path"]) as source:
                    edited_image = ImageOps.exif_transpose(source).convert("RGB")
            except Exception as exc:
                raise RuntimeError(
                    f"Could not build local-patch sample for {edited_sample['sample_id']}: {exc}"
                ) from exc

            clean_record = records_by_id[clean_sample["sample_id"]]
            clean_coverage = _field_coverage(bbox, clean_record["hotspots"])
            clean_top3_coverage = _field_coverage(
                bbox, _top_tiles(clean_record["tile_scores"])
            )
            # Compare a moderate and a deliberately severe local JPEG compression pass.
            for patch_quality in (72, 35):
                patched_image = _build_postcompression_patch(
                    base_image, edited_image, bbox, patch_quality
                )
                patched_ela = _ela_analysis(
                    patched_image, "JPEG", include_tile_scores=True
                )
                if (
                    patched_ela is None
                    or not patched_ela.get("available")
                    or "tile_scores" not in patched_ela
                ):
                    raise RuntimeError(
                        f"ELA was unavailable for local-patch sample {edited_sample['sample_id']}"
                    )

                patched_hotspots = patched_ela.get("hotspots", [])
                patched_coverage = _field_coverage(bbox, patched_hotspots)
                patched_top3_coverage = _field_coverage(
                    bbox, _top_tiles(patched_ela["tile_scores"])
                )
                patch_records.append({
                    "scenario": "postcompression_local_patch",
                    "sample_id": (
                        edited_sample["sample_id"] + f"_postcompression_q{patch_quality}"
                    ),
                    "source_receipt_id": source_id,
                    "split": edited_sample["split"],
                    "class_label": "synthetic_edited",
                    "variant": edited_sample["variant"],
                    "layout_id": edited_sample["layout_id"],
                    "quality_transform": (
                        f"jpeg_patch_q{patch_quality}_then_full_export_q94"
                    ),
                    "patch_quality": patch_quality,
                    "manipulation": edited_sample["manipulation"],
                    "manipulation_bbox_xyxy": bbox,
                    "hotspot_count": len(patched_hotspots),
                    "field_coverage": patched_coverage,
                    "top3_field_coverage": patched_top3_coverage,
                    "paired_clean_field_coverage": clean_coverage,
                    "coverage_gain": patched_coverage - clean_coverage,
                    "paired_clean_top3_field_coverage": clean_top3_coverage,
                    "top3_coverage_gain": patched_top3_coverage - clean_top3_coverage,
                    "hotspots": patched_hotspots,
                })

    by_variant: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_layout: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_variant[record["variant"]].append(record)
        by_layout[record["layout_id"]].append(record)

    summary = {
        "benchmark": "synthetic_ela_localization",
        "split": split,
        "metrics": summarize(records),
        "post_compression_patch": {
            "sample_count": len(patch_records),
            "by_patch_quality": {
                str(quality): summarize_postcompression_patch([
                    item for item in patch_records
                    if item["patch_quality"] == quality
                ])
                for quality in (72, 35)
            },
        },
        "by_variant": {
            key: summarize(group) for key, group in sorted(by_variant.items())
        },
        "by_layout": {
            key: summarize(group) for key, group in sorted(by_layout.items())
        },
        "hotspot_method": "Existing BuktiScope ELA: 4x4 relative tiles, median + 2.5 MAD with 0.5 floor, up to three hotspots",
        "limitations": LIMITATIONS,
    }
    _write_reports(output_dir, summary, records + patch_records)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate ELA hotspot overlap on the synthetic receipt dataset."
    )
    parser.add_argument("--manifest", type=Path, default=Path("data/synthetic/manifest.csv"))
    parser.add_argument("--split", choices=(*SPLITS, "all"), default="test")
    parser.add_argument("--output-dir", type=Path, default=Path("data/ela-benchmark"))
    args = parser.parse_args()
    try:
        summary = evaluate_manifest(args.manifest, args.split, args.output_dir)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "single_export_replacement": summary["metrics"],
        "post_compression_patch": summary["post_compression_patch"],
    }, indent=2))


if __name__ == "__main__":
    main()
