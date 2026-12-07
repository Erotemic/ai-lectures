"""Explicit environment assumptions shared by the test suite."""
import pytest


@pytest.fixture(autouse=True)
def persistent_filesystem(monkeypatch):
    """Tests run as if their temporary roots were on persistent storage.

    The custom-reader persistence guard inspects the process's mount table;
    whether pytest itself runs inside a container (an overlay root) must not
    change ordinary workspace tests. Guard tests in test_operational_health.py
    install their own mount tables.
    """
    import ailectures.health as health

    monkeypatch.setattr(health, "_mounts", lambda: [("/", "persistent-test-filesystem")])
