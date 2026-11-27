"""A throwaway real Postgres for the store tests.

One container per test session on a free port, removed afterwards. Without Docker the
tests skip locally and fail in CI: a green CI must never mean "the store was not tested".
"""

import os
import shutil
import socket
import subprocess
import time
import uuid

import psycopg
import pytest

from sazon_screening.adapters.store_pg import PgStore, migrate


@pytest.fixture(scope="session")
def postgres_url():
    docker_up = (
        shutil.which("docker") is not None
        and subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )
    if not docker_up:
        if os.environ.get("CI"):
            pytest.fail("Docker is required for the Postgres-backed tests in CI")
        pytest.skip("Docker is not running: the store tests need a Postgres container")
    with socket.socket() as probe:  # a free port, not a fixed one
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    name = f"sazon-pg-test-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker", "run", "-d", "--rm", "--name", name,
            "-e", "POSTGRES_USER=test", "-e", "POSTGRES_PASSWORD=test", "-e", "POSTGRES_DB=test",
            "-p", f"127.0.0.1:{port}:5432",
            "postgres:17-alpine",
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    url = f"postgresql://test:test@127.0.0.1:{port}/test"
    try:
        for _ in range(60):
            try:
                psycopg.connect(url, connect_timeout=1).close()
                break
            except Exception:  # noqa: BLE001 - any connect error means "not ready yet"
                time.sleep(0.5)
        else:
            pytest.fail("Postgres did not become ready in time")
        yield url
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True, check=False)


@pytest.fixture
def store(postgres_url):
    """A migrated store with empty tables."""
    migrate(postgres_url)
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE messages, field_history, transitions, conversations, candidates, "
            "audit_events CASCADE"
        )
    s = PgStore(postgres_url)
    yield s
    s.close()
