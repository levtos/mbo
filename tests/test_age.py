from datetime import UTC, timedelta

import pytest

from custom_components.mbo.dav import Failure
from custom_components.mbo.models import Snapshot


@pytest.mark.parametrize("hours", [2, 24])
def test_prisma_bound(clock, hours):
    s = clock[0]
    expiry = s + timedelta(hours=hours)
    snap = Snapshot(s, s + timedelta(days=31), s, expiry, None, (), "UTC")
    for t in (s, s + timedelta(minutes=30), expiry - timedelta(microseconds=1)):
        assert snap.read(t, s, s + timedelta(days=1), UTC) == []
        prisma_expiry = t + timedelta(seconds=3600)
        assert prisma_expiry <= s + timedelta(hours=hours + 1)
        assert snap.server_read_at == s and snap.valid_until == expiry
    for t in (expiry, expiry + timedelta(seconds=1)):
        with pytest.raises(Failure, match="stale"):
            snap.read(t, s, s + timedelta(days=1), UTC)
    with pytest.raises(Failure, match="out_of_range"):
        snap.read(s, s - timedelta(seconds=1), s, UTC)
