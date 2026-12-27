"""Reuse a verified, immutable render at the same project-local destination."""

import hashlib
import json
import subprocess
from importlib.metadata import version
from pathlib import Path

from PIL import features

# Apply to the generated RGB(A) frames, never to unconverted source footage.
# ProRes reads colour tags from the frames themselves as well as the container.
SDR_FILTER = (
    "scale=out_color_matrix=bt709:out_range=tv,setsar=1,"
    "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def fingerprint(settings, dependencies):
    # Browser renderers record Playwright and Chromium in their settings.
    libraries = ["Pillow"]
    if not (isinstance(settings, dict) and "renderer" in settings):
        libraries.extend(["numpy", "scipy"])
    encoded = json.dumps(
        {
            "settings": settings,
            "dependencies": [(path.suffix, digest(path)) for path in dependencies],
            "libraries": {name: version(name) for name in libraries},
            "freetype": features.version("freetype2"),
            "ffmpeg": subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
        },
        sort_keys=True,
        allow_nan=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def render_once(dest, settings, dependencies, produce):
    """Input paths have already passed the caller's project and source checks."""
    receipt = dest.with_suffix(".mov.render.json")
    if any(p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)) for p in (dest, receipt)):
        raise ValueError("Refusing linked render or receipt")
    files = [Path(__file__), *dependencies]
    key = fingerprint(settings, files)
    if dest.exists() or receipt.exists():
        if not dest.is_file() or not receipt.is_file():
            raise ValueError(
                "Incomplete render pair. Check dependencies and choose a fresh output path."
            )
        saved = json.loads(receipt.read_text(encoding="utf-8"))
        if saved.get("key") != key or saved.get("sha256") != digest(dest):
            raise ValueError(
                "Inputs, settings or output changed. Preserve this render and use a new path."
            )
        return True
    produce()
    if dest.is_symlink() or not dest.is_file() or dest.stat().st_size == 0:
        raise ValueError("No verified local render")
    if fingerprint(settings, files) != key:
        raise ValueError("Inputs changed during rendering. Recheck output before use.")
    data = {"key": key, "sha256": digest(dest)}
    with receipt.open("x", encoding="utf-8") as handle:
        json.dump(data, handle)
    return False
