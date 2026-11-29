"""Upload resource gate and queue gate (tasks 15.1; Req 1.12, 21.5, 23.7).

Both gates run before any upload bytes are streamed. A rejection stores no
file and creates no documents row and no job. Trigger endpoints (/ocr,
/extract, /retry) do not call the queue gate.
Probes and the queued-job count are injectable.
"""
from collections.abc import Callable
from pathlib import Path

import psutil

from app.core.errors import InsufficientResourcesError, QueueFullError

_GB = 1024**3


def _disk_free_bytes(path: Path) -> int:
    return psutil.disk_usage(str(path)).free


def _total_ram_bytes() -> int:
    # Installed RAM, never instantaneous free RAM.
    return psutil.virtual_memory().total


def check_resources(
    data_dir: Path,
    min_free_disk_gb: float,
    min_total_ram_gb: float,
    *,
    disk_free_bytes: Callable[[Path], int] = _disk_free_bytes,
    total_ram_bytes: Callable[[], int] = _total_ram_bytes,
) -> None:
    """Raise INSUFFICIENT_RESOURCES (503) naming the resource that is too low."""
    free = disk_free_bytes(data_dir)
    if free < min_free_disk_gb * _GB:
        raise InsufficientResourcesError(
            f"Insufficient disk space: {free / _GB:.1f} GB free, "
            f"at least {min_free_disk_gb:g} GB (MIN_FREE_DISK_GB) is required."
        )
    total = total_ram_bytes()
    if total < min_total_ram_gb * _GB:
        raise InsufficientResourcesError(
            f"Insufficient RAM: {total / _GB:.1f} GB installed, "
            f"at least {min_total_ram_gb:g} GB (MIN_TOTAL_RAM_GB) is required."
        )


def check_queue(
    max_queued_jobs: int,
    *,
    queued_count: Callable[[], int],
) -> None:
    """Raise QUEUE_FULL (429) when queued jobs are at or above the limit.

    Only jobs with status ``queued`` count; ``running`` jobs do not.
    """
    if queued_count() >= max_queued_jobs:
        raise QueueFullError(
            f"The processing queue is full (MAX_QUEUED_JOBS={max_queued_jobs}). "
            "Please retry later."
        )


def check_upload_gates(
    settings,
    *,
    queued_count: Callable[[], int],
    disk_free_bytes: Callable[[Path], int] = _disk_free_bytes,
    total_ram_bytes: Callable[[], int] = _total_ram_bytes,
) -> None:
    """Resource gate first, then queue gate."""
    check_resources(
        settings.DATA_DIR,
        settings.MIN_FREE_DISK_GB,
        settings.MIN_TOTAL_RAM_GB,
        disk_free_bytes=disk_free_bytes,
        total_ram_bytes=total_ram_bytes,
    )
    check_queue(settings.MAX_QUEUED_JOBS, queued_count=queued_count)
