"""Read-only finishing helpers. Timeline ranges are half-open record frames."""
import argparse
from fractions import Fraction
import json
import re
import subprocess
from pathlib import Path

from edit_tools import index, probe, read


def rate(value):
    ntsc = {"23.976": "24000/1001", "29.97": "30000/1001", "59.94": "60000/1001"}
    fps = Fraction(ntsc.get(str(value), str(value)))
    if fps <= 0:
        raise ValueError("Expected a positive frame rate")
    return fps


def transition(snapshot, left, right, duration, tail, head):
    clips = index(snapshot)
    a, b = clips[left], clips[right]
    if (a["kind"] != "video" or b["kind"] != "video" or a["track"] != b["track"]
            or a["end"] != b["start"] or not a["start"] < a["end"] < b["end"]):
        raise ValueError("Expected two adjacent picture clips on one track")
    if duration < 2 or duration % 2 or min(tail, head) < 0:
        raise ValueError("Use a positive even duration and verified nonnegative handles")
    half = duration // 2
    if min(tail, head, a["end"] - a["start"], b["end"] - b["start"]) < half:
        raise ValueError("Insufficient handles or visible duration. Shorten or keep a cut.")
    return {"timeline_id": snapshot["timeline_id"], "left": left, "right": right,
            "range": [a["end"] - half, a["end"] + half], "handle_frames_per_side": half}


def stamp(ms):
    h, rest = divmod(ms, 3600000)
    m, rest = divmod(rest, 60000)
    s, ms = divmod(rest, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def subtitles(snapshot, rows):
    """Map reviewed phrases through a verified constant-speed audio edit."""
    clips = index(snapshot)
    fps = rate(snapshot["fps"])
    cues = []
    for row in rows:
        clip = clips[row["id"]]
        if clip["kind"] != "audio" or row["mapping"] != "linear":
            raise ValueError("Expected a verified forward linear audio segment")
        source_in, source_out = (Fraction(str(row[k])) for k in ("in_s", "out_s"))
        offset = clip["start"] - snapshot["start"]
        length = clip["end"] - clip["start"]
        if not (0 <= source_in < source_out and offset >= 0 and length > 0 and clip["end"] <= snapshot["end"]):
            raise ValueError("Invalid source or record interval")
        for phrase in row["phrases"]:
            start, end = (Fraction(str(phrase[k])) for k in ("start", "end"))
            if end <= start or start < 0:
                raise ValueError("Invalid phrase bounds")
            if start >= source_out or end <= source_in:
                continue
            if start < source_in or end > source_out:
                raise ValueError(f"Recheck wording at audio cut on {row['id']}")
            text = phrase["text"].strip().replace("\r\n", "\n")
            if not text or len(text.splitlines()) > 2 or "\r" in text:
                raise ValueError("Use one or two nonempty lines")
            a, b = [round(1000 * (offset + length * (t-source_in)/(source_out-source_in)) / fps)
                    for t in (start, end)]
            cues.append((a, b, text))
    if not cues:
        raise ValueError("No surviving captions")
    out = []
    last = 0
    for i, (a, b, text) in enumerate(sorted(cues), 1):
        if a < last or b <= a:
            raise ValueError("Review overlapping or empty subtitles")
        out.append(f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n")
        last = b
    return "\n".join(out)


def color_route(stream):
    side = json.dumps(stream.get("side_data_list", [])).lower()
    if "dovi" in side or "dolby vision" in side:
        return "dolby-vision-review"
    if stream.get("color_transfer") in ("smpte2084", "arib-std-b67") or "mastering display" in side or "content light" in side:
        return "hdr-review"
    if (all(stream.get(k) == "bt709" for k in ("color_space", "color_transfer", "color_primaries"))
            and stream.get("color_range") in ("tv", "pc")):
        return "rec709-check-levels"
    return "confirm-input"


def color_sample(media, second):
    if not 0 <= second < float("inf"):
        raise ValueError("Invalid sample time")
    data = probe(media)
    streams = [s for s in data["streams"] if s["codec_type"] == "video"
               and not s.get("disposition", {}).get("attached_pic")]
    if len(streams) != 1:
        raise ValueError("Need one unambiguous picture stream")
    s = streams[0]
    result = {"route": color_route(s), "stream": s, "requested_s": second,
              "ffprobe": data["ffprobe_version"]}
    if result["route"] == "rec709-check-levels":
        # One frame only. No implicit RGB conversion or automatic creative grade.
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(second), "-i", str(Path(media).resolve()),
               "-map", f"0:{s['index']}", "-vf", "trim=end_frame=1,signalstats,metadata=print:file=-",
               "-frames:v", "1", "-f", "null", "-"]
        raw = subprocess.check_output(cmd, text=True, timeout=60)
        stats = {key: float(value) for key, value in re.findall(
            r"lavfi.signalstats\.(YMIN|YLOW|YAVG|YHIGH|YMAX|SATAVG)=([0-9.]+)", raw)}
        if len(stats) != 6:
            raise ValueError("No complete frame at requested time")
        result["sample_code_values"] = stats
        result["ffmpeg"] = subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    t = sub.add_parser("dissolve")
    for field in ("snapshot", "left", "right"):
        t.add_argument(field)
    for field in ("duration", "tail", "head"):
        t.add_argument("--" + field, required=True, type=int)
    c = sub.add_parser("srt")
    c.add_argument("snapshot")
    c.add_argument("rows")
    g = sub.add_parser("color")
    g.add_argument("media")
    g.add_argument("--at", required=True, type=float)
    a = parser.parse_args()
    if a.action == "srt":
        print(subtitles(read(a.snapshot), read(a.rows)), end="")
        return
    if a.action == "dissolve":
        result = transition(read(a.snapshot), a.left, a.right, a.duration, a.tail, a.head)
    else:
        result = color_sample(a.media, a.at)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
