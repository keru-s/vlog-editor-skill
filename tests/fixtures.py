"""Small synthetic inputs. No external footage or optional Python packages."""
import json
import subprocess
from functools import cache


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


@cache
def jpeg(color="orange", size="32x24", codec="mjpeg"):
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s={size}",
        "-frames:v", "1", "-c:v", codec, "-f", "image2pipe", "-",
    ])


def picture(path, color, size):
    path.write_bytes(jpeg(color, size, "png" if path.suffix == ".png" else "mjpeg"))
