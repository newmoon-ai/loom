"""Bounds for a streamed P19 publication manifest and its announced files."""

MAX_MANIFEST_BYTES = 64 * 1024 * 1024


def check_length(announced: int, expected: int | None) -> None:
    """Check a frame before creating its destination. Only the manifest has no known size."""
    if type(announced) is not int or announced < 0:
        raise ValueError("invalid frame length")
    if expected is None:
        if not 0 < announced <= MAX_MANIFEST_BYTES:
            raise ValueError("manifest length outside transfer bounds")
    elif type(expected) is not int or announced != expected:
        raise ValueError("file length differs from manifest")
