"""Subject-anchored push-ins, expanding image windows and matching landscape shots."""

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

WINDOWS = {"dawn", "inlet", "helmet", "coast"}
KINDS = WINDOWS | {"track", "glacial", "leap", "fjord", "frame_pass"}
DIRECTIONS = {
    "up": (0.5, 0.0),
    "down": (0.5, 1.0),
    "left": (0.0, 0.5),
    "right": (1.0, 0.5),
}


def smooth(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3.0 - 2.0 * value)


def lerp(start, end, amount):
    return start + (end - start) * amount


def number(value, label, minimum, maximum):
    if (
        type(value) not in (float, int)
        or not math.isfinite(value)
        or not minimum <= value <= maximum
    ):
        raise ValueError(f"{label} must be between {minimum} and {maximum}")
    return float(value)


def point(value, label):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{label} must be a normalized [x, y] point")
    return tuple(number(v, label, 0, 1) for v in value)


def box(value):
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        raise ValueError("box must be normalized [left, top, width, height]")
    left, top, width, height = (number(v, "box", 0, 1) for v in value)
    if (
        width < 0.01
        or height < 0.01
        or left + width > 1 + 1e-9
        or top + height > 1 + 1e-9
    ):
        raise ValueError("Choose a visible portal box inside the frame")
    return left, top, width, height


def place(image, scale, center):
    """Scale around a center in output coordinates, preserving aspect ratio."""
    width, height = image.size
    if scale == 1.0 and center == (0.5, 0.5):
        return image
    x = width * (0.5 - center[0] / scale)
    y = height * (0.5 - center[1] / scale)
    return image.transform(
        image.size,
        Image.Transform.AFFINE,
        (1 / scale, 0, x, 0, 1 / scale, y),
        Image.Resampling.BICUBIC,
    )


def push(image, scale, anchor):
    """Zoom toward a point without introducing pixels from outside the frame."""
    center = tuple(0.5 * scale - (scale - 1) * v for v in anchor)
    return place(image, scale, center)


def bounds(size, region):
    width, height = size
    x, y, w, h = region
    return x * width, y * height, (x + w) * width, (y + h) * height


def rectangle(size, region, kind):
    matte = Image.new("L", size)
    draw = ImageDraw.Draw(matte)
    x1, y1, x2, y2 = bounds(size, region)
    xy = (math.floor(x1), math.floor(y1), math.ceil(x2) - 1, math.ceil(y2) - 1)
    if kind == "helmet":
        draw.ellipse(xy, fill=255)
    else:
        draw.rectangle(xy, fill=255)
    return matte


def check_mask(mask, size, region):
    """Validate a real silhouette against its framing rectangle."""
    if mask.mode != "L" or mask.size != size:
        raise ValueError("Object mask must be a full-frame grayscale image")
    if mask.getextrema() != (0, 255):
        raise ValueError("Object mask must contain black background and white object")
    # Allow a small tolerance for anti-aliased boundaries of a traced subject.
    x1, y1, x2, y2 = bounds(size, region)
    sx, sy, ex, ey = mask.getbbox()
    if (
        sx < x1 - size[0] * 0.01
        or sy < y1 - size[1] * 0.01
        or ex > x2 + size[0] * 0.01
        or ey > y2 + size[1] * 0.01
    ):
        raise ValueError("Object mask must lie within the specified portal box")


def with_opacity(matte, opacity):
    if opacity >= 1:
        return matte
    return matte.point([round(i * opacity) for i in range(256)])


