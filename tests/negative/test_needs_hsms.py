"""Cases that need the REAL HSMS layer (secsgem adapter). Un-skip after the Step 0 Spike."""
import pytest

pytestmark = pytest.mark.skip(reason="needs the secsgem adapter / real HSMS connection")


def test_n11_separate_is_not_answered():
    """Host sends Separate.req -> equipment must NOT reply, then connection closes."""


def test_n12_t3_timeout_when_host_never_acks_s6f11():
    """Host never sends S6F12 -> after T3 a violation is recorded and nothing waits forever."""


def test_concurrent_transactions_do_not_cross_talk():
    """Two Primaries in flight, slow replies -> System Bytes pair correctly."""
