"""Locate speech in approved source windows with an offline Whisper model."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import wave
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from clarify import default_recording
from common import (
    assert_local_output,
    read_jsonl,
    read_project,
    utc_now,
    write_json,
    write_jsonl,
)
from decision_exclusions import decision_files
from library_ids import current
from motion_photo import materialize_motion
from review_windows import run as preflight


def requests(project, paths_file):
    analysis = project / "analysis"

    def records(path):
        if not path.resolve().is_relative_to(project):
            raise ValueError("Expected project-local records")
        return read_jsonl(path)

    if not paths_file.resolve(strict=True).is_relative_to(project) or not paths_file.is_file():
        raise ValueError("Use a project-local TSV")
    fingerprints = {item["relative_path"]: item["fingerprint"] for item in records(analysis / "inventory.jsonl")}
    for photo in records(analysis / "library-photos.jsonl"):
        if motion := photo.get("motion"):
            fingerprints[motion["relative_path"]] = motion["fingerprint"]
    batch = []
    for line in paths_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) != 3 or fields[0] not in fingerprints:
            raise ValueError("Expected inventory relative path, start and end in source seconds, separated by tabs")
        rel, start, end = fields
        batch.append({"relative_path": rel, "source_fingerprint": fingerprints[rel],
                      "start": float(start), "end": float(end), "question": "定位对白", "audio_only": True})
    if not 1 <= len(batch) <= 12:
        raise ValueError("Audio review requires between 1 and 12 windows")
    return batch


def extract(source, window, clip):
    index = default_recording(source)
    if index is None:
        raise ValueError("Recheck the expected audio stream")
    start = window["start"]
    length = window["end"] - start
    # Preserve initial silence on delayed tracks so excerpt seconds map to source seconds.
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-n", "-ss", f"{start:.6f}", "-i", str(source),
        "-map", f"0:{index}", "-map_metadata", "-1", "-map_chapters", "-1", "-t", f"{length:.6f}",
        "-af", f"atrim=start=0:end={length:.6f},aresample=16000:async=1:first_pts=0",
        "-ac", "1", "-c:a", "pcm_s16le", str(clip),
    ], check=True)
    with wave.open(str(clip)) as wav:
        if not wav.getnframes():
            raise ValueError("No audio in the requested window")
    return index


def recognize(model, clip, window, index):
    start, end = window["start"], window["end"]
    segments, info = model.transcribe(str(clip), beam_size=3, vad_filter=True)
    rows = []
    for segment in segments:
        a = max(start, round(start + segment.start, 3))
        b = min(end, round(start + segment.end, 3))
        if segment.text.strip() and a < b:
            rows.append({"start": a, "end": b, "text": segment.text.strip()})
    return {
        "relative_path": window["relative_path"],
        "source_fingerprint": window["source_fingerprint"],
        "source_audio_stream_index": index,
        "review_start": start,
        "review_end": end,
        "language": info.language,
        "language_probability": round(info.language_probability, 4),
        "segments": rows,
    }


def local_model(name):
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model

    path = Path(name)
    if not path.is_dir():
        path = Path(download_model(name, local_files_only=True))
    # Without a tokenizer, faster-whisper can fall back to a remote pretrained one.
    if not (path / "tokenizer.json").is_file():
        raise ValueError("Expected a locally available model including tokenizer.json")
    return WhisperModel(str(path), device="cpu", compute_type="int8", local_files_only=True)


def run(project, paths_file, output, model="base"):
    config = read_project(project)
    project, root = Path(config["project_dir"]), Path(config["media_root"])
    assert_local_output(project, root)
    output = Path(output)
    if not output.resolve().is_relative_to(project):
        raise ValueError("Expected a new output inside the project")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output = output.resolve()
    history = sorted(decision_files(project))
    with TemporaryDirectory(dir=project, prefix=".transcribe-") as folder:
        work = Path(folder)
        request = work / "requests.jsonl"
        write_jsonl(request, requests(project, paths_file))
        checked = preflight(project, request, history, first_round=not history)
        engine = local_model(model)
        items = []
        for window in checked["windows"]:
            motion = window.get("motion")
            src = {"kind": "motion" if motion else "video", "rel": window["relative_path"],
                   "fingerprint": window["source_fingerprint"]}
            if not current(root, src, motion):
                raise ValueError("Source changed before extraction")
            source = (materialize_motion(project, root, motion) if motion else nullcontext(root / src["rel"]))
            clip = work / "excerpt.wav"
            with source as original:
                index = extract(original, window, clip)
            if not current(root, src, motion):
                raise ValueError("Source changed during extraction")
            items.append(recognize(engine, clip, window, index))
            clip.unlink()
        result = {"generated_at": utc_now(), "model": model, "items": items}
        staged = work / "result.json"
        write_json(staged, result)
        output.parent.mkdir(parents=True, exist_ok=True)
        os.link(staged, output)
    return {"output": str(output), "items": len(items)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--paths-file", required=True, type=Path,
                        help="Project TSV: relative path, start seconds, end seconds (1–12 rows)")
    parser.add_argument("--output", required=True, type=Path, help="New project-local JSON")
    parser.add_argument("--model", default="base", help="Locally cached model name or local model directory")
    print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))


if __name__ == "__main__":
    main()
