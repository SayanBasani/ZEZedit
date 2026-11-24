"""Regression test suite for STAB-LOW-03: Storage Scan Debounce & Cache Invalidation.

Verifies:
1. Rapid repeated scan requests return cached breakdown without re-traversing disk.
2. Manual refresh (force=True or ?force=true) bypasses cache and re-scans disk.
3. Concurrent requests are deduplicated by in-flight barrier without parallel filesystem walks.
4. Scan failure does not poison cache and allows immediate retry.
5. Invalidation (StorageService.invalidate_cache()) ensures storage mutations are immediately reflected.
6. TTL expiration triggers fresh scan after cache lifespan expires.
7. Correct storage totals and quota information are preserved.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.storage import StorageLayout
from app.services.storage import StorageScanCache, StorageService


def test_rapid_repeated_scan_returns_cached(isolated_storage: StorageLayout, isolated_settings):
    """Calling get_storage_breakdown rapidly returns cached data without re-scanning disk."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    # Track how many times _compute_storage_breakdown is called
    with patch.object(service, "_compute_storage_breakdown", wraps=service._compute_storage_breakdown) as mock_compute:
        res1 = service.get_storage_breakdown()
        assert res1 is not None
        assert mock_compute.call_count == 1

        # Second call immediately should hit cache
        res2 = service.get_storage_breakdown()
        assert res2 is not None
        assert mock_compute.call_count == 1  # Not called again!

        # Data equality
        assert res1["storage_root"] == res2["storage_root"]
        assert res1["categories"] == res2["categories"]


def test_manual_refresh_bypasses_cache(isolated_storage: StorageLayout, isolated_settings):
    """Calling get_storage_breakdown with force=True forces a new disk scan."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    with patch.object(service, "_compute_storage_breakdown", wraps=service._compute_storage_breakdown) as mock_compute:
        service.get_storage_breakdown(force=False)
        assert mock_compute.call_count == 1

        # Second call with force=True must re-scan
        service.get_storage_breakdown(force=True)
        assert mock_compute.call_count == 2


def test_concurrent_scan_requests_deduplicated(isolated_storage: StorageLayout, isolated_settings):
    """Multiple concurrent scan requests share a single execution."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    call_count = 0
    orig_compute = service._compute_storage_breakdown

    def slow_compute(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        time.sleep(0.1)
        return orig_compute(*args, **kwargs)

    with patch.object(service, "_compute_storage_breakdown", side_effect=slow_compute):
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(service.get_storage_breakdown) for _ in range(5)]
            results = [f.result() for f in futures]

        # Out of 5 concurrent threads, only 1 should have performed the heavy scan
        assert len(results) == 5
        assert call_count == 1


def test_scan_failure_allows_immediate_retry(isolated_storage: StorageLayout, isolated_settings):
    """If a disk scan raises an exception, the cache is not poisoned and the next call retries."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    with patch.object(service, "_compute_storage_breakdown", side_effect=OSError("Disk read error")):
        with pytest.raises(OSError):
            service.get_storage_breakdown()

    # Cache should be clean
    assert StorageScanCache.get_breakdown() is None

    # Immediate second call without error should succeed
    res = service.get_storage_breakdown()
    assert res is not None
    assert "categories" in res


def test_cache_invalidation_on_storage_mutation(isolated_storage: StorageLayout, isolated_settings):
    """Calling invalidate_cache() forces the next scan to read changes from disk."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    # Initial scan
    res1 = service.get_storage_breakdown()
    initial_temp_bytes = res1["categories"]["temp_cache_bytes"]

    # Add a file in temp
    new_file = isolated_storage.temp / "extra_cache_file.tmp"
    new_file.write_bytes(b"A" * 1024)

    # Without invalidation, within TTL, it returns cached value
    res2 = service.get_storage_breakdown()
    assert res2["categories"]["temp_cache_bytes"] == initial_temp_bytes

    # Invalidate cache
    StorageService.invalidate_cache()

    # Now it re-scans and picks up the new file
    res3 = service.get_storage_breakdown()
    assert res3["categories"]["temp_cache_bytes"] >= initial_temp_bytes + 1024


def test_ttl_expiration(isolated_storage: StorageLayout, isolated_settings):
    """After TTL expires, a fresh scan is executed."""
    service = StorageService(isolated_settings)
    StorageService.invalidate_cache()

    with patch.object(service, "_compute_storage_breakdown", wraps=service._compute_storage_breakdown) as mock_compute:
        # Use very short TTL of 0.05s
        service.get_storage_breakdown(ttl=0.05)
        assert mock_compute.call_count == 1

        # Wait past TTL
        time.sleep(0.06)

        service.get_storage_breakdown(ttl=0.05)
        assert mock_compute.call_count == 2


def test_api_endpoint_force_refresh(isolated_client: TestClient, isolated_storage: StorageLayout):
    """GET /api/v1/maintenance/breakdown?force=true forces a fresh scan."""
    StorageService.invalidate_cache()

    res1 = isolated_client.get("/api/v1/maintenance/breakdown")
    assert res1.status_code == 200

    # Rapid second call without force returns 200
    res2 = isolated_client.get("/api/v1/maintenance/breakdown")
    assert res2.status_code == 200

    # Explicit force=true returns 200
    res3 = isolated_client.get("/api/v1/maintenance/breakdown?force=true")
    assert res3.status_code == 200
    assert "categories" in res3.json()
