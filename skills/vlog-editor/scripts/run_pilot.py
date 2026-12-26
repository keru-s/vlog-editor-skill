#!/usr/bin/env python3
"""Prepare a new library for review. Does not upload media or make selections."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import inventory
import review_windows
from common import read_jsonl, read_project, write_jsonl
from decision_exclusions import check_decision_inputs


def run(project: Path, limit: int, stills: bool = False):
    if not 20 <= limit <= 50:
        raise ValueError("Pilot limit must be between 20 and 50")
    project = Path(read_project(project)["project_dir"])
    analysis = project / "analysis"
    if not analysis.resolve().is_relative_to(project):
        raise ValueError("Expected project-local analysis directory")
    check_decision_inputs(project, [])
    requests = analysis / "pilot-windows.jsonl"
    if requests.exists() or requests.is_symlink() or (analysis / "pilot-stills.jsonl").is_symlink():
        raise ValueError("Use the existing pilot windows or prepare a new scoped request")
    if (analysis / "inventory.jsonl").exists() or (analysis / "library/catalog.sqlite3").exists():
        raise ValueError("Use the existing inventory and select a bounded batch")
    report = {"inventory": inventory.run(project, limit)}
    rows = read_jsonl(analysis / "inventory.jsonl")
    windows, missing = [], []
    for row in rows:
        if row.get("probe_status") != "ok" or not row.get("duration") or row["duration"] <= 0:
            missing.append(row["relative_path"])
            continue
        # Distribute a bounded overview over a long source instead of requesting all its audio.
        duration = row["duration"]
        spans = [(0, duration)] if duration <= 30 else [
            (0, 6), (duration/2-3, duration/2+3), (duration-6, duration)]
        for start, end in spans:
            windows.append({"relative_path": row["relative_path"], "source_fingerprint": row["fingerprint"],
                            "start": start, "end": end, "question": "Identify action, reaction and useful sound",
                            "transfer": "local"})
    report["unresolved_sources"] = missing
    if windows:
        with requests.open("x", encoding="utf-8") as out:
            for window in windows:
                print(json.dumps(window, ensure_ascii=False), file=out)
        checked = review_windows.run(project, requests, [], first_round=True)
        report["review"] = {"requests": str(requests.relative_to(project)), "windows": len(checked["windows"]),
                            "status": "planned_not_reviewed"}
    if stills and windows:
        import model_manifest
        import prescreen
        import visual_inputs
        selection = analysis / "pilot-stills.jsonl"
        write_jsonl(selection, ({"relative_path": row["relative_path"], "fingerprint": row["fingerprint"]}
                                for row in rows if row["relative_path"] not in missing))
        report["prescreen"] = prescreen.run(project, selection)
        report["visual_inputs"] = visual_inputs.run(project, selection)
        report["model_manifest"] = model_manifest.run(project, project / report["visual_inputs"]["visual_manifest"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--stills", action="store_true", help="Also prepare the offline contact-sheet branch")
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.limit, args.stills), ensure_ascii=False, indent=2))
