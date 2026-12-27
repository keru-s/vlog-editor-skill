"""Render an editable, silent overlay on the exact frame clock of a prepared local shot."""

import argparse
import json
from fractions import Fraction
from pathlib import Path

import bridge_contour
import bridge_surface
import live_collage
import motion_graphics
import motion_layout
import ticket_art
import ticket_turn
import water_title
from overlay_paths import checked_output
from render_reuse import render_once
from travel_templates import local_source

EFFECTS = {
    "water_title": (water_title.build, (water_title,)),
    "ticket_turn": (ticket_turn.build, (ticket_turn, ticket_art, bridge_surface)),
    "ticket_photo": (ticket_turn.photo, (ticket_turn, ticket_art, bridge_surface)),
    "surface_print": (bridge_surface.printed_panels, (bridge_surface,)),
}


def run(plate, design, output, *, reuse=False):
    dest, trip, media = checked_output(output, reuse=reuse)
    dependencies = [Path(__file__)]

    def source(name, suffixes):
        path, at = local_source(str(name), trip, media)
        if at is not None or path.suffix.lower() not in suffixes or path == dest:
            raise ValueError(f"Use a separate project-local {sorted(suffixes)} file")
        dependencies.append(path)
        return path

    design = source(design, {".json"})
    spec = json.loads(design.read_text(encoding="utf-8"))
    if not isinstance(spec, dict) or spec.get("kind") not in EFFECTS:
        raise ValueError("Choose kind " + ", ".join(EFFECTS))
    kind = spec["kind"]
    build, modules = EFFECTS[kind]
    dependencies.extend(
        Path(module.__file__)
        for module in (live_collage, motion_graphics, motion_layout, bridge_contour, *modules)
    )

    def asset(field, suffixes=(".png",)):
        name = spec.get(field)
        if not isinstance(name, str) or Path(name).is_absolute():
            raise ValueError(f"Supply {field} relative to the design")
        return source(design.parent / name, suffixes)

    path = source(plate, {".mp4", ".mov"})
    info = live_collage.inspect_source(path, trip, native=True)
    size, count, rate = info["size"], info["native_frames"], Fraction(info["source_fps"])
    if "text" in spec:
        if "font" not in spec:
            latin = "display" if kind == "water_title" else "sport"
            dependencies.extend([motion_layout.FACES[latin], motion_layout.FACES["brush"]])
        elif spec["font"] in tuple(motion_layout.FACES):
            dependencies.append(motion_layout.FACES[spec["font"]])
    if any(k in spec for k in ("detail", "stub", "stamp_text")):
        dependencies.extend([motion_layout.FACES["sport"], motion_layout.FACES["round"]])
    draw = build(size, count, spec, asset)

    def frames():
        visible = False
        box = (0, 0, *size)
        with live_collage.decoder(path, info, box, count) as reader:
            for i in range(count):
                frame = live_collage.read_frame(reader, info, box, i)
                layer = draw(i, frame)
                visible = visible or layer.getbbox() is not None
                yield layer
            if reader.wait(timeout=60):
                raise RuntimeError("Plate decode failed")
        if not visible:
            raise ValueError("The whole overlay is hidden. Check the placement and timing.")

    def produce():
        motion_graphics.encode_alpha(dest, size, rate, count, frames())

    summary = {"kind": kind, "size": size, "frames": count, "fps": str(rate)}
    if reuse:
        reused = render_once(dest, [summary, spec], dependencies, produce)
    else:
        produce()
        reused = False
    return {**summary, "layer": dest.name, "reused": reused}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "plate", type=Path, help="Project-local Rec.709 CFR MP4/MOV at final framing and speed"
    )
    parser.add_argument("design", type=Path, help="Local JSON design: " + ", ".join(EFFECTS))
    parser.add_argument("output", type=Path, help="New ProRes 4444 MOV within the same project")
    parser.add_argument("--reuse", action="store_true")
    print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))
