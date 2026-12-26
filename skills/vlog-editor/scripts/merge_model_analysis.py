#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from common import assert_local_output, read_project, write_jsonl
from decision_exclusions import decision_files
from validate_model_output import SCHEMA, candidate_errors, candidate_sources


RATINGS = SCHEMA["properties"]["rating"]["enum"]


def available(item):
    if "spans" in item:
        return bool(item["spans"])
    return item.get("probe_status") == "ok"


@dataclass(frozen=True)
class SourcedRow:
    row: dict[str, Any]
    source: Path
    line: int


def read_sourced_jsonl(paths: Iterable[Path]) -> list[SourcedRow]:
    rows: list[SourcedRow] = []
    for path in paths:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{path}:{line_number}: each JSONL line must be an object")
                rows.append(SourcedRow(value, path, line_number))
    return rows


def eligible_inventory_rows(
    inventory: list[dict[str, Any]], orientation: str
) -> list[dict[str, Any]]:
    return [
        row
        for row in inventory
        if available(row)
        and (orientation == "all" or row.get("orientation") == orientation)
    ]


def merge_rows(
    inventory: list[dict[str, Any]],
    sourced_rows: list[SourcedRow],
    *,
    orientation: str = "all",
    require_complete: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    inventory_by_path: dict[str, dict[str, Any]] = {}
    for item in inventory:
        relative_path = item.get("relative_path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("inventory contains an item without relative_path")
        if relative_path in inventory_by_path:
            raise ValueError(f"inventory contains duplicate relative_path: {relative_path}")
        inventory_by_path[relative_path] = item

    eligible = eligible_inventory_rows(inventory, orientation)
    eligible_paths = {item["relative_path"] for item in eligible}
    merged_by_path: dict[str, SourcedRow] = {}
    duplicate_identical = 0
    excluded_orientation = 0
    unknown_orientation = 0
    excluded_not_decodable = 0
    excluded_restricted = 0

    for sourced in sourced_rows:
        relative_path = sourced.row.get("relative_path")
        location = f"{sourced.source}:{sourced.line}"
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError(f"{location}: missing relative_path")
        item = inventory_by_path.get(relative_path)
        if item is None:
            raise ValueError(f"{location}: path is not present in inventory: {relative_path}")
        if orientation != "all" and item.get("orientation") != orientation:
            if not item.get("orientation"):
                unknown_orientation += 1
            else:
                excluded_orientation += 1
            continue
        if item.get("probe_status", "ok") != "ok":
            excluded_not_decodable += 1
            continue

        if not available(item):
            excluded_restricted += 1
            continue
        if "spans" in item:
            # Preserve compact path + rating imports. Full candidate rows use the same contract as validation.
            compact = sourced.row.keys() <= {"relative_path", "rating", "source_fingerprint"}
            errors = candidate_errors(sourced.row, item, ratings_only=compact)
            if errors:
                raise ValueError(f"{location}: {relative_path}: {', '.join(errors)}")

        rating = sourced.row.get("rating")
        if not isinstance(rating, str) or rating not in RATINGS:
            raise ValueError(
                f"{location}: invalid or missing rating for {relative_path}: {rating!r}"
            )

        previous = merged_by_path.get(relative_path)
        if previous is None:
            merged_by_path[relative_path] = sourced
        elif previous.row == sourced.row:
            duplicate_identical += 1
        else:
            raise ValueError(
                "conflicting model results for "
                f"{relative_path}: {previous.source}:{previous.line} and {location}"
            )

    missing = [item["relative_path"] for item in eligible if item["relative_path"] not in merged_by_path]
    if require_complete and orientation != "all" and any(
        available(item) and not item.get("orientation") for item in inventory
    ):
        raise ValueError("Unknown orientation. Verify display dimensions or merge all orientations.")
    if require_complete and missing:
        preview = ", ".join(missing[:5])
        suffix = "" if len(missing) <= 5 else f" ... and {len(missing) - 5} more"
        raise ValueError(
            f"incomplete model analysis: missing {len(missing)} eligible {orientation} item(s): "
            f"{preview}{suffix}"
        )

    ordered_rows = [
        merged_by_path[item["relative_path"]].row
        for item in inventory
        if item["relative_path"] in merged_by_path
    ]
    rating_counts = Counter(row["rating"] for row in ordered_rows)
    summary = {
        "input_rows": len(sourced_rows),
        "output_rows": len(ordered_rows),
        "eligible_items": len(eligible_paths),
        "missing_items": len(missing),
        "duplicate_identical_rows": duplicate_identical,
        "excluded_other_orientation": excluded_orientation,
        "unknown_orientation": unknown_orientation,
        "excluded_not_decodable": excluded_not_decodable,
        "excluded_restricted": excluded_restricted,
        "rating_counts": dict(sorted(rating_counts.items())),
    }
    return ordered_rows, summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge model-analysis JSONL files in inventory order"
    )
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--orientation",
        choices=("landscape", "portrait", "square", "all"),
        default="all",
        help="Keep every orientation by default; restrict only for an explicitly scoped merge",
    )
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="Fail unless every probeable inventory item of the chosen orientation is present",
    )
    parser.add_argument("inputs", type=Path, nargs="+")
    args = parser.parse_args()

    project = read_project(args.project)
    project_path = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    assert_local_output(project_path, media_root)
    output = args.output.resolve()
    input_paths = [path.resolve() for path in args.inputs]

    if output in input_paths:
        raise ValueError("output must be different from every input file")
    if not output.is_relative_to(project_path) or output.suffix != ".jsonl" or args.output.is_symlink():
        raise ValueError("Choose a project-local JSONL output")
    protected = project_path / "analysis"
    if (output in decision_files(project_path) or output.is_relative_to(protected / "decisions")
            or output in {protected / name for name in ("inventory.jsonl", "library-photos.jsonl",
                                                        "photo-inventory.jsonl", "visual-manifest.jsonl")}):
        raise ValueError("Do not overwrite project decisions or inventories")

    inventory = list(candidate_sources(project_path).values())
    if not inventory:
        raise ValueError("Empty project inventory")
    sourced_rows = read_sourced_jsonl(input_paths)
    if not sourced_rows:
        raise ValueError("Empty candidate input")
    merged, summary = merge_rows(
        inventory,
        sourced_rows,
        orientation=args.orientation,
        require_complete=args.require_complete,
    )
    write_jsonl(output, merged)
    print(json.dumps({**summary, "output": str(output)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
