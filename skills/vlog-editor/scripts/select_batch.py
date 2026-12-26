#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from decision_exclusions import restricted_paths
from common import assert_local_output, read_jsonl, read_project, utc_now, write_json, write_jsonl


MAX_BATCH_SIZE = 40


def location_for(relative_path: str) -> str:
    parts = Path(relative_path).parts
    if len(parts) > 2:
        return parts[1]
    if len(parts) > 1:
        return parts[0]
    return "."


def spread_rows(rows: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    if count <= 0:
        return []
    ordered = sorted(rows, key=lambda row: (row.get("creation_time") or "", row["relative_path"].casefold()))
    if len(ordered) <= count:
        return ordered
    indexes = [round(i * (len(ordered) - 1) / (count - 1)) for i in range(count)] if count > 1 else [len(ordered) // 2]
    return [ordered[index] for index in indexes]


def allocate(groups: dict[str, list[dict[str, Any]]], limit: int) -> dict[str, int]:
    names = sorted(groups, key=str.casefold)
    if not names or limit <= 0:
        return {}
    total = sum(len(groups[name]) for name in names)
    quotas = {name: 1 for name in names} if limit >= len(names) else {name: 0 for name in names}
    remaining = limit - sum(quotas.values())
    while remaining > 0:
        candidates = [name for name in names if quotas[name] < len(groups[name])]
        if not candidates:
            break
        name = max(
            candidates,
            key=lambda item: (len(groups[item]) * limit / total - quotas[item], len(groups[item]), item),
        )
        quotas[name] += 1
        remaining -= 1
    return quotas


def select_rows(
    inventory: list[dict[str, Any]], limit: int, excluded_paths: set[str], orientation: str = "all"
) -> list[dict[str, Any]]:
    if not 1 <= limit <= MAX_BATCH_SIZE:
        raise ValueError(f"limit must be between 1 and {MAX_BATCH_SIZE}")
    candidates = [
        row for row in inventory
        if (orientation == "all" or row.get("orientation") == orientation)
        and row.get("probe_status") == "ok"
        and row["relative_path"] not in excluded_paths
    ]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in candidates:
        groups[location_for(row["relative_path"])].append(row)
    quotas = allocate(groups, min(limit, len(candidates)))
    selected: list[dict[str, Any]] = []
    for location in sorted(groups, key=str.casefold):
        selected.extend(spread_rows(groups[location], quotas[location]))
    return sorted(selected, key=lambda row: (row.get("creation_time") or "", row["relative_path"].casefold()))


def select_named_rows(
    inventory: list[dict[str, Any]], paths: list[str], excluded_paths: set[str], orientation: str = "all"
) -> list[dict[str, Any]]:
    if not 1 <= len(paths) <= MAX_BATCH_SIZE:
        raise ValueError(f"curated path list must contain between 1 and {MAX_BATCH_SIZE} items")
    if len(paths) != len(set(paths)):
        raise ValueError("curated path list contains duplicate paths")
    by_path = {row["relative_path"]: row for row in inventory}
    selected: list[dict[str, Any]] = []
    for relative_path in paths:
        row = by_path.get(relative_path)
        if row is None:
            raise ValueError(f"curated path is not present in inventory: {relative_path}")
        if (
            (orientation != "all" and row.get("orientation") != orientation)
            or row.get("probe_status") != "ok"
        ):
            raise ValueError(f"curated path is not an eligible {orientation} video: {relative_path}")
        if relative_path in excluded_paths:
            raise ValueError(f"curated path already has visual results: {relative_path}")
        selected.append(row)
    return selected


def read_path_list(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]


def run(
    project_dir: Path, output: Path | None, limit: int, include_existing: bool,
    paths_file: Path | None = None, orientation: str = "all",
) -> dict[str, Any]:
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    assert_local_output(project_path / "analysis", Path(project["media_root"]))
    inventory = read_jsonl(project_path / "analysis" / "inventory.jsonl")
    if not inventory:
        raise RuntimeError("Inventory is empty; run inventory.py first")
    restricted = restricted_paths(project_path)
    inventory = [row for row in inventory if row["relative_path"] not in restricted]
    existing = set()
    if not include_existing:
        from visual_inputs import reusable_visual
        known = {row["relative_path"]: row.get("fingerprint") for row in inventory}
        existing = {row["relative_path"] for row in read_jsonl(project_path / "analysis" / "visual-manifest.jsonl")
                    if reusable_visual(row, known.get(row["relative_path"]), project_path)}
    selected = (
        select_named_rows(inventory, read_path_list(paths_file), existing, orientation)
        if paths_file else select_rows(inventory, limit, existing, orientation)
    )
    if not selected:
        raise RuntimeError(f"No eligible {orientation} media remains for this batch")
    output_path = (output or project_path / "analysis" / "batches" / f"{orientation}-batch.jsonl").resolve()
    try:
        output_path.relative_to(project_path)
    except ValueError as error:
        raise RuntimeError("Batch manifest must be stored inside the project directory") from error
    assert_local_output(output_path, Path(project["media_root"]))
    generated_at = utc_now()
    rows = [
        {
            "relative_path": row["relative_path"],
            "fingerprint": row.get("fingerprint"),
            "orientation": row.get("orientation"),
            "location": location_for(row["relative_path"]),
            "duration": row.get("duration"),
            "selected_at": generated_at,
        }
        for row in selected
    ]
    write_jsonl(output_path, rows)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[row["location"]] += 1
    report = {
        "project": project.get("name"),
        "generated_at": generated_at,
        "selection": str(output_path),
        "items": len(rows),
        "orientation": orientation,
        "excluded_existing_visuals": 0 if include_existing else sum(
            (orientation == "all" or row.get("orientation") == orientation)
            and row["relative_path"] in existing for row in inventory
        ),
        "location_counts": dict(counts),
        "total_duration_seconds": round(sum(float(row.get("duration") or 0) for row in rows), 3),
    }
    write_json(output_path.with_suffix(".report.json"), report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Select a bounded orientation-aware analysis batch")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--include-existing", action="store_true")
    parser.add_argument(
        "--orientation",
        choices=("landscape", "portrait", "square", "all"),
        default="all",
        help="Include every orientation by default; restrict only for an explicitly scoped batch",
    )
    parser.add_argument("--paths-file", type=Path, help="Optional ordered list of curated relative paths")
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.output, args.limit, args.include_existing, args.paths_file, args.orientation), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