def window_renderer(kind, size, options, mask):
    region = box(options["box"])
    x, y, w, h = region
    origin = (x + w / 2, y + h / 2)
    if mask is None:
        mask = rectangle(size, region, kind)
    else:
        check_mask(mask, size, region)
        mask = mask.copy()

    feather = min(size) * options["feather"]
    max_zoom = options["zoom"]
    # A shape at the center of the screen needs to reach all four corners.
    # For a traced silhouette any residual area is filled by the final dissolve.
    final_scale = 1.45 * max(1 / w, 1 / h)

    def render(a, b, t):
        opening = smooth((t - 0.18) / 0.70)
        reveal = smooth(t / 0.23)
        close = smooth((t - 0.83) / 0.17)
        center = tuple(lerp(v, 0.5, smooth((t - 0.18) / 0.52)) for v in origin)
        move = lerp(1, final_scale, opening)
        # Scale the actual selected shape in the output coordinate system.
        width, height = size
        matte = mask.transform(
            size,
            Image.Transform.AFFINE,
            (
                1 / move,
                0,
                width * (origin[0] - center[0] / move),
                0,
                1 / move,
                height * (origin[1] - center[1] / move),
            ),
            Image.Resampling.BICUBIC,
        )
        matte = with_opacity(matte.filter(ImageFilter.GaussianBlur(feather)), reveal)
        # The destination image is seen through the growing aperture. Its
        # aspect ratio is unchanged, and it grows from a fitted insert to 1:1.
        # A only needs a modest camera move. The expanding aperture provides
        # the stronger spatial motion while preserving its physical anchor.
        near = push(a, lerp(1.0, max_zoom, opening), origin)
        visible = matte.getbbox()
        if visible is None:
            return near
        sx, sy, ex, ey = visible
        insert_scale = min(1.0, max((ex - sx + 2) / width, (ey - sy + 2) / height))
        insert_center = tuple(
            min(1 - insert_scale / 2, max(insert_scale / 2, v))
            for v in ((sx + ex) / (width * 2), (sy + ey) / (height * 2))
        )
        insert = place(b, insert_scale, insert_center)
        result = Image.composite(insert, near, matte)
        return Image.blend(result, b, close) if close else result

    return render


def opening_scale(mask, anchor):
    """Find a frame-shaped crop inside the actual opening, including any struts."""
    x, y = anchor
    w, h = mask.size

    def clear(span):
        # Leave one white sample beyond each edge for bilinear interpolation.
        left = math.floor((x - span / 2) * w) - 1
        top = math.floor((y - span / 2) * h) - 1
        right = math.ceil((x + span / 2) * w) + 1
        bottom = math.ceil((y + span / 2) * h) + 1
        if left < 0 or top < 0 or right > w or bottom > h:
            return False
        return mask.crop((left, top, right, bottom)).getextrema()[0] == 255

    # Cap the push at 8x. A bounding box alone would miss a post across the gap.
    low, high = 1 / 8, 1.0
    if not clear(low):
        raise ValueError("Choose an anchor well inside a wider white opening")
    while (high - low) * max(w, h) > 1:
        middle = (low + high) / 2
        if clear(middle):
            low = middle
        else:
            high = middle
    return low


def frame_pass_renderer(size, options, mask):
    if not isinstance(mask, Image.Image) or mask.mode != "L" or mask.size != size:
        raise ValueError("frame_pass needs a full-frame grayscale opening mask")
    if mask.getextrema() != (0, 255):
        raise ValueError("Mark the opening white and foreground black")
    anchor = options["anchor"]
    span = opening_scale(mask, anchor)
    cover = mask.point([255 - i for i in range(256)])
    # Interpolate the camera crop, leaving the far shot in its final framing.
    left, top = (
        length * (v - span / 2) for length, v in zip(size, anchor, strict=True)
    )
    end = (left, top, left + span * size[0], top + span * size[1])
    start = (0, 0, *size)

    def render(a, b, t):
        if t <= 0.2:
            reveal = smooth(t / 0.2)
            matte = cover.point([255 - round((255 - i) * reveal) for i in range(256)])
            return Image.composite(a, b, matte)

        move = smooth((t - 0.2) / 0.8)
        crop = tuple(lerp(u, v, move) for u, v in zip(start, end, strict=True))
        # Premultiply before the shared move and defocus so courtyard colours
        # cannot bleed through the wood into the new view.
        near = a.convert("RGBA")
        near.putalpha(cover)
        near = near.convert("RGBa").resize(size, Image.Resampling.BILINEAR, box=crop)
        blur = min(size) * 0.006 * move**2
        if blur > 0.2:
            near = near.filter(ImageFilter.GaussianBlur(blur))
        layer = near.convert("RGBA")
        return Image.composite(layer, b, layer)

    return render


