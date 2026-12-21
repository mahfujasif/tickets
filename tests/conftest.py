from pathlib import Path
from uuid import uuid4

import pytest
import requests
import httpx


@pytest.fixture(autouse=True)
def block_real_http(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Offline tests must not use real HTTP")
    monkeypatch.setattr(requests.Session, "request", blocked)
    monkeypatch.setattr(httpx.Client, "send", blocked)
    monkeypatch.setattr(httpx.AsyncClient, "send", blocked)


@pytest.fixture
def tmp_path():
    # Use ordinary workspace directories on Windows without pytest's private ACL setup.
    path = Path(".test-artifacts") / uuid4().hex
    path.mkdir(parents=True)
    return path
