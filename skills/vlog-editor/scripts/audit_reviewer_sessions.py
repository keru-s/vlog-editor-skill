#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any


# Recognize historical logs when no current assignment is specified.
LEGACY_REVIEWER_ROLES = {"footage_reviewer", "edit_risk_reviewer", "resolve_risk_reviewer"}
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
COMPUTER_USE_TOOL = re.compile(r"(?:^|[._])(?:cua_repl|computer_use|browser_use|browser|playwright)(?:$|[._])")
CODE_TOOL = re.compile(r"(?:^|[._])(?:exec|exec_command|run_script|js)$")
WRAPPED_TOOL = re.compile(r"\btools(?:\.([\w.]+)|\[['\"]([\w.]+)['\"]\])\s*\(")
# Match command positions, including shell commands embedded in quoted tool input.
COMMAND_START = r"(?:^|[\n;|&`]\s*|\bcmd['\"]?\s*:\s*['\"`])(?:uv\s+run\s+|command\s+)?"
GUI_OPEN = re.compile(COMMAND_START + r"(?:open|xdg-open|start)\s+", re.MULTILINE)
PLAYER_COMMAND = re.compile(
    COMMAND_START + r"['\"]?(?:[^\s'\"]*/)?(?:iina(?:-cli)?|vlc|ffplay|mpv)(?=\s|['\"]|$)",
    re.MULTILINE,
)
PLAYER_APP = re.compile(
    r"(?:\b(?:open\s+-a|tell\s+application)\s+['\"]?)"
    r"(?:iina|quicktime(?: player)?|vlc|media player|(?:davinci )?resolve)\b"
)
GUI_CALL = re.compile(
    r"\b(?:cua\.[\w.]+|pyautogui\.[\w.]+|cv2\.imshow)\s*\("
)
EDITROOM_COMMAND = re.compile(
    r"\b(?:editroom\.py['\"]?|vlog_editroom_current)\s+[^\n]*\b(?:run|open|new|status|probe)\b"
    r"|\beditroom['\"]?\s+--(?:open|mcp)\b|\beditroom_mcp\.client\s*\("
)
RESOLVE_PLAYBACK = re.compile(r"\.(?:setcurrenttimecode|startplayback|play)\s*\(")


def load_json(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def session_role(records: list[dict[str, Any]]) -> str | None:
    for record in records:
        if record.get("type") != "session_meta":
            continue
        role = record.get("payload", {}).get("agent_role")
        if role:
            return str(role)
    return None


def call_arguments(payload: dict[str, Any]) -> str:
    arguments = payload.get("input", payload.get("arguments", ""))
    if isinstance(arguments, str):
        # Function calls store JSON arguments in a string. Custom tool input may be raw code.
        arguments = load_json(arguments) or arguments
    return "\n".join(argument_strings(arguments)).lower()


def argument_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from argument_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from argument_strings(item)


def call_violations(payload: dict[str, Any]) -> list[str]:
    tool = f"{payload.get('namespace', '')}.{payload.get('name', '')}".lower().strip(".")
    arguments = call_arguments(payload)
    code = arguments if CODE_TOOL.search(tool) else ""
    nested_tools = [a or b for a, b in WRAPPED_TOOL.findall(code)]
    tools = [tool, *nested_tools]
    uses_computer = any(COMPUTER_USE_TOOL.search(name) for name in tools) or GUI_CALL.search(code)
    has_video_path = any(suffix in arguments for suffix in VIDEO_SUFFIXES)
    gui_open = GUI_OPEN.search(code)
    opens_video = has_video_path and (gui_open or tool.rsplit(".", 1)[-1] in {"open", "open_in_codex"})
    resolve_playback = any("davinci_resolve" in name for name in tools) and RESOLVE_PLAYBACK.search(code)
    invokes_player = PLAYER_COMMAND.search(code) or PLAYER_APP.search(code) or resolve_playback
    reasons = []
    if uses_computer or (gui_open and not has_video_path):
        reasons.append("computer_use")
    if opens_video:
        reasons.append("playable_video")
    if any("editroom" in name for name in tools) or EDITROOM_COMMAND.search(code):
        reasons.append("editor_access")
    if invokes_player:
        reasons.append("media_player")
    return reasons


def audit(path: Path, *, require_reviewer: bool = False, reviewer_role: str | None = None) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        errors.append(f"Cannot read session log: {exc}")
        lines = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        record = load_json(line)
        if record is None or not isinstance(record.get("payload"), dict):
            errors.append(f"Invalid session record at line {number}")
        else:
            records.append(record)

    role = session_role(records)
    reviewer_session = (role in LEGACY_REVIEWER_ROLES if reviewer_role is None
                        else bool(reviewer_role.strip()) and role == reviewer_role)
    violations: list[dict[str, Any]] = []
    has_review_record = False
    if not records:
        errors.append("Session log contains no records")
    if (require_reviewer or reviewer_role is not None) and not reviewer_session:
        errors.append("Session log does not identify a reviewer role")
    if reviewer_session:
        for record in records:
            if record.get("type") != "response_item":
                continue
            payload = record["payload"]
            if payload.get("type") == "message" and payload.get("role") == "assistant" and payload.get("content"):
                has_review_record = True
            if payload.get("type") not in {"function_call", "custom_tool_call"}:
                continue
            if not payload.get("name"):
                errors.append("Session log contains a tool call without a name")
                continue
            has_review_record = True
            reasons = call_violations(payload)
            if reasons:
                violations.append({
                    "ordinal": record.get("ordinal"),
                    "tool": f"{payload.get('namespace', '')}.{payload.get('name', '')}".strip("."),
                    "reasons": reasons,
                })
        if not has_review_record:
            errors.append("Reviewer session contains no assistant response or tool call")
    return {
        "path": str(path),
        "agent_role": role,
        "reviewer_session": reviewer_session,
        "passed": not violations and not errors,
        "violations": violations,
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reject reviewer GUI/Computer Use playback; bounded local video processing is allowed")
    parser.add_argument("sessions", nargs="+", type=Path)
    parser.add_argument("--reviewer-role", help="Expected agent_role from the read-only review assignment")
    args = parser.parse_args()
    results = [audit(path, require_reviewer=True, reviewer_role=args.reviewer_role) for path in args.sessions]
    output = {"passed": all(result["passed"] for result in results), "sessions": results}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if not output["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
