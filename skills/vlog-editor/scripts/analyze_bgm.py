#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import librosa
import numpy as np

from common import read_project, utc_now, write_json


def analyze(path: Path, section_count: int) -> dict:
    audio, sample_rate = librosa.load(path, sr=11025, mono=True)
    duration = float(librosa.get_duration(y=audio, sr=sample_rate))
    tempo_value, beat_frames = librosa.beat.beat_track(y=audio, sr=sample_rate)
    tempo = float(np.asarray(tempo_value).reshape(-1)[0])
    beat_times = librosa.frames_to_time(beat_frames, sr=sample_rate)
    chroma = librosa.feature.chroma_cqt(y=audio, sr=sample_rate)
    boundaries = librosa.segment.agglomerative(chroma, section_count)
    boundary_times = list(librosa.frames_to_time(boundaries, sr=sample_rate))
    rms = librosa.feature.rms(y=audio)[0]
    rms_times = librosa.frames_to_time(np.arange(len(rms)), sr=sample_rate)
    median_rms = float(np.median(rms[rms > 0])) if np.any(rms > 0) else 0.0
    sections = []
    for start, end in zip(boundary_times, boundary_times[1:] + [duration]):
        mask = (rms_times >= start) & (rms_times < end)
        mean = float(np.mean(rms[mask])) if np.any(mask) else 0.0
        ratio = mean / median_rms if median_rms else 0.0
        energy = "quiet" if ratio < 0.65 else "strong" if ratio > 1.15 else "medium"
        sections.append({
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "mean_rms": round(mean, 6),
            "relative_energy": round(ratio, 3),
            "energy": energy,
        })
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "analyzed_at": utc_now(),
        "source_filename": path.name,
        "sha256": digest,
        "duration_seconds": round(duration, 6),
        "sample_rate": sample_rate,
        "tempo_bpm_estimate": round(tempo, 3),
        "beat_interval_seconds": round(60.0 / tempo, 4),
        "beat_count": len(beat_times),
        "beat_times": [round(float(value), 3) for value in beat_times],
        "four_beat_markers": [round(float(value), 3) for value in beat_times[::4]],
        "estimated_sections": sections,
        "limitations": [
            "Section boundaries are computational estimates and must be checked by listening.",
            "Beat markers support rough alignment; editorial cuts do not need to land on every beat.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze a local BGM for rough edit timing")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sections", type=int, default=10)
    args = parser.parse_args()
    project = read_project(args.project)
    project_dir = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    source = args.input.resolve()
    output = args.output.resolve()
    if not source.is_file() or project_dir not in source.parents:
        raise ValueError("BGM must be an existing local file inside the project")
    if output == media_root or media_root in output.parents or project_dir not in output.parents:
        raise ValueError("BGM analysis output must stay inside the local project")
    if not 4 <= args.sections <= 20:
        raise ValueError("sections must be between 4 and 20")
    result = analyze(source, args.sections)
    write_json(output, result)
    print(json.dumps({key: result[key] for key in ("source_filename", "duration_seconds", "tempo_bpm_estimate", "beat_count", "estimated_sections")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
