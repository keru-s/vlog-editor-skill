"""Keep generated layers and receipts inside one project, away from originals."""

from common import PROJECTS, has_symlink, media_directory


def checked_output(output, projects=PROJECTS, *, reuse=False):
    dest = output.absolute()
    inside = dest.relative_to(projects.resolve(strict=True))
    if (len(inside.parts) < 2 or ".." in inside.parts or dest.suffix != ".mov"
            or projects.is_symlink() or has_symlink(dest) or not dest.parent.is_dir()):
        raise ValueError("Use a .mov in an existing unlinked project directory")
    trip = projects.resolve() / inside.parts[0]
    media = media_directory(trip)
    for path in (dest, dest.with_suffix(".mov.render.json")):
        if path.is_symlink() or (path.exists() and (not reuse or not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError("Choose an unused unlinked MOV and receipt")
    return dest, trip, media
