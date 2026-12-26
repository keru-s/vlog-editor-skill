"""Register and verify local files delivered by the Sound plugin."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import wave
from decimal import Decimal
from pathlib import Path

import yaml

from common import PROJECTS

KINDS = ("music", "ambience", "sfx", "narration")


def check_file(path, *, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return False
        raise ValueError(f"Missing {path.name}") from None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"{path.name} must be a regular, unlinked file")
    return True


def asset_directory(project, asset, projects):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", asset):
        raise ValueError("Use a lowercase ASCII asset name with letters, digits, hyphens or underscores")
    root = projects.resolve(strict=True)
    trip = Path(os.path.abspath(project))
    if projects.is_symlink() or trip.parent != root or trip.resolve(strict=True) != trip:
        raise ValueError("Use a direct, unlinked travel project under projects")
    config = trip / "PROJECT.md"
    check_file(config)
    lines = config.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("PROJECT.md needs YAML frontmatter with an absolute media_root")
    data = yaml.safe_load("\n".join(lines[1:lines.index("---", 1)]))
    if not isinstance(data, dict) or not isinstance(data.get("media_root"), str):
        raise ValueError("PROJECT.md needs an absolute media_root")
    media = Path(data["media_root"]).expanduser()
    if not media.is_absolute():
        raise ValueError("PROJECT.md needs an absolute media_root")
    media = media.resolve()
    if trip.is_relative_to(media) or media.is_relative_to(trip):
        raise ValueError("Keep the local travel project separate from media_root")
    matches = []
    for base in ("assets", "edit"):
        directory = trip / base / "audio/generated" / asset
        if any(p.is_symlink() for p in (directory, *directory.parents) if p.is_relative_to(trip)):
            raise ValueError("Use an asset directory without links")
        if directory.is_dir():
            matches.append(directory)
    if len(matches) != 1:
        raise ValueError("Use a unique Sound asset name under assets/audio/generated or its legacy folder")
    return trip, matches[0]


def read_brief(path):
    raw = path.read_bytes()
    brief = json.loads(raw)
    if not isinstance(brief, dict) or brief.get("kind") not in KINDS:
        raise ValueError("brief.json kind must be music, ambience, sfx or narration")
    description = brief.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("brief.json needs a description")
    seconds = brief.get("seconds")
    if type(seconds) not in (int, float):
        raise ValueError("brief.json seconds must be numeric")
    seconds = Decimal(str(seconds))
    if not seconds.is_finite() or not Decimal("0.1") <= seconds <= 180 or seconds * 10 % 1:
        raise ValueError("brief.json seconds must be 0.1–180 in 0.1-second steps")
    return brief["kind"], float(seconds), hashlib.sha256(raw).hexdigest()


def inspect_wav(path):
    with path.open("rb") as stream:
        with wave.open(stream, "rb") as reader:
            channels, width, rate, frames, _, _ = reader.getparams()
            if min(channels, width, rate, frames) < 1:
                raise ValueError("take.wav must contain PCM audio")
            frame_bytes = channels * width
            block_frames = max(1, (1 << 20) // frame_bytes)
            for start in range(0, frames, block_frames):
                count = min(block_frames, frames - start)
                if len(reader.readframes(count)) != count * frame_bytes:
                    raise ValueError("take.wav contains truncated PCM audio")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "sha256": digest,
        "duration_seconds": frames / rate,
        "sample_rate": rate,
        "channels": channels,
        "sample_frames": frames,
        "sample_width_bytes": width,
    }


def verify_receipt(path, expected):
    if json.loads(path.read_bytes()) != expected:
        raise ValueError(f"{path.name} differs from current files. Restore the original files or use a new asset name")


def publish_receipt(path, record):
    with tempfile.TemporaryDirectory(prefix=".sound-", dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        os.link(staged, path)


def run(command, project, asset, *, projects=PROJECTS):
    if command not in ("register", "check"):
        raise ValueError("Use register or check")
    trip, directory = asset_directory(project, asset, projects)
    wav = directory / "take.wav"
    brief = directory / "brief.json"
    dat = directory / "take.dat"
    receipt = directory / "receipt.json"
    continuation = directory / "continuation.json"
    check_file(wav)
    check_file(brief)
    dat_present = check_file(dat, optional=True)
    registered = check_file(receipt, optional=True)
    continuation_registered = check_file(continuation, optional=True)
    if command == "check" and not registered:
        raise ValueError("Register this Sound asset first")
    if continuation_registered and not registered:
        raise ValueError("Restore the missing receipt.json before using the continuation record")

    kind, seconds, brief_sha256 = read_brief(brief)
    audio = inspect_wav(wav)
    record = {
        "version": 1,
        "source": "Sound",
        "kind": kind,
        "requested_seconds": seconds,
        "brief": {"path": brief.relative_to(trip).as_posix(), "sha256": brief_sha256},
        "wav": {"path": wav.relative_to(trip).as_posix(), **audio},
    }
    if registered:
        verify_receipt(receipt, record)

    dat_record = None
    dat_state = "missing"
    if dat_present:
        if dat.stat().st_size == 0:
            raise ValueError("take.dat is empty")
        dat_state = "unregistered"
        with dat.open("rb") as stream:
            dat_record = {
                "version": 1,
                "path": dat.relative_to(trip).as_posix(),
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                "wav_sha256": audio["sha256"],
            }
        if continuation_registered:
            verify_receipt(continuation, dat_record)
            dat_state = "matched"

    if command == "register":
        if not registered:
            publish_receipt(receipt, record)
        if dat_record is not None and not continuation_registered:
            publish_receipt(continuation, dat_record)
            dat_state = "matched"
    return {**record, "continuation": dat_state}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("register", "check"))
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--asset", required=True)
    args = parser.parse_args()
    try:
        result = run(args.command, args.project, args.asset)
    except (OSError, EOFError, ValueError, wave.Error, yaml.YAMLError) as error:
        parser.exit(1, f"Sound asset: {error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
