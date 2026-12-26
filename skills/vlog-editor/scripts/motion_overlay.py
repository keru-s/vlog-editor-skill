"""Build an editable, self-contained travel graphic and render one transparent MOV."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
from fractions import Fraction
from pathlib import Path

import yaml

import local_motion
import motion_layout
from check_export import PROJECTS, project_file, project_root
from edit_tools import has_symlink
from local_motion import TEMPLATE, composition
from render_reuse import digest, fingerprint, render_once


def keep_source(bundle, files):
    """A failed render can resume from identical sources, never execute edited bundle code."""
    if bundle.is_symlink():
        raise ValueError("Refusing linked source directory")
    if not bundle.exists():
        bundle.mkdir()
        for name, contents in files.items():
            with (bundle / name).open("xb") as stream:
                stream.write(contents)
    if set(item.name for item in bundle.iterdir()) != set(files):
        raise ValueError("Unexpected source contents. Preserve the bundle and use a new output.")
    for name, contents in files.items():
        if project_file(bundle, name).read_bytes() != contents:
            raise ValueError("Changed source. Keep it and render the revised design to a new path.")


def run(args, *, projects=PROJECTS):
    root = project_root(args.project, projects)
    if args.design.suffix.lower() != ".json" or args.frames < 3:
        raise ValueError("Use a project JSON design and at least three frames")
    rate = args.fps if args.fps is not None else Fraction(30 if args.preview else 60)
    if not 0 < rate <= 120:
        raise ValueError("Use a frame rate above zero and at most 120 fps")
    size = (1920, 1080) if args.preview else (3840, 2160)
    if args.vertical:
        size = size[::-1]
    source = project_file(root, args.design)
    design = json.loads(source.read_text(encoding="utf-8"))
    plan, review = motion_layout.layout(design, size, args.frames)
    report = {"size": list(size), "fps": str(rate), "frames": args.frames, **review}
    if args.plan:
        return report
    with local_motion.runtime(root) as (page, renderer):
        return render_layer(args, root, design, plan, report, size, rate, page, renderer)


def render_layer(args, root, design, plan, report, size, rate, page, renderer):
    font = motion_layout.FACES[plan["font"]]
    html = composition(plan, size, rate, args.frames)
    files = {"index.html": html.encode(), "face.ttf": font.read_bytes(),
             "OFL.txt": font.with_name("OFL.txt").read_bytes(),
             "design.json": (json.dumps(design, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()}
    dependencies = [Path(__file__), Path(motion_layout.__file__), Path(local_motion.__file__),
                    TEMPLATE, font, font.with_name("OFL.txt")]
    settings = {"design": design, "size": list(size), "fps": str(rate), "frames": args.frames,
                **renderer, "color": "bt709", "alpha": True}
    ticket = {}
    if args.asset:
        import shared_assets

        spec = {"type": "maps" if plan["kind"] == "route" else "graphics",
                "name": args.asset[0], "variant": args.asset[1], "ext": "mov",
                "recipe": {"tool": "motion_overlay", "version": fingerprint(settings, dependencies),
                           "bundle_sha256": {key: hashlib.sha256(data).hexdigest() for key, data in files.items()},
                           "params": settings},
                "sources": [], "dependencies": [], "rebuildable": True}
        ticket = shared_assets.run(root, "prepare", spec)
        name = Path(ticket["path"])
    else:
        name = args.output
    dest = root / name
    if (name.is_absolute() or ".." in name.parts or name.suffix != ".mov"
            or has_symlink(dest) or not dest.parent.is_dir()):
        raise ValueError("Use a project-relative .mov in an existing local directory")
    bundle = dest.with_suffix(".mov.source")
    receipt = dest.with_suffix(".mov.render.json")
    reuse = args.reuse or bool(args.asset)
    for path in (dest, receipt):
        if path.is_symlink() or (path.exists() and (not reuse or path.stat().st_nlink != 1 or not path.is_file())):
            raise ValueError("Use an unused unlinked MOV and receipt")
    if (dest.exists() or receipt.exists()) and not bundle.is_dir():
        raise ValueError("Missing editable source for an existing render")
    keep_source(bundle, files)

    def produce():
        local_motion.render(page, plan, dest, rate, args.frames, size=size)

    if reuse:
        reused = render_once(dest, settings, [*dependencies, *(bundle / key for key in files)], produce)
    else:
        produce()
        reused = False
    return {**ticket, **report, "reused": reused, "path": name.as_posix(), **renderer,
            "source": bundle.relative_to(root).as_posix(), "font_sha256": digest(font)}


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("design", type=Path, help="Project-relative JSON for route, title, ticket or callout")
    parser.add_argument("--frames", type=int, required=True, help="Exact local duration in frames")
    parser.add_argument("--preview", action="store_true", help="1080p30 instead of UHD60")
    parser.add_argument("--vertical", action="store_true", help="Portrait canvas")
    parser.add_argument("--fps", type=Fraction, help="Override frame rate, e.g. 30000/1001")
    parser.add_argument("--reuse", action="store_true", help="Write or verify a render receipt")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="Project-relative MOV for a test or one-off render")
    mode.add_argument("--asset", nargs=2, metavar=("NAME", "VARIANT"),
                      help="Prepare a shared asset, render with reuse and print the plan for registration")
    mode.add_argument("--plan", action="store_true", help="Check geometry and print local keyframes without rendering")
    try:
        report = run(parser.parse_args(argv), projects=projects)
    except (ValueError, TypeError, KeyError, RuntimeError, OSError, ArithmeticError, subprocess.SubprocessError,
            sqlite3.Error, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
