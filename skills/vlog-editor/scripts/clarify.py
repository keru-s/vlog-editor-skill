"""Show just the evidence for one factual question. No selection, decision or export."""
import argparse
from contextlib import nullcontext
from html import escape
import json
from pathlib import Path
import subprocess

from build_review_package import is_hdr_source
from common import assert_local_output, read_project
from motion_photo import materialize_motion
from review_page import TEMPLATES, fill_template
from review_windows import run


def default_recording(source):
    """Return one absolute stream index, preferring a marked default over file order."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index:stream_disposition=default", "-of", "json", str(source)],
        check=True, capture_output=True, text=True,
    )
    streams = json.loads(result.stdout)["streams"]
    if not streams:
        return None
    return next((s["index"] for s in streams if s["disposition"]["default"]), streams[0]["index"])


def excerpt(source, output, window):
    modes = window["modalities"]
    start, end = window["start"], window["end"]
    duration = end - start
    command = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-ss", f"{start:.6f}", "-i", str(source),
               "-map_metadata", "-1", "-map_chapters", "-1", "-t", f"{duration:.6f}"]
    if "frames" in modes:
        filters = ["scale=w='min(1280,iw)':h=-2:flags=lanczos", "format=yuv420p"]
        if is_hdr_source(source):
            filters.insert(0, "colorspace=iall=bt2020:all=bt709:format=yuv420p")
        command += ["-map", "0:V:0", "-vf", ",".join(filters),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-movflags", "+faststart"]
    if "audio" in modes:
        stream = default_recording(source)
        if stream is None:
            if window["audio_track"] is True:
                raise ValueError("Recheck the expected audio track")
            window["modalities"] = ["frames"]
        else:
            window["source_audio_stream_index"] = stream
            command += ["-map", f"0:{stream}"]
            command += ["-c:a", "pcm_s16le"] if modes == ["audio"] else ["-c:a", "aac", "-b:a", "96k"]
    subprocess.run([*command, str(output)], check=True)


def render(question, windows):
    cards = []
    for i, window in enumerate(windows, 1):
        if window.get("modalities") == ["audio"]:
            player = (f'<div class="body"><audio controls preload="metadata" style="width:100%" '
                      f'src="{i}.wav"></audio></div>')
        else:
            player = (f'<div class="video-wrap"><video controls playsinline preload="metadata" '
                      f'src="{i}.mp4"></video></div>')
        cards.append(f'<article class="card">{player}'
                     f'<div class="body">片段 {i} · {window["start"]:g}–{window["end"]:g} 秒</div></article>')
    return fill_template("clarification.html", {
        "QUESTION": escape(question), "CARDS": "".join(cards),
        "REVIEW_CSS": (TEMPLATES / "review.css").read_text(encoding="utf-8")})


def build(project, requests, output, decisions, first_round):
    config = read_project(project)
    root = Path(config["media_root"])
    project = Path(config["project_dir"])
    output = output.resolve()
    if not output.is_relative_to(project):
        raise ValueError("Expected a fresh directory inside the project")
    assert_local_output(output, root)
    checked = run(project, requests, decisions, first_round=first_round)
    windows = checked["windows"]
    questions = {w["question"].strip() for w in windows}
    if len(questions) != 1:
        raise ValueError("Use only the excerpts for a single question")
    question = questions.pop()
    output.mkdir(parents=True, exist_ok=False)
    for i, w in enumerate(windows, 1):
        origin = (materialize_motion(project, root, w["motion"]) if "motion" in w
                  else nullcontext(root / w["relative_path"]))
        with origin as source:
            suffix = ".wav" if w["modalities"] == ["audio"] else ".mp4"
            excerpt(source, output / f"{i}{suffix}", w)
    (output / "windows.json").write_text(json.dumps(checked, ensure_ascii=False, indent=2), encoding="utf-8")
    page = output / "index.html"
    page.write_text(render(question, windows), encoding="utf-8")
    return page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    history = parser.add_mutually_exclusive_group(required=True)
    history.add_argument("--first-round", action="store_true")
    history.add_argument("--decisions", nargs="+", type=Path, default=[])
    print(build(**vars(parser.parse_args())))
