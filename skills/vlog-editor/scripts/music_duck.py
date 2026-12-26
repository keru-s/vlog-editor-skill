"""Render smooth, local BGM attenuation around editor-confirmed events."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
import wave
from pathlib import Path

import numpy as np
import yaml

from common import PROJECTS

BLOCK_FRAMES = 65536
DEFAULTS = {"depth_db": 6.0, "attack": 0.12, "release": 0.35}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_paths(source, output, plan, projects):
    root = projects.resolve(strict=True)
    dest = output.parent.resolve(strict=True) / output.name
    if (
        projects.is_symlink()
        or not dest.is_relative_to(root)
        or len(dest.relative_to(root).parts) < 2
        or dest.suffix.lower() != ".wav"
    ):
        raise ValueError("Use a WAV output inside the travel project")
    trip = root / dest.relative_to(root).parts[0]
    config = (trip / "PROJECT.md").read_text(encoding="utf-8").split("---", 2)
    media = Path(yaml.safe_load(config[1])["media_root"]).expanduser()
    if not media.is_absolute():
        raise ValueError("Invalid media_root")
    media = media.resolve()
    src = source.resolve(strict=True)
    cue = plan.resolve(strict=True)
    receipt = dest.with_suffix(".wav.render.json")
    for path in (src, cue, dest, receipt):
        if not path.is_relative_to(trip) or path.is_relative_to(media):
            raise ValueError("Keep the prepared music, plan and output inside the same local project")
    if src.suffix.lower() != ".wav" or cue.suffix.lower() != ".json":
        raise ValueError("Supply a prepared PCM WAV and a JSON cue plan")
    if src == dest or cue in (dest, receipt):
        raise ValueError("Output and receipt must be separate from both inputs")
    if not src.is_file() or not cue.is_file():
        raise ValueError("Supply regular input files")
    if dest.is_symlink() or receipt.is_symlink():
        raise ValueError("Refusing a linked output or receipt")
    return src, dest, cue, receipt, trip


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Cue numbers must be finite")
    return float(value)


def read_events(path, duration):
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or set(plan) != {"events"} or not isinstance(plan["events"], list):
        raise ValueError("Expected a JSON object containing an events list")
    events = []
    for row in plan["events"]:
        if (
            not isinstance(row, dict)
            or not {"start", "end"} <= row.keys()
            or row.keys() - {"start", "end", *DEFAULTS}
        ):
            raise ValueError("Cue fields are start, end, depth_db, attack, release")
        event = {key: number(value) for key, value in (DEFAULTS | row).items()}
        if not 0 <= event["start"] < event["end"] <= duration:
            raise ValueError("Cue start/end must fit within the prepared BGM duration")
        if event["depth_db"] < 0 or event["attack"] <= 0 or event["release"] <= 0:
            raise ValueError("Use nonnegative attenuation and positive attack/release times")
        events.append(event)
    return events


def gain_at(times, events):
    """Evaluate gain per sample. The deepest active attenuation wins."""
    attenuation = np.zeros_like(times)
    for event in events:
        if (
            event["start"] - event["attack"] >= times[-1]
            or event["end"] + event["release"] <= times[0]
        ):
            continue
        with np.errstate(over="ignore"):
            attack = np.clip(1 + (times - event["start"]) / event["attack"], 0, 1)
            release = np.clip(1 + (event["end"] - times) / event["release"], 0, 1)
        phase = np.minimum(attack, release)
        smooth = phase * phase * (3 - 2 * phase)
        np.maximum(attenuation, smooth * event["depth_db"], out=attenuation)
    return np.power(10, -attenuation / 20)


def attenuate(raw, width, channels, gain):
    if np.all(gain == 1):
        return raw
    if width == 1:
        samples = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
    elif width == 3:
        lanes = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        samples = lanes[:, 0] | (lanes[:, 1] << 8) | (lanes[:, 2] << 16)
        samples -= (samples & 0x800000) << 1
    else:
        samples = np.frombuffer(raw, dtype=f"<i{width}")
    values = np.rint(samples.reshape(-1, channels) * gain[:, None])
    if width == 1:
        return (values + 128).astype(np.uint8).tobytes()
    if width == 3:
        return values.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    return values.astype(f"<i{width}").tobytes()


def render(reader, staged, events):
    channels, width, rate, total, _, _ = reader.getparams()
    with wave.open(str(staged), "wb") as writer:
        writer.setparams(reader.getparams())
        for first in range(0, total, BLOCK_FRAMES):
            count = min(BLOCK_FRAMES, total - first)
            raw = reader.readframes(count)
            if len(raw) != count * channels * width:
                raise ValueError("Truncated input WAV")
            times = np.arange(first, first + count, dtype=np.float64) / rate
            writer.writeframesraw(attenuate(raw, width, channels, gain_at(times, events)))
    with wave.open(str(staged), "rb") as output:
        if output.getparams() != reader.getparams():
            raise ValueError("Rendered PCM metadata changed")


def run(source, output, plan, *, reuse=False, projects=PROJECTS):
    source, dest, plan, receipt, trip = checked_paths(source, output, plan, projects)
    inputs = {"source_sha256": digest(source), "plan_sha256": digest(plan)}
    with wave.open(str(source), "rb") as reader:
        channels, width, rate, count, compression, _ = reader.getparams()
        if compression != "NONE" or width not in (1, 2, 3, 4) or min(channels, rate, count) < 1:
            raise ValueError("Supply a nonempty integer PCM WAV")
        duration = count / rate
        events = read_events(plan, duration)
        contract = {
            **inputs,
            "code_sha256": digest(Path(__file__)),
            "numpy_version": np.__version__,
            "source": source.relative_to(trip).as_posix(),
            "cue_plan": plan.relative_to(trip).as_posix(),
            "output": dest.relative_to(trip).as_posix(),
            "events": events,
            "sample_rate": rate,
            "channels": channels,
            "sample_width": width,
            "sample_frames": count,
            "duration": duration,
        }
        if dest.exists() or receipt.exists():
            if not reuse or not dest.is_file() or not receipt.is_file():
                raise ValueError("Preserve existing renders and receipts; use a fresh output path")
            if json.loads(receipt.read_text(encoding="utf-8")) != {
                **contract,
                "output_sha256": digest(dest),
            }:
                raise ValueError("Inputs, configuration or output changed. Choose a fresh output path.")
            return {**contract, "output_sha256": digest(dest), "reused": True}

        with tempfile.TemporaryDirectory(prefix=".music-duck-", dir=dest.parent) as temp:
            staged = Path(temp) / "music.wav"
            render(reader, staged, events)
            if digest(source) != inputs["source_sha256"] or digest(plan) != inputs["plan_sha256"]:
                raise ValueError("Inputs changed during rendering")
            result = {**contract, "output_sha256": digest(staged)}
            staged_receipt = Path(temp) / "receipt.json"
            staged_receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.link(staged, dest)
            try:
                os.link(staged_receipt, receipt)
            except OSError:
                if dest.exists() and dest.samefile(staged):
                    dest.unlink()
                raise
    return {**result, "reused": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Project-local prepared integer PCM WAV")
    parser.add_argument("output", type=Path, help="Fresh project-local WAV")
    parser.add_argument("plan", type=Path, help="JSON cue plan; seconds relative to source time zero")
    parser.add_argument("--reuse", action="store_true", help="Reuse matching verified output and receipt")
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.output, args.plan, reuse=args.reuse), ensure_ascii=False))
