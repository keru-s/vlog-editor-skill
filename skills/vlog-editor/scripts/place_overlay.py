"""Render the bundled location caption offline as a transparent ProRes 4444 overlay."""

import argparse
import json
import re
import subprocess
from fractions import Fraction
from html import escape
from pathlib import Path

import yaml

import local_motion
from check_export import PROJECTS, project_file, project_root
from edit_tools import has_symlink
from render_reuse import render_once

TEMPLATE = Path(__file__).resolve().parents[1] / "assets/place/index.html"
CORNERS = ("top-right", "bottom-left")


def _replace_once(source, pattern, replacement):
    result, count = re.subn(pattern, replacement, source, flags=re.DOTALL)
    if count != 1:
        raise ValueError(f"Expected one location template placeholder: {pattern}")
    return result


def composition(source, settings):
    width, height = settings["size"]
    rate = Fraction(settings["fps"])
    attributes = {
        "width": width,
        "height": height,
        "fps": str(float(rate)),
        "duration": str(float(settings["frames"] / rate)),
        "corner": settings["corner"],
    }

    def configure_root(match):
        root = match.group()
        for name, value in attributes.items():
            root = _replace_once(
                root, rf'\bdata-{name}="[^"]*"', f'data-{name}="{value}"'
            )
        return root

    source = _replace_once(source, r'<div\b(?=[^>]*\bid="root")[^>]*>', configure_root)
    for name in ("title", "detail"):
        content = escape(settings[name])
        replacement = f'<span id="{name}">{content}</span>'
        source = _replace_once(
            source,
            rf'<span id="{name}">.*?</span>',
            lambda _, replacement=replacement: replacement,
        )
    return source


def checked_output(output, projects, *, reuse):
    dest = output.absolute()
    inside = dest.relative_to(projects.resolve(strict=True))
    if len(inside.parts) < 2 or ".." in inside.parts or dest.suffix != ".mov":
        raise ValueError("Use a local MOV under a project")
    trip = project_root(projects.resolve() / inside.parts[0], projects)
    if not dest.parent.is_dir() or has_symlink(dest):
        raise ValueError("Use an existing unlinked local directory")
    for path in (dest, dest.with_suffix(".mov.render.json")):
        if path.is_symlink() or (path.exists() and (not reuse or not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError("Choose an unused unlinked MOV and receipt")
    return dest, trip


def load_caption(page, settings):
    # Only this workspace's template supplies executable code. Text is escaped in composition().
    source = project_file(TEMPLATE.parent, TEMPLATE.name)
    html = local_motion.offline_template(source.read_text(encoding="utf-8"))
    width, height = settings["size"]
    page.set_viewport_size({"width": width, "height": height})
    page.set_content(composition(html, settings))
    bounds = page.evaluate("""async seconds => {
        await document.fonts.ready;
        window.__timelines.place.seek(seconds);
        const {x,y,right,bottom} = document.querySelector('#mark').getBoundingClientRect();
        return [x,y,right,bottom];
    }""", float((settings["frames"] // 2) / Fraction(settings["fps"])))
    x, y, right, bottom = bounds
    if not (0 <= x < right <= width and 0 <= y < bottom <= height):
        raise ValueError("Location text extends outside the frame. Check line breaks and layout.")

    return {"fonts": platform_fonts(page, settings), "bounds": [round(v, 2) for v in bounds]}


def platform_fonts(page, settings):
    """Fingerprint the actual system faces, including Chinese and Latin fallbacks."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument")["root"]["nodeId"]
    used = {}
    for key in ("title", "detail"):
        if settings[key]:
            node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": "#" + key})["nodeId"]
            faces = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node})["fonts"]
            names = sorted(item["postScriptName"] for item in faces if item["glyphCount"])
            if not names or any("lastresort" in name.lower() for name in names):
                raise ValueError(f"Check installed glyphs for the location {key}")
            used[key] = names
    return used


def draw_caption(page, seconds):
    page.evaluate("t => window.__timelines.place.seek(t).time()", seconds)
    return page.screenshot(type="png", omit_background=True, scale="css")


def run(args, *, projects=PROJECTS):
    title = args.title.strip()
    if not title or args.corner not in CORNERS:
        raise ValueError("Use a non-empty title and a valid corner")
    rate = args.fps if args.fps is not None else Fraction(30 if args.preview else 60)
    if not 0 < rate <= 120:
        raise ValueError("Use a frame rate above zero and at most 120 fps")
    count = args.frames if args.frames is not None else round(rate * Fraction(5, 2))
    if count < 3:
        raise ValueError("Use at least three frames for a visible location caption")
    size = (1920, 1080) if args.preview else (3840, 2160)
    if args.vertical:
        size = size[::-1]
    settings = {
        "title": title,
        "detail": args.detail.strip(),
        "corner": args.corner,
        "size": size,
        "fps": str(rate),
        "frames": count,
    }
    dest, trip = checked_output(args.output, projects, reuse=args.reuse)
    with local_motion.runtime(trip) as (page, renderer):
        settings.update(renderer, **load_caption(page, settings))
        metadata = {}

        def produce():
            metadata["format"] = local_motion.render_frames(page, dest, rate, count, size, draw=draw_caption)

        reused = False
        if args.reuse:
            dependencies = [Path(__file__), Path(local_motion.__file__), TEMPLATE]
            reused = render_once(dest, settings, dependencies, produce)
        else:
            produce()
    return {
        **metadata,
        **settings,
        "output": dest.relative_to(trip).as_posix(),
        "reused": reused,
    }


def frame_rate(value):
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise argparse.ArgumentTypeError(
            "Use a numeric or rational frame rate"
        ) from error


def argument_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--detail", default="")
    parser.add_argument("--corner", choices=CORNERS, default="top-right")
    parser.add_argument(
        "--preview", action="store_true", help="1080p30 instead of UHD60"
    )
    parser.add_argument("--vertical", action="store_true")
    parser.add_argument("--fps", type=frame_rate)
    parser.add_argument(
        "--frames", type=int, help="Duration in frames (default: 2.5 seconds)"
    )
    parser.add_argument(
        "--reuse", action="store_true", help="Save or reuse a verified render receipt"
    )
    return parser


if __name__ == "__main__":
    parser = argument_parser()
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, yaml.YAMLError) as error:
        parser.error(str(error))
