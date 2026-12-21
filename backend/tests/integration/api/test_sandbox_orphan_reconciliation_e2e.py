"""Docker-backed sandbox container lifecycle and cleanup tests.

This test module requires Docker to be running. It exercises the container
backend behavior behind sandbox lifecycle management and verifies that test
containers are created, observed, and explicitly cleaned up correctly.

The coverage here is limited to direct backend/container operations used by
the reconciliation flow. It does not simulate a process restart by creating
a new ``AioSandboxProvider`` instance or assert provider startup orphan
reconciliation end-to-end — that logic is covered by unit tests in
``test_sandbox_orphan_reconciliation.py``.

Run with: PYTHONPATH=. uv run pytest tests/test_sandbox_orphan_reconciliation_e2e.py -v -s
Requires: Docker running locally
"""

import os
import subprocess
import uuid

import pytest
from _eventual import wait_until


def _docker_available() -> bool:
    try:
        result = subprocess.run(["docker", "info"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _container_running(container_name: str) -> bool:
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", container_name],
        capture_output=True,
        text=True,
        timeout=5,
    )
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def _stop_container(container_name: str) -> None:
    subprocess.run(["docker", "stop", container_name], capture_output=True, timeout=15)


# Use a lightweight image for testing to avoid pulling the heavy sandbox image.
# Scope every container to a unique per-run prefix and label so concurrent
# pytest workers sharing a Docker daemon never collide or delete each other's
# containers.
E2E_TEST_IMAGE = "busybox:latest"
E2E_RUN_ID = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
E2E_PREFIX = f"deer-flow-sandbox-e2e-{E2E_RUN_ID}"
E2E_RUN_LABEL = f"deerflow.test_run={E2E_RUN_ID}"


@pytest.fixture(autouse=True)
def cleanup_test_containers():
    """Ensure only containers created by this test run are cleaned up."""
    yield
    # Cleanup: remove any remaining containers belonging to this run only.
    result = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"name=^{E2E_PREFIX}-",
            "--filter",
            f"label={E2E_RUN_LABEL}",
            "--format",
            "{{.Names}}",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    prefix = f"{E2E_PREFIX}-"
    for name in result.stdout.strip().splitlines():
        name = name.strip()
        if name and name.startswith(prefix):
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)


