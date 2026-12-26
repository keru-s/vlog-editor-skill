"""Validate generated overlay paths against the project and read-only originals."""

from check_export import PROJECTS, media_directory


def checked_output(output, projects=PROJECTS, *, reuse=False):
    root = projects.resolve(strict=True)
    dest = output.parent.resolve(strict=True) / output.name
    if projects.is_symlink() or not dest.is_relative_to(root) or len(dest.relative_to(root).parts) < 2:
        raise ValueError("Use a project-local output directory")
    trip = root / dest.relative_to(root).parts[0]
    media = media_directory(trip)
    if dest.is_relative_to(media):
        raise ValueError("Invalid media boundary")
    if (dest.exists() and not reuse) or dest.is_symlink() or dest.suffix != ".mov":
        raise ValueError("Use a fresh .mov under this project")
    return dest, trip, media
