"""Canonical public path policies for derived video artifacts."""

from __future__ import annotations

from pathlib import PurePosixPath


_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{index}" for index in range(1, 10)),
        *(f"lpt{index}" for index in range(1, 10)),
    }
)
_WINDOWS_FORBIDDEN_CHARACTERS = frozenset('<>"|?*')


def canonical_reference_frame_path(
    value: object,
) -> PurePosixPath | None:
    """Return a canonical frames/... JPEG path or fail closed."""
    if not isinstance(value, str) or not value:
        return None
    try:
        value.encode("utf-8")
    except UnicodeError:
        return None
    if (
        value.startswith("/")
        or "\\" in value
        or ":" in value
        or "\x00" in value
        or any(ord(character) < 32 for character in value)
    ):
        return None
    parts = value.split("/")
    if (
        len(parts) < 3
        or parts[0] != "frames"
        or any(part in {"", ".", ".."} for part in parts)
        or any(
            part.endswith((".", " "))
            or any(
                character in _WINDOWS_FORBIDDEN_CHARACTERS
                for character in part
            )
            or part.split(".", 1)[0].casefold()
            in _WINDOWS_RESERVED_NAMES
            for part in parts
        )
    ):
        return None
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or path.suffix.casefold() not in {".jpg", ".jpeg"}
    ):
        return None
    return path


__all__ = ["canonical_reference_frame_path"]