@pytest.mark.skipif(not _docker_available(), reason="Docker not available")
class TestOrphanReconciliationE2E:
    """E2E tests for orphan container reconciliation."""

    def test_orphan_container_destroyed_on_startup(self):
        """Core issue scenario: container from a previous process is destroyed on new process init.

        Steps:
        1. Start a container manually (simulating previous process)
        2. Create a LocalContainerBackend with matching prefix
        3. Call list_running() → should find the container
        4. Simulate _reconcile_orphans() logic → container should be destroyed
        """
        container_name = f"{E2E_PREFIX}-orphan01"

        # Step 1: Start a container (simulating previous process lifecycle)
        result = subprocess.run(
            ["docker", "run", "--rm", "-d", "--name", container_name, "--label", E2E_RUN_LABEL, E2E_TEST_IMAGE, "sleep", "3600"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, f"Failed to start test container: {result.stderr}"

        try:
            assert _container_running(container_name), "Test container should be running"

            # Step 2: Create backend and list running containers
            from deerflow.community.aio_sandbox.local_backend import LocalContainerBackend

            backend = LocalContainerBackend(
                image=E2E_TEST_IMAGE,
                base_port=9990,
                container_prefix=E2E_PREFIX,
                config_mounts=[],
                environment={},
            )

            # Step 3: list_running should find our container
            running = backend.list_running()
            found_ids = {info.sandbox_id for info in running}
            assert "orphan01" in found_ids, f"Should find orphan01, got: {found_ids}"

            # Step 4: Simulate reconciliation — this container's created_at is recent,
            # so with a very short idle_timeout it would be destroyed
            orphan_info = next(info for info in running if info.sandbox_id == "orphan01")
            assert orphan_info.created_at > 0, "created_at should be parsed from docker inspect"

            # Destroy it (simulating what _reconcile_orphans does for old containers)
            backend.destroy(orphan_info)

            # Verify the container actually stops instead of hoping one second was enough
            wait_until(
                lambda: not _container_running(container_name),
                timeout=15,
                message="Orphan container should be stopped after destroy",
            )

        finally:
            # Safety cleanup
            _stop_container(container_name)

    def test_multiple_orphans_all_cleaned(self):
        """Multiple orphaned containers are all found and can be cleaned up."""
        containers = []
        try:
            # Start 3 containers
            for i in range(3):
                name = f"{E2E_PREFIX}-multi{i:02d}"
                result = subprocess.run(
                    ["docker", "run", "--rm", "-d", "--name", name, "--label", E2E_RUN_LABEL, E2E_TEST_IMAGE, "sleep", "3600"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                assert result.returncode == 0, f"Failed to start {name}: {result.stderr}"
                containers.append(name)

            from deerflow.community.aio_sandbox.local_backend import LocalContainerBackend

            backend = LocalContainerBackend(
                image=E2E_TEST_IMAGE,
                base_port=9990,
                container_prefix=E2E_PREFIX,
                config_mounts=[],
                environment={},
            )

            running = backend.list_running()
            found_ids = {info.sandbox_id for info in running}

            assert "multi00" in found_ids
            assert "multi01" in found_ids
            assert "multi02" in found_ids

            # Destroy all
            for info in running:
                backend.destroy(info)

            for name in containers:
                wait_until(
                    lambda name=name: not _container_running(name),
                    timeout=15,
                    message=f"{name} should be stopped",
                )

        finally:
            for name in containers:
                _stop_container(name)

    def test_list_running_ignores_unrelated_containers(self):
        """Containers with different prefixes should not be listed."""
        unrelated_name = f"unrelated-e2e-{E2E_RUN_ID}"
        our_name = f"{E2E_PREFIX}-ours001"

        try:
            # Start an unrelated container
            subprocess.run(
                ["docker", "run", "--rm", "-d", "--name", unrelated_name, "--label", E2E_RUN_LABEL, E2E_TEST_IMAGE, "sleep", "3600"],
                capture_output=True,
                timeout=30,
            )
            # Start our container
            subprocess.run(
                ["docker", "run", "--rm", "-d", "--name", our_name, "--label", E2E_RUN_LABEL, E2E_TEST_IMAGE, "sleep", "3600"],
                capture_output=True,
                timeout=30,
            )

            from deerflow.community.aio_sandbox.local_backend import LocalContainerBackend

            backend = LocalContainerBackend(
                image=E2E_TEST_IMAGE,
                base_port=9990,
                container_prefix=E2E_PREFIX,
                config_mounts=[],
                environment={},
            )

            running = backend.list_running()
            found_ids = {info.sandbox_id for info in running}

            # Should find ours but not unrelated
            assert "ours001" in found_ids
            # "unrelated-test-container" doesn't match "deer-flow-sandbox-e2e-test-" prefix
            for info in running:
                assert not info.sandbox_id.startswith("unrelated")

        finally:
            _stop_container(unrelated_name)
            _stop_container(our_name)


def test_e2e_fixture_isolates_concurrent_runs_by_prefix_and_label(monkeypatch):
    """Concurrent pytest workers running this module must never clean each other's containers."""
    run_id = globals().get("E2E_RUN_ID")
    assert run_id, "E2E_RUN_ID must be defined so each test run has a unique container scope"
    assert E2E_PREFIX.endswith(run_id), f"E2E_PREFIX={E2E_PREFIX!r} must embed E2E_RUN_ID={run_id!r}"
    assert E2E_PREFIX != "deer-flow-sandbox-e2e-test", "E2E_PREFIX must not be hardcoded across concurrent workers"

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=f"{E2E_PREFIX}-ours01\ndeer-flow-sandbox-other-worker\n",
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    # Invoke the autouse generator body directly (pytest wraps fixtures).
    gen = cleanup_test_containers.__wrapped__()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)

    ps_call = next(c for c in calls if c[:2] == ["docker", "ps"])
    assert f"name=^{E2E_PREFIX}-" in ps_call, ps_call
    assert f"label=deerflow.test_run={run_id}" in ps_call, ps_call
    rm_calls = [c for c in calls if c[:3] == ["docker", "rm", "-f"]]
    assert rm_calls == [["docker", "rm", "-f", f"{E2E_PREFIX}-ours01"]], rm_calls