def track_renderer(size, options):
    direction = options["direction"]
    anchor = options["anchor"]
    vector = tuple(2 * v - 1 for v in DIRECTIONS[direction])
    feather = min(size) * options["feather"]
    vertical = direction in ("up", "down")
    width, height = size

    def render(a, b, t):
        amount = smooth(t)
        # The vanishing point or central track becomes a soft expanding opening.
        # Spreading farther along its travel axis first connects a narrow
        # picture inside a collage to the larger vista that follows.
        center = tuple(
            lerp(v, 0.5, amount) + d * 0.14 * math.sin(math.pi * amount)
            for v, d in zip(anchor, vector, strict=True)
        )
        across = 1.15 * amount * t
        along = 1.85 * amount
        rx, ry = (across, along) if vertical else (along, across)
        matte = Image.new("L", size)
        ImageDraw.Draw(matte).ellipse(
            tuple(
                round(v)
                for v in (
                    (center[0] - rx) * width,
                    (center[1] - ry) * height,
                    (center[0] + rx) * width,
                    (center[1] + ry) * height,
                )
            ),
            fill=255,
        )
        matte = matte.filter(ImageFilter.GaussianBlur(feather))
        matte = with_opacity(matte, smooth(t / 0.18))
        foreground = push(a, lerp(1.0, options["zoom"], amount), anchor)
        next_anchor = tuple(
            min(1, max(0, p + d * 0.12)) for p, d in zip(anchor, vector, strict=True)
        )
        background = push(b, lerp(options["zoom"], 1.0, amount), next_anchor)
        return Image.composite(background, foreground, matte)

    return render


def glacial_renderer(options):
    anchor = options["anchor"]
    zoom = options["zoom"]

    def render(a, b, t):
        a = push(a, lerp(1.0, zoom, smooth(t / 0.6)), anchor)
        b = push(b, lerp(zoom, 1.0, smooth((t - 0.35) / 0.65)), anchor)
        return Image.blend(a, b, smooth((t - 0.30) / 0.40))

    return render


def matching_center(start, end, scale):
    """Find a common screen point available to both bounded pan/zoom crops."""
    common = []
    for a, b in zip(start, end, strict=True):
        lo = max(a * scale + 1 - scale, b * scale + 1 - scale)
        hi = min(a * scale, b * scale)
        if lo > hi + 1e-9:
            raise ValueError("Landscape anchors cannot match within the zoom limit")
        common.append((lo + hi) * 0.5)
    return tuple(common)


def fjord_renderer(options):
    first, last = options["from_anchor"], options["to_anchor"]
    zoom = options["zoom"]
    target = matching_center(first, last, zoom)
    # At the splice point both selected features have this same projected center.
    centers = [
        tuple(o + zoom * (0.5 - p) for o, p in zip(target, anchor, strict=True))
        for anchor in (first, last)
    ]

    def render(a, b, t):
        rise = smooth(t / 0.35)
        fall = smooth((1 - t) / 0.55)
        a = place(
            a, lerp(1.0, zoom, rise), tuple(lerp(0.5, v, rise) for v in centers[0])
        )
        b = place(
            b, lerp(1.0, zoom, fall), tuple(lerp(0.5, v, fall) for v in centers[1])
        )
        return Image.blend(a, b, smooth((t - 0.35) / 0.10))

    return render


