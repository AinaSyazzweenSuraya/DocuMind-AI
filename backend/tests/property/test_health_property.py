"""Property test for health aggregation (design Property 26, Req 13.1-13.4)."""
from __future__ import annotations

import asyncio
import time

import pytest
from hypothesis import given, settings, strategies as st

from app.services.health_service import DEPENDENT, HealthService

pytestmark = pytest.mark.property

TIMEOUT_S = 0.05
MARGIN_S = 0.5

behaviours = st.sampled_from(["ok", "false", "raises", "hangs"])
is_async = st.booleans()


def make_probe(behaviour: str, use_async: bool, calls: list):
    hang_s = TIMEOUT_S * 4

    if use_async:

        async def probe() -> bool:
            calls.append(1)
            if behaviour == "ok":
                return True
            if behaviour == "false":
                return False
            if behaviour == "raises":
                raise RuntimeError("probe failure")
            await asyncio.sleep(hang_s)
            return True

    else:

        def probe() -> bool:
            calls.append(1)
            if behaviour == "ok":
                return True
            if behaviour == "false":
                return False
            if behaviour == "raises":
                raise RuntimeError("probe failure")
            time.sleep(hang_s)
            return True

    return probe


# Feature: documind-ai, Property 26: Health status aggregation reflects per-service availability correctly
# **Validates: Requirements 13.1, 13.2, 13.3, 13.4**
@settings(max_examples=100, deadline=None)
@given(
    chosen=st.fixed_dictionaries({n: behaviours for n in DEPENDENT}),
    kinds=st.fixed_dictionaries({n: is_async for n in DEPENDENT}),
)
def test_health_aggregation_reflects_availability(chosen, kinds):
    calls: dict[str, list] = {n: [] for n in DEPENDENT}
    probes = {n: make_probe(chosen[n], kinds[n], calls[n]) for n in DEPENDENT}
    service = HealthService(probes, timeout_s=TIMEOUT_S)

    async def run():
        start = time.monotonic()
        result = await service.check()
        return result, time.monotonic() - start

    result, elapsed = asyncio.run(run())

    assert result.services.backend == "available"
    for n in DEPENDENT:
        expected = "available" if chosen[n] == "ok" else "unavailable"
        assert getattr(result.services, n) == expected
        assert len(calls[n]) == 1  # each probe invoked exactly once, no shared state mutation
    all_ok = all(chosen[n] == "ok" for n in DEPENDENT)
    assert result.status == ("healthy" if all_ok else "degraded")
    assert elapsed < TIMEOUT_S * 2 + MARGIN_S
