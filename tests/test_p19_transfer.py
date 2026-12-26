"""Transport framing for cumulative P19 publication manifests."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from p19_transfer import MAX_MANIFEST_BYTES, check_length


@pytest.mark.parametrize("size", [1, 9_999_999, 10_000_000, 10_129_201, MAX_MANIFEST_BYTES])
def test_cumulative_manifests_may_exceed_the_legacy_bound(size):
    check_length(size, None)


@pytest.mark.parametrize("size", [0, -1, True, 0.1, "1", None, MAX_MANIFEST_BYTES + 1, 2**64 - 1])
def test_bad_manifest_length_is_rejected_before_streaming(size):
    with pytest.raises(ValueError):
        check_length(size, None)


@pytest.mark.parametrize("size", [0, 1, MAX_MANIFEST_BYTES + 1, 300_000_000])
def test_known_files_retain_exact_sizes_including_images(size):
    check_length(size, size)


@pytest.mark.parametrize(("size", "expected"), [
    (True, 1), (1, True), (1, "1"), (1, 1.0), (-1, -1), (1, 0), (0, 1), (101, 100),
])
def test_a_mismatch_is_rejected_even_inside_the_manifest_bound(size, expected):
    with pytest.raises(ValueError):
        check_length(size, expected)
