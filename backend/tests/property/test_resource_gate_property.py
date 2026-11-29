"""Property test for the upload resource gate (design Property 30, Req 21.5)."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.core.errors import InsufficientResourcesError
from app.services.resource_gate import check_resources

pytestmark = pytest.mark.property

GB = 1024**3

thresholds = st.floats(min_value=0.0, max_value=64.0, allow_nan=False, allow_infinity=False)
byte_counts = st.integers(min_value=0, max_value=256 * GB)
existing_files = st.dictionaries(
    st.from_regex(r"[a-z0-9]{1,12}\.bin", fullmatch=True),
    st.binary(max_size=64),
    max_size=5,
)


# Feature: documind-ai, Property 30: Upload is gated by free disk and total installed RAM without affecting existing documents
@settings(max_examples=100, deadline=None)
@given(
    free=byte_counts,
    total=byte_counts,
    min_disk=thresholds,
    min_ram=thresholds,
    files=existing_files,
)
def test_gate_rejects_iff_disk_or_ram_below_minimum(free, total, min_disk, min_ram, files):
    """**Validates: Requirements 21.5**"""
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        for name, content in files.items():
            (data_dir / name).write_bytes(content)
        before = {p.name: p.read_bytes() for p in data_dir.iterdir()}

        seen_paths: list[Path] = []

        def disk_probe(path: Path) -> int:
            seen_paths.append(path)
            return free

        disk_low = free < min_disk * GB
        ram_low = total < min_ram * GB

        try:
            check_resources(
                data_dir,
                min_disk,
                min_ram,
                disk_free_bytes=disk_probe,
                total_ram_bytes=lambda: total,
            )
            raised = None
        except InsufficientResourcesError as exc:
            raised = exc

        assert seen_paths == [data_dir]
        if disk_low or ram_low:
            assert raised is not None
            assert raised.code == "INSUFFICIENT_RESOURCES"
            assert raised.status == 503
            # Disk is checked first; the message names the resource that is low.
            expected = "MIN_FREE_DISK_GB" if disk_low else "MIN_TOTAL_RAM_GB"
            other = "MIN_TOTAL_RAM_GB" if disk_low else "MIN_FREE_DISK_GB"
            assert expected in raised.message
            assert other not in raised.message
        else:
            assert raised is None

        # The gate never touches existing documents/files.
        after = {p.name: p.read_bytes() for p in data_dir.iterdir()}
        assert after == before
