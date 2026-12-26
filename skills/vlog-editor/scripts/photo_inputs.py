#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from common import (
    assert_local_output,
    project_lock,
    read_jsonl,
    read_project,
    source_id,
    utc_now,
    write_json,
    write_jsonl,
)
from decision_exclusions import is_photo, restricted_paths
from inventory import PHOTO_EXTENSIONS
from PIL import Image, ImageDraw, ImageOps, ImageStat

IMAGE_EXTENSIONS = PHOTO_EXTENSIONS
ANALYSIS_VERSION = 2
MAX_BATCH_SIZE = 50
BATCH_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def discover_images(media_root: Path) -> list[Path]:
    return sorted(
        (path for path in media_root.rglob("*")
         if path.suffix.lower() in IMAGE_EXTENSIONS and path.is_file() and path.resolve() == path),
        key=lambda path: path.relative_to(media_root).as_posix().casefold(),
    )


def sample_images(paths: list[Path], media_root: Path, limit: int) -> list[Path]:
    if limit >= len(paths):
        return paths
    groups: dict[str, list[Path]] = {}
    for path in paths:
        relative = path.relative_to(media_root)
        groups.setdefault(relative.parts[0], []).append(path)
    group_names = sorted(groups, key=str.casefold)
    quotas = {name: 0 for name in group_names}
    remaining = limit
    while remaining > 0:
        allocated = False
        for name in group_names:
            if remaining == 0:
                break
            if quotas[name] >= len(groups[name]):
                continue
            quotas[name] += 1
            remaining -= 1
            allocated = True
        if not allocated:
            break
    queues: dict[str, list[Path]] = {}
    for name in group_names:
        count = quotas[name]
        items = groups[name]
        if count <= 0:
            queues[name] = []
        elif count == 1:
            queues[name] = [items[len(items) // 2]]
        else:
            indexes = [round(i * (len(items) - 1) / (count - 1)) for i in range(count)]
            queues[name] = [items[i] for i in indexes]
    selected: list[Path] = []
    while len(selected) < limit and any(queues.values()):
        for name in group_names:
            if queues[name] and len(selected) < limit:
                selected.append(queues[name].pop(0))
    return selected


def select_image_stream(payload: dict[str, Any]) -> int:
    streams = [stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"]
    if not streams:
        raise RuntimeError("image container has no decodable video stream")
    independent = [stream for stream in streams if not stream.get("disposition", {}).get("dependent")]
    candidates = independent or streams
    best = max(candidates, key=lambda stream: int(stream.get("width") or 0) * int(stream.get("height") or 0))
    return int(best["index"])


def is_effectively_black(image: Image.Image) -> bool:
    sample = image.convert("L")
    sample.thumbnail((256, 256))
    mean = float(ImageStat.Stat(sample).mean[0])
    extrema = sample.getextrema()
    return mean < 2.0 and extrema[1] < 8


def source_exif_orientation(source: Path) -> int | None:
    """Read orientation when Pillow understands the source; absence is safe."""
    try:
        with Image.open(source) as opened:
            value = opened.getexif().get(274)
            return int(value) if value is not None else None
    except Exception:
        return None


def heif_rotation_quadrants(source: Path) -> int | None:
    """Return the primary HEIF irot value (counter-clockwise 90° units)."""
    try:
        # HEIF item properties, including irot, reside near the front of these
        # camera files.  A bounded read keeps this metadata check inexpensive.
        with source.open("rb") as handle:
            data = handle.read(1_048_576)
    except OSError:
        return None
    marker = data.find(b"irot")
    if marker < 4 or marker + 5 > len(data):
        return None
    box_size = int.from_bytes(data[marker - 4:marker], "big")
    if box_size != 9:
        return None
    return data[marker + 4] & 0b11


def stream_orientation(stream: dict[str, Any]) -> int | None:
    """Read FFmpeg's rotation metadata for containers Pillow cannot open."""
    tags = stream.get("tags") or {}
    value = tags.get("rotate")
    if value is None:
        for side_data in stream.get("side_data_list") or []:
            if side_data.get("rotation") is not None:
                value = side_data["rotation"]
                break
    try:
        rotation = int(round(float(value))) % 360
    except (TypeError, ValueError):
        return None
    return {0: 1, 90: 6, 180: 3, 270: 8}.get(rotation)


def apply_orientation(image: Image.Image, orientation: int | None) -> Image.Image:
    transpose = {
        2: Image.Transpose.FLIP_LEFT_RIGHT,
        3: Image.Transpose.ROTATE_180,
        4: Image.Transpose.FLIP_TOP_BOTTOM,
        5: Image.Transpose.TRANSPOSE,
        6: Image.Transpose.ROTATE_270,
        7: Image.Transpose.TRANSVERSE,
        8: Image.Transpose.ROTATE_90,
    }.get(orientation)
    return image.transpose(transpose) if transpose is not None else image


def apply_heif_rotation(image: Image.Image, quadrants: int | None) -> Image.Image:
    if quadrants is None or quadrants == 0:
        return image
    return image.rotate(quadrants * 90, expand=True)


def render_preview(source: Path, destination: Path, max_dimension: int = 1280) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    exif_orientation = source_exif_orientation(source)
    heif_rotation = heif_rotation_quadrants(source) if source.suffix.lower() == ".hif" else None
    try:
        completed = subprocess.run(
            ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "82", "-Z", str(max_dimension), str(source), "--out", str(destination)],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        completed = subprocess.CompletedProcess(["sips"], 1, stderr="sips unavailable")
    sips_reason: str | None = None
    if completed.returncode == 0 and destination.is_file():
        try:
            with Image.open(destination) as opened:
                normalized = ImageOps.exif_transpose(opened).convert("RGB")
                # sips does not consistently apply the HEIF irot property for
                # Fujifilm HIF embedded previews.
                if exif_orientation is None:
                    normalized = apply_heif_rotation(normalized, heif_rotation)
                if not is_effectively_black(normalized):
                    normalized.save(destination, quality=86)
                    return
            sips_reason = "sips produced a black preview"
        except Exception as exc:
            sips_reason = f"sips preview could not be read: {exc}"
    else:
        sips_reason = completed.stderr.strip() or f"sips failed for {source}"

    # Some Fujifilm HIF files are decodable by FFmpeg even when macOS sips
    # rejects them.  Keep the fallback independent from sips' output so a
    # failed or partial destination never prevents this second attempt.
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-print_format", "json", str(source)],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(probe.stdout)
        stream_index = select_image_stream(payload)
        selected_stream = next(stream for stream in payload["streams"] if int(stream["index"]) == stream_index)
    except Exception as exc:
        raise RuntimeError(f"{sips_reason}; ffprobe fallback failed: {exc}") from exc

    fallback = destination.with_suffix(".fallback.jpg")
    try:
        try:
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
                    "-map", f"0:{stream_index}", "-frames:v", "1",
                    "-vf", f"scale='min({max_dimension},iw)':-2:flags=lanczos", "-q:v", "3", str(fallback),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
        except Exception as exc:
            raise RuntimeError(f"{sips_reason}; ffmpeg fallback failed: {exc}") from exc
        with Image.open(fallback) as opened:
            image = opened.convert("RGB")
            image = apply_orientation(image, exif_orientation or stream_orientation(selected_stream))
            if exif_orientation is None:
                image = apply_heif_rotation(image, heif_rotation)
            if is_effectively_black(image):
                raise RuntimeError(f"all preview decoders produced a black image for {source}")
            image.save(destination, quality=86)
    finally:
        fallback.unlink(missing_ok=True)


def make_overview(rows: list[dict[str, Any]], project_dir: Path, destination: Path) -> None:
    tile_width, tile_height = 360, 270
    columns = 3
    rows_count = (len(rows) + columns - 1) // columns
    canvas = Image.new("RGB", (columns * tile_width, rows_count * (tile_height + 54)), "white")
    draw = ImageDraw.Draw(canvas)
    for index, row in enumerate(rows):
        image = Image.open(project_dir / row["preview_path"]).convert("RGB")
        image = ImageOps.contain(image, (tile_width, tile_height))
        x = (index % columns) * tile_width + (tile_width - image.width) // 2
        y = (index // columns) * (tile_height + 54) + (tile_height - image.height) // 2
        canvas.paste(image, (x, y))
        label = f"{index + 1:02d}  {row['relative_path']}"
        draw.text((index % columns * tile_width + 8, y // (tile_height + 54) * (tile_height + 54) + tile_height + 8), label[:56], fill="#202020")
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, quality=88)


def validate_batch_name(batch_name: str) -> str:
    if not BATCH_NAME_RE.fullmatch(batch_name):
        raise ValueError(
            "Batch name must be 1-64 characters using letters, numbers, dots, underscores, or hyphens"
        )
    return batch_name


def fingerprint_for(source: Path) -> tuple[str, Any]:
    stat = source.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}", stat


def load_explicit_selection(selection_path: Path, media_root: Path, excluded: set[str]) -> list[dict[str, str]]:
    entries = read_jsonl(selection_path)
    if not entries:
        raise RuntimeError(f"Selection is empty: {selection_path}")
    if len(entries) > MAX_BATCH_SIZE:
        raise RuntimeError(f"Selection has {len(entries)} items; maximum is {MAX_BATCH_SIZE}")
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        relative = entry.get("relative_path")
        if not isinstance(relative, str) or not relative or not is_photo(relative):
            raise RuntimeError(f"Selection entry is missing relative_path: {entry!r}")
        if relative in seen:
            raise RuntimeError(f"Selection contains duplicate relative_path: {relative}")
        seen.add(relative)
        if relative in excluded:
            raise RuntimeError(f"Excluded photo: {relative}. Refresh the selection and use a new --batch-name")
        source = media_root / relative
        if source.resolve() != source or not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
            raise RuntimeError(f"Selection path is not a readable supported image: {relative}")
        fingerprint, _ = fingerprint_for(source)
        expected = [entry[key] for key in ("source_fingerprint", "fingerprint") if key in entry]
        if not expected or any(value != fingerprint for value in expected):
            raise RuntimeError(f"Selection fingerprint is missing or stale for: {relative}")
        selected.append({"relative_path": relative, "fingerprint": fingerprint})
    return selected


def batch_manifest_rows(paths: list[Path], media_root: Path) -> list[dict[str, Any]]:
    rows = []
    for source in paths:
        fingerprint, _ = fingerprint_for(source)
        rows.append({"relative_path": source.relative_to(media_root).as_posix(), "fingerprint": fingerprint})
    return rows


def reusable_preview(project: Path, relative: str, old: dict[str, Any], fingerprint: str) -> bool:
    preview = project / "photo-thumbnails" / f"{source_id(relative)}.jpg"
    return (old.get("status") == "ok" and old.get("analysis_version") == ANALYSIS_VERSION
            and old.get("fingerprint") == fingerprint
            and old.get("preview_path") == preview.relative_to(project).as_posix()
            and preview.is_file() and preview.resolve() == preview)


def processing_counts(
    discovered: list[Path], previous: dict[str, dict[str, Any]], media_root: Path, project: Path
) -> tuple[int, int]:
    """Return unchanged-processed and still-needed counts using metadata only."""
    unchanged = 0
    for source in discovered:
        relative = source.relative_to(media_root).as_posix()
        if reusable_preview(project, relative, previous.get(relative, {}), fingerprint_for(source)[0]):
            unchanged += 1
    return unchanged, len(discovered) - unchanged


def merge_inventory(
    inventory_path: Path, rows: list[dict[str, Any]]) -> None:
    """Merge just-completed records without dropping the pilot or earlier batches."""
    with project_lock(inventory_path.parent / ".locks" / "photo-inventory.lock"):
        merged = {row["relative_path"]: row for row in read_jsonl(inventory_path)}
        merged.update({row["relative_path"]: row for row in rows})
        write_jsonl(inventory_path, [merged[key] for key in sorted(merged, key=str.casefold)])


def run(
    project_dir: Path,
    limit: int,
    *,
    batch_name: str = "pilot",
    selection_path: Path | None = None,
    exclude_processed: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not 1 <= limit <= MAX_BATCH_SIZE:
        raise ValueError(f"Photo batch limit must be between 1 and {MAX_BATCH_SIZE}")
    batch_name = validate_batch_name(batch_name)
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    assert_local_output(project_path, media_root)
    for folder in ("analysis", "photo-thumbnails", "photo-contact-sheets"):
        if (project_path / folder).resolve() != project_path / folder:
            raise ValueError("Expected project-local photo outputs")
    inventory_path = project_path / "analysis" / "photo-inventory.jsonl"
    previous = {row["relative_path"]: row for row in read_jsonl(inventory_path)}
    batch_dir = project_path / "analysis" / "photo-batches"
    batch_manifest = batch_dir / f"{batch_name}.jsonl"
    excluded = restricted_paths(project_path)
    resumed_from_manifest = batch_manifest.exists()
    if selection_path is not None or resumed_from_manifest:
        # Explicit requests and retries are bounded even on large network volumes.
        selected_manifest = load_explicit_selection(selection_path or batch_manifest, media_root, excluded)
        if (selection_path is not None and resumed_from_manifest
                and selected_manifest != load_explicit_selection(batch_manifest, media_root, excluded)):
            raise RuntimeError("Selection differs from the saved batch. Use a new --batch-name")
        discovered = [media_root / row["relative_path"] for row in selected_manifest]
        count_scope = "selection" if selection_path is not None else "manifest"
    else:
        discovered = [path for path in discover_images(media_root)
                      if path.relative_to(media_root).as_posix() not in excluded]
        count_scope = "discovery"
        candidates = discovered
        if exclude_processed:
            candidates = []
            for path in discovered:
                relative = path.relative_to(media_root).as_posix()
                if not reusable_preview(project_path, relative, previous.get(relative, {}), fingerprint_for(path)[0]):
                    candidates.append(path)
        selected_manifest = batch_manifest_rows(sample_images(candidates, media_root, limit), media_root)
    unchanged_processed, unprocessed_or_changed = processing_counts(discovered, previous, media_root, project_path)
    planned_output = {
        "inventory": inventory_path.relative_to(project_path).as_posix(),
        "batch_manifest": batch_manifest.relative_to(project_path).as_posix(),
        "overview": (project_path / "photo-contact-sheets" / f"{batch_name}-overview.jpg").relative_to(project_path).as_posix(),
        "report": (batch_dir / f"{batch_name}.report.json").relative_to(project_path).as_posix(),
    }
    if dry_run:
        return {
            "project": project.get("name"),
            "dry_run": True,
            "source_images_discovered": len(discovered),
            "processed_unchanged": unchanged_processed,
            "unprocessed_or_changed": unprocessed_or_changed,
            "count_scope": count_scope,
            "selected": len(selected_manifest),
            "resumed_from_manifest": resumed_from_manifest,
            "selected_paths": [row["relative_path"] for row in selected_manifest],
            "planned_output": planned_output,
        }

    # Persist the planned paths before reading image contents. If decoding is interrupted,
    # reusing this batch name resumes exactly this set instead of silently advancing.
    if not resumed_from_manifest and selected_manifest:
        with project_lock(batch_dir / ".locks" / f"{batch_name}.lock"):
            if batch_manifest.exists():
                raise RuntimeError("Photo batch was planned concurrently. Retry with the same selection")
            write_jsonl(batch_manifest, selected_manifest)
    output_rows: list[dict[str, Any]] = []
    reused = 0
    generated = 0
    errors = 0
    for row in selected_manifest:
        relative = row["relative_path"]
        source = media_root / relative
        fingerprint, stat = fingerprint_for(source)
        if source.resolve() != source or fingerprint != row["fingerprint"]:
            raise RuntimeError(f"Selection changed since planning: {relative}")
        preview = project_path / "photo-thumbnails" / f"{source_id(relative)}.jpg"
        old = previous.get(relative, {})
        if reusable_preview(project_path, relative, old, fingerprint):
            output_rows.append(old)
            reused += 1
            continue
        if preview.resolve() != preview:
            raise ValueError("Expected a project-local photo preview")
        try:
            render_preview(source, preview)
            with Image.open(preview) as image:
                width, height = image.size
            output_rows.append(
                {
                    "relative_path": relative,
                    "filename": source.name,
                    "source_group": Path(relative).parts[0],
                    "file_size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "fingerprint": fingerprint,
                    "preview_path": preview.relative_to(project_path).as_posix(),
                    "preview_resolution": {"width": width, "height": height},
                    "orientation": "landscape" if width > height else "portrait" if height > width else "square",
                    "status": "ok",
                    "error": None,
                    "analysis_version": ANALYSIS_VERSION,
                }
            )
            generated += 1
        except Exception as exc:
            output_rows.append(
                {
                    "relative_path": relative,
                    "filename": source.name,
                    "source_group": Path(relative).parts[0],
                    "file_size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "fingerprint": fingerprint,
                    "status": "error",
                    "error": str(exc),
                    "analysis_version": ANALYSIS_VERSION,
                }
            )
            errors += 1
    merge_inventory(inventory_path, output_rows)
    valid_rows = [row for row in output_rows if row["status"] == "ok"]
    overview = project_path / "photo-contact-sheets" / f"{batch_name}-overview.jpg"
    if valid_rows:
        make_overview(valid_rows, project_path, overview)
    report = {
        "project": project.get("name"),
        "run_at": utc_now(),
        "batch_name": batch_name,
        "resumed_from_manifest": resumed_from_manifest,
        "source_images_discovered": len(discovered),
        "processed_unchanged": unchanged_processed,
        "unprocessed_or_changed": unprocessed_or_changed,
        "count_scope": count_scope,
        "selected": len(selected_manifest),
        "selected_paths": [row["relative_path"] for row in selected_manifest],
        "new_or_changed_generated": generated,
        "unchanged_reused": reused,
        "errors": errors,
        "output": inventory_path.relative_to(project_path).as_posix(),
        "batch_manifest": batch_manifest.relative_to(project_path).as_posix(),
        "overview": overview.relative_to(project_path).as_posix() if valid_rows else None,
    }
    write_json(batch_dir / f"{batch_name}.report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a bounded read-only photo batch and contact sheet")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--batch-name", default="pilot", help="Stable batch name; reusing it resumes the same paths")
    parser.add_argument("--selection", type=Path,
                        help="JSONL of up to 50 photos with relative_path and source_fingerprint or fingerprint")
    parser.add_argument("--exclude-processed", action="store_true", help="Retry failed, missing, outdated or changed previews")
    parser.add_argument("--dry-run", action="store_true", help="List the next batch and output locations without decoding or writing")
    args = parser.parse_args()
    print(
        json.dumps(
            run(
                args.project,
                args.limit,
                batch_name=args.batch_name,
                selection_path=args.selection,
                exclude_processed=args.exclude_processed,
                dry_run=args.dry_run,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