def leap_renderer(size, options):
    x, y = options["anchor"]
    feather = min(size) * options["feather"]
    width = options["width"]
    axis = (np.arange(size[0], dtype=np.float32) + 0.5) / size[0]
    spread = max(0.5, feather) / size[0]

    def render(a, b, t):
        amount = smooth((t - 0.15) / 0.85)
        center = lerp(x, 0.5, amount)
        radius = lerp(width / 2, 0.5 + spread, amount)
        ramp = np.clip((radius - np.abs(axis - center)) / spread + 0.5, 0, 1)
        ramp = np.rint(255 * (ramp * ramp * (3 - 2 * ramp))).astype(np.uint8)
        matte = Image.fromarray(ramp[None, :]).resize(size, Image.Resampling.NEAREST)
        matte = with_opacity(matte, smooth(t / 0.25))
        background = push(b, lerp(options["zoom"], 1.0, amount), (x, y))
        return Image.composite(background, a, matte)

    return render


def configuration(kind, options):
    if not isinstance(options, dict):
        raise TypeError("params must be an object")
    if kind == "frame_pass":
        if set(options) - {"anchor"}:
            raise ValueError("frame_pass accepts only anchor")
        return {"anchor": point(options.get("anchor", [0.5, 0.5]), "anchor")}
    allowed = {"zoom"}
    required = set()
    if kind in WINDOWS:
        allowed |= {"box", "feather"}
        required.add("box")
    elif kind == "track":
        allowed |= {"direction", "feather", "anchor"}
    elif kind == "glacial":
        allowed.add("anchor")
    elif kind == "leap":
        allowed |= {"anchor", "width", "feather"}
    else:
        allowed |= {"from_anchor", "to_anchor"}
        required |= {"from_anchor", "to_anchor"}
    if set(options) - allowed:
        raise ValueError(
            f"Unexpected params for {kind}: {sorted(set(options) - allowed)}"
        )
    if required - set(options):
        raise ValueError(
            f"Missing params for {kind}: {sorted(required - set(options))}"
        )

    config = {"zoom": number(options.get("zoom", 1.15), "zoom", 1, 1.25)}
    if "feather" in allowed:
        default = 0.055 if kind == "track" else 0.006
        config["feather"] = number(
            options.get("feather", default), "feather", 0.001, 0.12
        )
    if kind in WINDOWS:
        config["box"] = box(options["box"])
    elif kind == "track":
        direction = options.get("direction", "up")
        if not isinstance(direction, str) or direction not in DIRECTIONS:
            raise ValueError("track direction must be up, down, left or right")
        config["direction"] = direction
        config["anchor"] = point(options.get("anchor", [0.5, 0.5]), "anchor")
    elif kind in {"glacial", "leap"}:
        config["anchor"] = point(options.get("anchor", [0.5, 0.5]), "anchor")
        if kind == "leap":
            config["width"] = number(options.get("width", 0.12), "width", 0.01, 0.95)
    else:
        for label in ("from_anchor", "to_anchor"):
            config[label] = point(options[label], label)
    return config


def build(kind, size, options, mask=None):
    """Return a pure render function for prepared RGB frames in the output framing."""
    if kind not in KINDS:
        raise ValueError(f"Unknown portal kind: {kind}")
    if len(size) != 2 or any(type(x) is not int or x < 2 for x in size):
        raise ValueError("Expected a positive integer frame size")
    size = tuple(size)
    config = configuration(kind, options)
    if mask is not None and kind not in WINDOWS and kind != "frame_pass":
        raise ValueError(f"{kind} does not use an object mask")
    if kind == "frame_pass":
        base = frame_pass_renderer(size, config, mask)
    elif kind in WINDOWS:
        base = window_renderer(kind, size, config, mask)
    elif kind == "track":
        base = track_renderer(size, config)
    elif kind == "glacial":
        base = glacial_renderer(config)
    elif kind == "fjord":
        base = fjord_renderer(config)
    else:
        base = leap_renderer(size, config)

    def render(a, b, t):
        if any(im.mode != "RGB" or im.size != size for im in (a, b)):
            raise ValueError(
                "Transition frames must be RGB at the requested output size"
            )
        t = number(t, "t", 0, 1)
        if t == 0:
            return a
        if t == 1:
            return b
        return base(a, b, t)

    return render
