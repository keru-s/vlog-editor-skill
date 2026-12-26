"""Frame-addressable motion built from the actual transparent lettering image."""

import numpy as np
from PIL import Image, ImageDraw

DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
KINDS = {"slices", "settle"}


def settings(kind, direction=None, strips=None, particles=None, seed=None):
    if kind not in KINDS:
        if any(option is not None for option in (direction, strips, particles, seed)):
            raise ValueError("Direction, strips, particles and seed require slices or settle")
        return {}
    direction = direction if direction is not None else ("right" if kind == "slices" else "up")
    if direction not in DIRECTIONS:
        raise ValueError("Use left, right, up or down")
    if kind == "slices":
        if particles is not None or seed is not None:
            raise ValueError("Particle count and seed require settle")
        strips = 6 if strips is None else strips
        if not 2 <= strips <= 20:
            raise ValueError("Use 2–20 slices")
        return {"direction": direction, "strips": strips}
    if strips is not None:
        raise ValueError("Strip count requires slices")
    particles = 1600 if particles is None else particles
    seed = 17 if seed is None else seed
    if not 100 <= particles <= 12000 or not 0 <= seed <= 4294967295:
        raise ValueError("Use 100–12000 particles and a seed in [0, 4294967295]")
    return {"direction": direction, "particles": particles, "seed": seed}


def smooth(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


def faded(image, opacity):
    if opacity >= 1:
        return image
    out = image.copy()
    out.putalpha(image.getchannel("A").point(
        [round(v * max(0, opacity)) for v in range(256)]
    ))
    return out


def available(size, origin, label, direction):
    """Space behind the resting lettering, before clipping at the canvas edge."""
    x, y = origin
    w, h = size
    dx, dy = direction
    return x if dx > 0 else w - x - label.width if dx < 0 else y if dy > 0 else h - y - label.height


def slice_entrance(label, size, origin, direction, strips):
    w, h = label.size
    dx, dy = direction
    axis = h if dx else w
    n = min(axis, strips)
    parts = []
    travel = min(available(size, origin, label, direction), min(size) * 0.085)
    for k in range(n):
        a, b = round(axis * k / n), round(axis * (k + 1) / n)
        box = (0, a, w, b) if dx else (a, 0, b, h)
        parts.append((label.crop(box), box[:2]))

    def render(p):
        canvas = Image.new("RGBA", size)
        for k, (part, (x, y)) in enumerate(parts):
            if not part.getchannel("A").getbbox():
                continue
            delay = 0.095 * k / max(1, n - 1)
            local = (p - delay) / 0.24
            if local <= 0:
                continue
            distance = (1 - smooth(local)) * travel * (0.78 + 0.22 * (k % 2))
            position = (origin[0] + x - round(dx * distance),
                        origin[1] + y - round(dy * distance))
            canvas.alpha_composite(faded(part, smooth(local * 2.2)), position)
        return canvas

    return render


def particle_targets(label, count, rng):
    """Weight actual coverage. Transparent holes and the space between glyphs stay empty."""
    pixels = np.asarray(label)
    alphas = pixels[:, :, 3].ravel()
    valid = np.flatnonzero(alphas)
    if not len(valid):
        raise ValueError("Expected visible lettering")
    weights = alphas[valid].astype(np.float64)
    chosen = rng.choice(valid, size=count, replace=True, p=weights / weights.sum())
    y, x = np.divmod(chosen, label.width)
    return x, y, pixels[y, x]


def particle_entrance(label, size, origin, direction, particles, seed):
    rng = np.random.default_rng(seed)
    x, y, rgba = particle_targets(label, particles, rng)
    targets = np.column_stack([x + origin[0], y + origin[1]])
    unit = min(size)
    radii = np.maximum(0.45, rng.uniform(0.00045, 0.0013, particles) * unit)
    base = rng.uniform(0.83, 1.0, particles) * rgba[:, 3]
    dx, dy = direction
    travel = rng.uniform(0.025, 0.105, particles) * unit
    cross = rng.uniform(-0.024, 0.024, particles) * unit
    delta = np.column_stack([-dx * travel - dy * cross, -dy * travel + dx * cross])
    limits = np.asarray(size) - 1
    # Limit scatter to the screen and keep the path endpoints on the lettering.
    starts = np.clip(targets + delta, 0, limits)
    delays = rng.uniform(0, 0.075, particles)

    def render(p):
        canvas = Image.new("RGBA", size)
        progress = np.clip((p - delays) / 0.32, 0, 1)
        ease = progress * progress * (3 - 2 * progress)
        positions = starts + (targets - starts) * ease[:, None]
        lettering_alpha = smooth((p - 0.26) / 0.16)
        visible = np.clip((p - delays) / 0.075, 0, 1)
        strength = np.rint(base * visible * (1 - lettering_alpha)).astype(int)
        draw = ImageDraw.Draw(canvas)
        for (x, y), radius, color, alpha in zip(positions, radii, rgba, strength, strict=True):
            if alpha:
                fill = (*map(int, color[:3]), int(alpha))
                draw.ellipse((round(x - radius), round(y - radius),
                              round(x + radius), round(y + radius)), fill=fill)
        if lettering_alpha:
            canvas.alpha_composite(faded(label, lettering_alpha), origin)
        return canvas

    return render


def build(kind, label, size, count, center, **options):
    """Prepare static assets once. A requested frame never depends on earlier frames."""
    w, h = size
    x = round(w * center[0] - label.width / 2)
    y = round(h * center[1] - label.height / 2)
    if min(x, y, w - x - label.width, h - y - label.height) < 0:
        raise ValueError("Lettering out of frame. Move the center or shorten the phrase.")
    origin = x, y
    config = settings(kind, **options)
    direction = DIRECTIONS[config.pop("direction")]
    entrance = (
        slice_entrance(label, size, origin, direction, **config)
        if kind == "slices"
        else particle_entrance(label, size, origin, direction, **config)
    )
    hold_start = 0.34 if kind == "slices" else 0.42

    def render(i):
        if not 0 <= i < count:
            raise ValueError("Frame outside lettering duration")
        canvas = Image.new("RGBA", size)
        if i in (0, count - 1):
            return canvas
        p = i / (count - 1)
        if p < hold_start:
            return entrance(p)
        opacity = smooth((1 - p) / 0.15)
        canvas.alpha_composite(faded(label, opacity), origin)
        return canvas

    return render
