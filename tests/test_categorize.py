import pytest
from analyzer.categorize import categorize, fingerprint


@pytest.mark.parametrize("message, expected", [
    ("Could not connect to payments: [Errno -2] Name or service not known", "connection"),
    ("error connecting in 'pool-1': connection failed: Connection refused", "connection"),
    ("Redis command failed: Error -2 connecting to redis:6379. Name or service not known.", "connection"),
    ("Request to payments timed out after 1.5s", "timeout"),
    ("Connection pool timeout: couldn't get a connection after 1.50 sec", "resource_exhaustion"),
    ("Acquirer rejected the charge: 401 Unauthorized, API key expired", "authentication"),
    ("Unhandled KeyError: 'west'", "application_error"),
    ("Upstream payments responded 502", "upstream_error"),
    ("Order saved", "unknown"),
])
def test_categories(message, expected):
    assert categorize(message) == expected


def test_fingerprint_ignores_ids_and_numbers():
    assert fingerprint("order 17 failed after 1.5s, trace ab12cd34ef") == \
        fingerprint("order 9 failed after 20.1s, trace 99ff00aa11")
    assert fingerprint("payments failed") != fingerprint("orders failed")
