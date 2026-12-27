"""Render the bundled travel canvas offline with Playwright and FFmpeg."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path

from motion_layout import FACES
from PIL import Image
from render_reuse import SDR_FILTER

TEMPLATE = Path(__file__).resolve().parents[1] / "templates/motion.html"


def composition(plan, size, rate, frames, *, embed=False):
    """Only numeric attributes vary. Keep all text in an inert JSON data block."""
    template = TEMPLATE.read_text(encoding="utf-8")
    face = FACES.get(plan["font"])
    font_rule = '@font-face { font-family: Travel; src: url("face.ttf") format("truetype"); }'
    values = {"width": size[0], "height": size[1], "fps": float(rate), "font_rule": font_rule if face else "",
              "duration": float(frames / rate), "frames": frames}
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    if embed:
        template = offline_template(template, face)
    data = json.dumps(plan, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    if template.count("{{plan}}") != 1:
        raise ValueError("Missing or duplicate layout slot")
    return template.replace("{{plan}}", data)


def offline_template(template, face=None):
    """Authorize the shipped script before interpolating any design data."""
    charset = '<meta charset="utf-8">'
    if any(template.count(slot) != 1 for slot in (charset, "<script>")):
        raise ValueError("Unexpected overlay template structure")
    code = template.partition("<script>")[2].partition("</script>")[0]
    signature = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode("ascii")
    policy = (f"default-src 'none'; script-src 'sha256-{signature}'; style-src 'unsafe-inline'; "
              "font-src data:; base-uri 'none'; form-action 'none'")
    meta = f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
    template = template.replace(charset, charset + meta)
    if face is None:
        return template
    if template.count('url("face.ttf")') != 1:
        raise ValueError("Expected one bundled font slot")
    font = base64.b64encode(face.read_bytes()).decode("ascii")
    return template.replace('url("face.ttf")', f'url("data:font/ttf;base64,{font}")')


@contextmanager
def runtime(root):
    """Use a fresh offline profile, never a running browser or a user's profile."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise RuntimeError("Run with the workspace's frozen Playwright dependency") from exc

    with tempfile.TemporaryDirectory(dir=root, prefix=".motion-browser-") as home, sync_playwright() as p:
        for channel in (None, "chromium", "chrome"):
            try:
                context = p.chromium.launch_persistent_context(
                    Path(home) / (channel or "headless"), channel=channel, headless=True,
                    chromium_sandbox=True, offline=True, service_workers="block", accept_downloads=False,
                    env=dict(os.environ, TMPDIR=home),
                    args=["--disable-background-networking", "--disable-component-update",
                          "--host-resolver-rules=MAP * ~NOTFOUND"], timeout=20000)
                break
            except Error:
                continue
        else:
            raise RuntimeError("Local motion needs a working Playwright Chromium or Google Chrome. "
                               "Layout-only motion_overlay.py --plan works without a browser.")
        try:
            context.route("**/*", lambda route: route.abort())
            yield context.new_page(), {"renderer": "local-chromium", "chromium": context.browser.version,
                                       "channel": channel or "headless", "playwright": version("playwright")}
        except Error as exc:
            raise RuntimeError(f"Local motion rendering failed: {exc}") from exc
        finally:
            context.close()


def load_canvas(page, plan, size, rate, count):
    # Build only from the shipped template and fonts. Project HTML is never opened.
    page.set_content(composition(plan, size, rate, count, embed=True))
    if not page.evaluate("""async ([w,h,useFont]) => {
        const fonts = useFont ? await document.fonts.load('64px Travel') : [];
        await document.fonts.ready;
        const canvas = document.querySelector('#root canvas');
        return !!window.__timelines?.travel && canvas?.width === w && canvas.height === h
               && (!useFont || (fonts.length === 1 && fonts[0].status === 'loaded'));
    }""", [*size, bool(plan["font"])]):
        raise ValueError("Check the travel canvas, timeline and bundled font")


def capture(page, work, size, rate, count, *, draw=None):
    draw = draw or canvas_png
    for frame in range(count):
        png = draw(page, float(frame / rate))
        with Image.open(io.BytesIO(png)) as image:
            if image.size != size or image.mode != "RGBA":
                raise ValueError("Missing alpha or wrong canvas size")
            low, high = image.getchannel("A").getextrema()
            if low == 255 or (frame in (0, count - 1) and high):
                raise ValueError(f"Unexpected opacity at frame {frame}")
            if frame == count // 2 and not high:
                raise ValueError("Empty middle frame. Check font loading and layout.")
        with (work / f"{frame:06}.png").open("xb") as handle:
            handle.write(png)


def canvas_png(page, seconds):
    data = page.evaluate("""t => {
        window.__timelines.travel.seek(t);
        return document.querySelector('#root canvas').toDataURL('image/png').split(',')[1];
    }""", seconds)
    return base64.b64decode(data, validate=True)


def encode(work, dest, size, rate, count):
    env = {key: value for key, value in os.environ.items() if key != "FFREPORT"}
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-n", "-framerate", str(rate),
                    "-i", "%06d.png", "-an", "-c:v", "prores_ks", "-profile:v", "4",
                    "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", "-colorspace", "bt709",
                    "-color_trc", "bt709", "-color_primaries", "bt709",
                    "-vf", SDR_FILTER, "render.mov"], cwd=work, env=env, check=True)
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-count_packets", "-show_streams",
                                   "-of", "json", "render.mov"], cwd=work, env=env)
    streams = json.loads(raw)["streams"]
    if len(streams) != 1:
        raise ValueError("Expected one video track")
    video = streams[0]
    if (video["codec_name"] != "prores" or video["profile"] != "4444"
            or (video["width"], video["height"]) != size or not video["pix_fmt"].startswith("yuva444")
            or int(video["nb_read_packets"]) != count or Fraction(video["avg_frame_rate"]) != rate
            or int(video["start_pts"]) != 0 or video["color_space"] != "bt709"):
        raise ValueError("ProRes 4444 validation failed")
    os.link(work / "render.mov", dest)
    return video["pix_fmt"]


def render_frames(page, dest, rate, count, size, *, draw=None):
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".motion-") as tmp:
        work = Path(tmp)
        capture(page, work, size, rate, count, draw=draw)
        return encode(work, dest, size, rate, count)


def render(page, plan, dest, rate, count, *, size):
    load_canvas(page, plan, size, rate, count)
    render_frames(page, dest, rate, count, size)
