import pytest

@pytest.fixture(autouse=True)
def isolate_unit_test_env(monkeypatch):
    """Ensure unit tests run in isolation and do not leak to live external services."""
    monkeypatch.delenv("MONGODB_URI", raising=False)
