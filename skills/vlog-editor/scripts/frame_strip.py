"""Inspect exact frames of a prepared Rec.709 project clip at phone width."""

import argparse
import json
import os
import subprocess
from pathlib import Path

from check_export import LOCAL_MOV, local_export
from common import PROJECTS, has_symlink
from live_collage import inspect_source
from PIL import Image, ImageDraw, ImageFont


def thumbnails(path, info, frames):
    # Select by decoded picture number, before any rate conversion or scaling.
    w, h = info["size"]
    scale = min(360 / w, 800 / h)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    select = "+".join(f"eq(n,{i})" for i in frames)
    vf = (
        f"select='{select}',scale={size[0]}:{size[1]}:flags=lanczos:"
        f"in_color_matrix=bt709:in_range={info['source_color_range']}:out_range=pc"
    )
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", *LOCAL_MOV, "-i", path,
        "-map", f"0:{info['stream_index']}", "-an", "-sn", "-dn", "-vf", vf,
        "-frames:v", str(len(frames)), "-fps_mode", "passthrough",
        "-pix_fmt", "rgba", "-f", "rawvideo", "-",
    ])
    stride = size[0] * size[1] * 4
    if len(raw) != len(frames) * stride:
        raise ValueError(f"Clip does not reach frame {frames[-1]}")
    # Share the decoded pixels with Pillow while composing a multi-row sheet.
    pixels = memoryview(raw)
    return [Image.frombuffer("RGBA", size, pixels[i:i + stride], "raw", "RGBA", 0, 1)
            for i in range(0, len(raw), stride)]


def strip(images, frames, grid):
    width, height = images[0].size
    left, header = (26, 18) if grid else (0, 0)
    step = left + width + 6
    columns = min(7, len(frames))
    rows = (len(frames) + columns - 1) // columns
    row_height = header + height + 24
    out = Image.new("RGB", (step * columns - 6, row_height * rows), "#191b1f")
    draw = ImageDraw.Draw(out, "RGBA")
    font = ImageFont.load_default(size=14)
    for i, (image, frame) in enumerate(zip(images, frames, strict=True)):
        line, column = divmod(i, columns)
        x = column * step + left
        top = line * row_height + header
        low, high = image.getchannel("A").getextrema()
        label = f"#{frame}"
        if low < 255:
            label += f"    alpha {low}-{high}"
            for row in range(0, height, 12):
                for col in range(0, width, 12):
                    color = "#bbb" if (row + col) % 24 else "#777"
                    right, bottom = min(width, col + 12), min(height, row + 12)
                    draw.rectangle((x + col, top + row, x + right - 1, top + bottom - 1), color)
        out.paste(image, (x, top), image)
        draw.text((x, top + height + 5), label, font=font)
        if grid:
            for k in range(1, 10):
                u, v = x + round(width * k / 10), top + round(height * k / 10)
                for delta, shade in enumerate([(0, 0, 0, 90), (255, 255, 255, 110)]):
                    draw.line((u + delta, top, u + delta, top + height - 1), shade)
                    draw.line((x, v + delta, x + width - 1, v + delta), shade)
                if k % 2 == 0:
                    draw.text((u, top - 10), str(k / 10), anchor="mm")
                    draw.text((x - 14, v), str(k / 10), anchor="mm")
    return out


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("file", help="Project-relative MOV or MP4 excerpt")
    parser.add_argument("--frames", type=int, nargs="+", required=True, help="Zero-based decoded frames")
    parser.add_argument("--out", type=Path, required=True, help="New project-relative PNG")
    parser.add_argument("--grid", action="store_true", help="Mark tenths of displayed width and height")
    args = parser.parse_args(argv)
    if "FFREPORT" in os.environ:
        parser.error("Unset FFREPORT before reading project video")
    frames = args.frames
    if frames[0] < 0 or frames != sorted(set(frames)):
        parser.error("Use increasing, nonnegative frame numbers")
    try:
        path = local_export(args.project, args.file, projects)
        project = args.project.absolute()
        dest = project / args.out
        if (args.out.is_absolute() or ".." in args.out.parts or dest.suffix.lower() != ".png"
                or has_symlink(dest) or dest.exists()):
            raise ValueError("Choose a new, unlinked project-relative PNG")
        info = inspect_source(path, project)
        sheet = strip(thumbnails(path, info, frames), frames, args.grid)
        with dest.open("xb") as output:
            sheet.save(output, "PNG")
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"path": args.out.as_posix(), "frames": frames, "size": info["size"],
                      "grid": args.grid, "assumed_square_pixels": info["assumed_square_pixels"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
