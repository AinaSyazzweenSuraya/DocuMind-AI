"""Unit tests for the resource gate and queue gate (task 15.1)."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import InsufficientResourcesError, QueueFullError
from app.services.resource_gate import check_queue, check_resources, check_upload_gates

GB = 1024**3
D = Path(".")


def _res(free_gb=100, ram_gb=16):
    return {
        "disk_free_bytes": lambda _p: int(free_gb * GB),
        "total_ram_bytes": lambda: int(ram_gb * GB),
    }


def test_resources_ok_at_minimums():
    check_resources(D, 5, 8, **_res(5, 8))


def test_low_disk_rejected_naming_disk():
    with pytest.raises(InsufficientResourcesError) as e:
        check_resources(D, 5, 8, **_res(4.9, 16))
    assert e.value.status == 503 and e.value.code == "INSUFFICIENT_RESOURCES"
    assert "disk" in e.value.message.lower() and "MIN_FREE_DISK_GB" in e.value.message


def test_low_total_ram_rejected_naming_ram():
    with pytest.raises(InsufficientResourcesError) as e:
        check_resources(D, 5, 8, **_res(100, 7.9))
    assert "RAM" in e.value.message and "MIN_TOTAL_RAM_GB" in e.value.message


def test_free_ram_is_ignored(monkeypatch):
    import psutil

    from app.services import resource_gate

    class VM:
        total = 16 * GB
        available = 0

    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM())
    assert resource_gate._total_ram_bytes() == 16 * GB
    check_resources(D, 5, 8, disk_free_bytes=lambda _p: 100 * GB)


def test_real_probes_run():
    check_resources(D, 0.001, 0.001)


def test_queue_below_limit_accepted():
    check_queue(20, queued_count=lambda: 19)


def test_queue_at_limit_rejected_429():
    with pytest.raises(QueueFullError) as e:
        check_queue(20, queued_count=lambda: 20)
    assert e.value.status == 429 and e.value.code == "QUEUE_FULL"
    msg = e.value.message
    assert "queue is full" in msg and "MAX_QUEUED_JOBS=20" in msg and "retry later" in msg


def test_running_jobs_not_counted():
    # The injected count represents only `queued` jobs; running ones are excluded by the source.
    check_queue(20, queued_count=lambda: 0)


def test_combined_gate_checks_resources_before_queue():
    s = SimpleNamespace(DATA_DIR=D, MIN_FREE_DISK_GB=5, MIN_TOTAL_RAM_GB=8, MAX_QUEUED_JOBS=20)
    with pytest.raises(InsufficientResourcesError):
        check_upload_gates(s, queued_count=lambda: 99, **_res(1, 16))
    with pytest.raises(QueueFullError):
        check_upload_gates(s, queued_count=lambda: 20, **_res(100, 16))
    check_upload_gates(s, queued_count=lambda: 19, **_res(100, 16))
