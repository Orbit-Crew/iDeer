from __future__ import annotations

import errno
import stat
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agentplatform.resources.canonical_sandbox import (
    CANONICAL_SKILLS_CONTAINER_PATH,
    canonical_sandbox_scope,
    parse_canonical_sandbox_scope,
)
from app.agentplatform.resources.storage import ResourceStorage, StorageConflict
from deerflow.config.paths import get_paths
from deerflow.sandbox.local.local_sandbox import PathMapping
from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider
from deerflow.sandbox.tools import ensure_sandbox_initialized, validate_local_tool_path


def test_scope_round_trip_keeps_data_thread_separate_from_run_identity() -> None:
    run_id = str(uuid.uuid4())

    scope = canonical_sandbox_scope("thread-42", run_id)

    # The scope must fit DeerFlow's 64-character thread-id budget, so the
    # thread component is a per-(run, thread) digest; it stays stable across
    # retries and distinct across runs and threads.
    assert len(scope) <= 64
    key, parsed_run_id = parse_canonical_sandbox_scope(scope)
    assert parsed_run_id == run_id
    assert key != "thread-42"
    assert key == parse_canonical_sandbox_scope(canonical_sandbox_scope("thread-42", run_id))[0]
    other_run = str(uuid.uuid4())
    assert parse_canonical_sandbox_scope(canonical_sandbox_scope("thread-42", other_run))[0] != key
    assert parse_canonical_sandbox_scope(canonical_sandbox_scope("thread-43", run_id))[0] != key
    assert parse_canonical_sandbox_scope("thread-42") is None


def test_run_skill_view_contains_only_frozen_versions_and_is_read_only(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())
    first_source = tmp_path / "first"
    second_source = tmp_path / "second"
    first_source.mkdir()
    second_source.mkdir()
    (first_source / "SKILL.md").write_text("# First\n")
    (second_source / "SKILL.md").write_text("# Second\n")
    first = storage.publish_staged(storage.stage_directory("skill", first_id, first_source), version=1)
    second = storage.publish_staged(storage.stage_directory("skill", second_id, second_source), version=3)
    run_id = str(uuid.uuid4())

    view = storage.create_run_skill_view(
        run_id,
        [(first_id, 1, first.content_hash), (second_id, 3, second.content_hash)],
        aliases={first_id: "first", second_id: "second"},
    )

    assert (view / "custom" / first_id / "SKILL.md").read_text() == "# First\n"
    assert (view / "custom" / second_id / "SKILL.md").read_text() == "# Second\n"
    assert (view / "custom" / "first" / "SKILL.md").read_text() == "# First\n"
    assert (view / "custom" / "second" / "SKILL.md").read_text() == "# Second\n"
    assert (view / "first" / "SKILL.md").read_text() == "# First\n"
    assert (view / "second" / "SKILL.md").read_text() == "# Second\n"
    assert not (view / "custom" / first_id / "versions").exists()
    assert not (view / "custom" / first_id / "draft").exists()
    first_version = tmp_path / "resources" / "skills" / first_id / "versions" / "1"
    first_source_file = first_version / "SKILL.md"
    for view_file in (
        view / "custom" / first_id / "SKILL.md",
        view / "custom" / "first" / "SKILL.md",
        view / "first" / "SKILL.md",
    ):
        assert view_file.stat().st_ino == first_source_file.stat().st_ino
    assert first_source_file.stat().st_nlink >= 2
    assert stat.S_IMODE(first_source_file.stat().st_mode) == 0o444
    assert stat.S_IMODE(first_version.stat().st_mode) == 0o555
    with pytest.raises(StorageConflict, match="hash mismatch"):
        storage.create_run_skill_view(
            run_id,
            [(first_id, 1, "0" * 64), (second_id, 3, second.content_hash)],
        )


def test_canonical_skill_path_is_read_only_at_the_tool_gate() -> None:
    thread_data = {"workspace_path": "/tmp/work", "uploads_path": "/tmp/uploads", "outputs_path": "/tmp/outputs"}
    path = f"{CANONICAL_SKILLS_CONTAINER_PATH}/custom/example/SKILL.md"

    validate_local_tool_path(path, thread_data, read_only=True)
    with pytest.raises(PermissionError, match="skills path"):
        validate_local_tool_path(path, thread_data, read_only=False)
    with pytest.raises(PermissionError, match="path traversal"):
        validate_local_tool_path(f"{CANONICAL_SKILLS_CONTAINER_PATH}/../secrets", thread_data, read_only=True)


def test_local_provider_scopes_mount_to_exact_run_view(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    run_id = str(uuid.uuid4())
    view = tmp_path / "resources" / "run-skill-views" / run_id
    (view / "custom").mkdir(parents=True)
    scope = canonical_sandbox_scope("thread-42", run_id)
    # get_paths() resolves through deerflow now; the deployment layer maps
    # the legacy IDEER_HOME to DEER_FLOW_HOME.
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.sandbox.local import local_sandbox_provider

    # The gateway/worker install the enterprise resolver at startup; install
    # it here so the provider serves the frozen run view for the scoped id.
    monkeypatch.setattr(local_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", canonical_sandbox._resolve_run_skill_view)
    monkeypatch.setattr(LocalSandboxProvider, "_setup_path_mappings", lambda self: [])
    provider = LocalSandboxProvider()

    sandbox_id = provider.acquire(scope)
    sandbox = provider.get(sandbox_id)

    assert sandbox is not None
    mapping = next(value for value in sandbox.path_mappings if value.container_path == CANONICAL_SKILLS_CONTAINER_PATH)
    assert mapping.local_path == str(view)
    assert mapping.read_only is True
    # User-data directories share the scoped workspace with the workflow
    # file-roots resolver and artifact gate.
    user_data = next(value for value in sandbox.path_mappings if value.container_path == "/mnt/user-data")
    assert scope in user_data.local_path


def test_local_provider_fails_closed_when_run_skill_view_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    run_id = str(uuid.uuid4())
    scope = canonical_sandbox_scope("thread-42", run_id)
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.sandbox.local import local_sandbox_provider

    monkeypatch.setattr(local_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", canonical_sandbox._resolve_run_skill_view)
    monkeypatch.setattr(LocalSandboxProvider, "_setup_path_mappings", lambda self: [])
    provider = LocalSandboxProvider()

    with pytest.raises(RuntimeError, match="Canonical Run Skill view is missing"):
        provider.acquire(scope)


def test_lazy_tool_acquisition_uses_run_scoped_sandbox_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    run_id = str(uuid.uuid4())
    sandbox = MagicMock()
    provider = MagicMock()
    provider.acquire.return_value = "sandbox-id"
    provider.get.return_value = sandbox
    monkeypatch.setattr("deerflow.sandbox.tools.get_sandbox_provider", lambda: provider)
    # The executor bridge rewrites context["thread_id"] to the canonical
    # run scope before runtime tools see it (workflows/v2/executor_bridge.py),
    # so the upstream tool keys the sandbox on the already-scoped thread id.
    scoped = canonical_sandbox_scope("thread-42", run_id)
    runtime = SimpleNamespace(
        state={},
        context={"thread_id": scoped},
        config={},
    )

    assert ensure_sandbox_initialized(runtime) is sandbox
    assert provider.acquire.call_args.args[0] == scoped


def test_canonical_sandbox_and_artifact_resolver_share_the_run_workspace(monkeypatch, tmp_path: Path) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from app.agentplatform.workflows.v2 import file_roots
    from deerflow.config import paths as config_paths
    from deerflow.sandbox.local import local_sandbox_provider

    run_id = str(uuid.uuid4())
    scope = canonical_sandbox_scope(run_id, run_id)
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setenv("IDEER_HOST_BASE_DIR", str(tmp_path))
    paths = config_paths.Paths(str(tmp_path))
    monkeypatch.setattr(config_paths, "get_paths", lambda: paths)
    monkeypatch.setattr(file_roots, "get_paths", lambda: paths)
    (tmp_path / "resources" / "run-skill-views" / run_id).mkdir(parents=True)
    monkeypatch.setattr(local_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", canonical_sandbox._resolve_run_skill_view)
    monkeypatch.setattr(LocalSandboxProvider, "_setup_path_mappings", lambda self: [])
    provider = LocalSandboxProvider()
    sandbox = provider.get(provider.acquire(scope, user_id="user-1"))
    resolver = file_roots.make_host_resolver(run_id, "user-1", sandbox_scope=scope)
    virtual = "/mnt/user-data/outputs/scanner_status.json"

    sandbox.write_file(virtual, '{"scanners": []}')

    assert Path(resolver(virtual)).read_text() == '{"scanners": []}'


# ---------------------------------------------------------------------------
# D1 / direction A: Chat canonical runs mount the run's frozen skill view
# while keeping real-thread user-data mounts.
# ---------------------------------------------------------------------------


def _publish_frozen_run_view(base_dir: Path, skills: list[tuple[str, str]]) -> tuple[str, Path, dict[str, str]]:
    """Publish skills and materialize one frozen run-skill view.

    Returns ``(run_id, view_path, resource_ids_by_slug)``.
    """

    storage = ResourceStorage(base_dir)
    versions: list[tuple[str, int, str]] = []
    aliases: dict[str, str] = {}
    resource_ids: dict[str, str] = {}
    for slug, content in skills:
        resource_id = str(uuid.uuid4())
        source = base_dir / "staging" / f"{slug}-{resource_id}"
        (source / "scripts").mkdir(parents=True)
        (source / "SKILL.md").write_text(content, encoding="utf-8")
        (source / "scripts" / "run.py").write_text(f"# {slug}\n", encoding="utf-8")
        published = storage.publish_staged(storage.stage_directory("skill", resource_id, source), version=1)
        versions.append((resource_id, 1, published.content_hash))
        aliases[resource_id] = slug
        resource_ids[slug] = resource_id
    run_id = str(uuid.uuid4())
    view = storage.create_run_skill_view(run_id, versions, aliases=aliases)
    return run_id, view, resource_ids


def _isolated_backend_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from deerflow.config import paths as config_paths

    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setattr(config_paths, "_paths", config_paths.Paths(base_dir=base))
    monkeypatch.setenv("DEER_FLOW_HOME", str(base))
    monkeypatch.setenv("IDEER_HOST_BASE_DIR", str(base))
    monkeypatch.setenv("DEER_FLOW_HOST_BASE_DIR", str(base))
    return base


def _install_chat_resolvers(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.community.aio_sandbox import aio_sandbox_provider
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local import local_sandbox_provider

    monkeypatch.setattr(local_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", canonical_sandbox._resolve_run_skill_view)
    monkeypatch.setattr(aio_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", canonical_sandbox._resolve_run_skill_view)
    monkeypatch.setattr(
        sandbox_identity,
        "RUN_SANDBOX_IDENTITY_RESOLVER",
        canonical_sandbox._resolve_chat_canonical_sandbox_scope,
    )


def _skills_config(flat_skills_root: Path):
    return SimpleNamespace(
        skills=SimpleNamespace(
            container_path="/mnt/skills",
            get_skills_path=lambda: flat_skills_root,
            use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage",
        ),
        sandbox=SimpleNamespace(mounts=None),
    )


def test_chat_canonical_scope_round_trip_keeps_data_thread() -> None:
    from app.agentplatform.resources.canonical_sandbox import (
        chat_canonical_sandbox_scope,
        parse_chat_canonical_sandbox_scope,
    )

    run_id = str(uuid.uuid4())
    scope = chat_canonical_sandbox_scope("thread-42", run_id)

    assert parse_chat_canonical_sandbox_scope(scope) == ("thread-42", run_id)
    assert ":" in scope  # outside the validated thread-id alphabet; cannot be forged as a thread id
    assert parse_chat_canonical_sandbox_scope(f"{scope}!") is None
    assert parse_chat_canonical_sandbox_scope(scope.replace(":", "_")) is None
    assert parse_chat_canonical_sandbox_scope(canonical_sandbox_scope("thread-42", run_id)) is None
    assert chat_canonical_sandbox_scope("thread-42", run_id) != chat_canonical_sandbox_scope("thread-43", run_id)
    assert chat_canonical_sandbox_scope("thread-42", run_id) != chat_canonical_sandbox_scope("thread-42", str(uuid.uuid4()))
    with pytest.raises(ValueError, match="Invalid thread_id"):
        chat_canonical_sandbox_scope("bad:thread", run_id)


def test_chat_resolver_resolves_scope_to_real_thread_and_frozen_view(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.agentplatform.resources import canonical_sandbox

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    run_id, view, _ = _publish_frozen_run_view(base, [("data-report", "# data\n")])
    thread_id = "thread-chat-1"

    scope = canonical_sandbox._resolve_chat_canonical_sandbox_scope(thread_id, run_id)

    assert scope is not None
    assert canonical_sandbox._resolve_run_skill_view(scope) == (thread_id, view)
    # No view (ordinary chat) and already-scoped workflow identities stay untouched.
    assert canonical_sandbox._resolve_chat_canonical_sandbox_scope(thread_id, str(uuid.uuid4())) is None
    workflow_scope = canonical_sandbox_scope(thread_id, run_id)
    assert canonical_sandbox._resolve_run_skill_view(workflow_scope) == (workflow_scope, view)
    assert canonical_sandbox._resolve_chat_canonical_sandbox_scope(workflow_scope, run_id) is None
    # Workflow kind:tool nodes run with thread_id == run_id; leave them on the
    # legacy identity path rather than treating them as Chat runs.
    assert canonical_sandbox._resolve_chat_canonical_sandbox_scope(run_id, run_id) is None


def test_install_hook_resolves_chat_identity_only_for_supporting_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.community.aio_sandbox import aio_sandbox_provider
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local import local_sandbox_provider

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    run_id, _view, _ = _publish_frozen_run_view(base, [("data-report", "# data\n")])
    monkeypatch.setattr(local_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", None)
    monkeypatch.setattr(aio_sandbox_provider, "RUN_SKILL_VIEW_RESOLVER", None)
    monkeypatch.setattr(sandbox_identity, "RUN_SANDBOX_IDENTITY_RESOLVER", None)

    canonical_sandbox.install_run_skill_view_resolver()

    assert local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER is canonical_sandbox._resolve_run_skill_view
    assert aio_sandbox_provider.RUN_SKILL_VIEW_RESOLVER is canonical_sandbox._resolve_run_skill_view
    assert sandbox_identity.RUN_SANDBOX_IDENTITY_RESOLVER is canonical_sandbox._resolve_chat_canonical_sandbox_scope
    supported = SimpleNamespace(supports_canonical_run_skill_view=True)
    unsupported = SimpleNamespace(supports_canonical_run_skill_view=False)
    scope = sandbox_identity.resolve_run_sandbox_identity("thread-1", run_id, provider=supported)
    assert canonical_sandbox.parse_chat_canonical_sandbox_scope(scope) == ("thread-1", run_id)
    workflow_scope = canonical_sandbox_scope("thread-1", run_id)
    assert sandbox_identity.resolve_run_sandbox_identity(workflow_scope, run_id, provider=supported) == workflow_scope
    assert sandbox_identity.resolve_run_sandbox_identity("thread-1", run_id, provider=unsupported) == "thread-1"
    assert sandbox_identity.resolve_run_sandbox_identity("thread-1", str(uuid.uuid4()), provider=supported) == "thread-1"


def test_local_provider_chat_run_mounts_only_frozen_view_and_flat_layout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    flat_skills = base / "skills"
    (flat_skills / "data-report").mkdir(parents=True)
    (flat_skills / "data-report" / "SKILL.md").write_text("# legacy-unclassified\n", encoding="utf-8")
    config = _skills_config(flat_skills)
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr(
        LocalSandboxProvider,
        "_setup_path_mappings",
        lambda self: [
            PathMapping("/mnt/skills/public", str(flat_skills / "data-report"), True),
            PathMapping("/mnt/skills/operator-overlay", str(flat_skills), True),
        ],
    )

    run_id = str(uuid.uuid4())
    storage = ResourceStorage(base)
    source = base / "staging" / "data-report"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("# frozen data-report\n", encoding="utf-8")
    (source / "scripts").mkdir()
    (source / "scripts" / "report.py").write_text("print('frozen')\n", encoding="utf-8")
    resource_id = str(uuid.uuid4())
    published = storage.publish_staged(storage.stage_directory("skill", resource_id, source), version=1)
    view = storage.create_run_skill_view(run_id, [(resource_id, 1, published.content_hash)], aliases={resource_id: "data-report"})

    _install_chat_resolvers(monkeypatch)
    provider = LocalSandboxProvider()
    # Legacy projection must not be rebuilt for a frozen canonical run.
    monkeypatch.setattr(
        provider,
        "_ensure_skills_projection",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy projection must not be consulted")),
    )

    scope = sandbox_identity.resolve_run_sandbox_identity("thread-chat-flat", run_id, provider=provider)
    assert canonical_sandbox.parse_chat_canonical_sandbox_scope(scope) == ("thread-chat-flat", run_id)

    sandbox_id = provider.acquire(scope, user_id="alice")
    sandbox = provider.get(sandbox_id)
    assert sandbox is not None

    by_container = {mapping.container_path: mapping for mapping in sandbox.path_mappings}
    assert by_container["/mnt/skills"].local_path == str(view)
    assert by_container["/mnt/skills"].read_only is True
    assert "/mnt/skills/public" not in by_container
    assert "/mnt/skills/operator-overlay" not in by_container
    paths = get_paths()
    assert by_container["/mnt/user-data/workspace"].local_path == str(paths.sandbox_work_dir("thread-chat-flat", user_id="alice"))
    assert by_container["/mnt/user-data/uploads"].local_path == str(paths.sandbox_uploads_dir("thread-chat-flat", user_id="alice"))
    assert by_container["/mnt/user-data/outputs"].local_path == str(paths.sandbox_outputs_dir("thread-chat-flat", user_id="alice"))
    assert "thread-chat-flat" in by_container["/mnt/user-data"].local_path
    assert canonical_sandbox.chat_canonical_sandbox_scope("thread-chat-flat", run_id) not in by_container["/mnt/user-data"].local_path
    assert provider.sandbox_matches_identity(sandbox_id, scope, user_id="alice") is True
    assert provider.sandbox_matches_identity(sandbox_id, "thread-chat-flat", user_id="alice") is False

    # Path contract: all three alias layouts resolve; unbound skills do not exist.
    for path in (
        "/mnt/skills/data-report/SKILL.md",
        "/mnt/skills/custom/data-report/SKILL.md",
        f"/mnt/skills/custom/{resource_id}/SKILL.md",
    ):
        assert sandbox.read_file(path) == "# frozen data-report\n"
    assert sandbox.read_file("/mnt/skills/data-report/scripts/report.py") == "print('frozen')\n"
    with pytest.raises(OSError):
        sandbox.read_file("/mnt/skills/not-bound/SKILL.md")
    with pytest.raises(OSError) as exc_info:
        sandbox.write_file("/mnt/skills/data-report/SKILL.md", "mutated")
    assert exc_info.value.errno == errno.EROFS

    # Cross-turn user data stays on the real thread directory shared by other runs.
    sandbox.write_file("/mnt/user-data/workspace/shared.txt", "turn-1")
    assert (paths.sandbox_work_dir("thread-chat-flat", user_id="alice") / "shared.txt").read_text() == "turn-1"


def test_local_provider_sequential_runs_switch_views_and_reuse_same_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    flat_skills = base / "skills"
    flat_skills.mkdir()
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: _skills_config(flat_skills))
    monkeypatch.setattr(LocalSandboxProvider, "_setup_path_mappings", lambda self: [])

    run_a, view_a, _ = _publish_frozen_run_view(base, [("alpha", "# alpha\n")])
    run_b, _view_b, _ = _publish_frozen_run_view(base, [("beta", "# beta\n")])
    _install_chat_resolvers(monkeypatch)
    provider = LocalSandboxProvider()
    # A configured mount under the skills root must never leak into a frozen run.
    provider._path_mappings = [PathMapping("/mnt/skills/public", str(flat_skills), True)]

    scope_a = sandbox_identity.resolve_run_sandbox_identity("thread-shared", run_a, provider=provider)
    scope_b = sandbox_identity.resolve_run_sandbox_identity("thread-shared", run_b, provider=provider)
    assert scope_a != scope_b

    sandbox_a_id = provider.acquire(scope_a, user_id="alice")
    sandbox_a = provider.get(sandbox_a_id)
    assert sandbox_a is not None
    assert sandbox_a.read_file("/mnt/skills/alpha/SKILL.md") == "# alpha\n"
    with pytest.raises(OSError):
        sandbox_a.read_file("/mnt/skills/beta/SKILL.md")
    sandbox_a.write_file("/mnt/user-data/workspace/history.txt", "from-run-a")

    sandbox_b_id = provider.acquire(scope_b, user_id="alice")
    sandbox_b = provider.get(sandbox_b_id)
    assert sandbox_b is not None
    assert sandbox_b_id != sandbox_a_id
    assert sandbox_b.read_file("/mnt/skills/beta/SKILL.md") == "# beta\n"
    with pytest.raises(OSError):
        sandbox_b.read_file("/mnt/skills/alpha/SKILL.md")
    assert sandbox_b.read_file("/mnt/user-data/workspace/history.txt") == "from-run-a"

    # Interrupted resume / retry of the same run reuses its own frozen sandbox.
    assert provider.acquire(scope_a, user_id="alice") == sandbox_a_id
    assert provider.get(sandbox_a_id) is sandbox_a
    assert sandbox_a.read_file("/mnt/skills/alpha/SKILL.md") == "# alpha\n"

    # Explicit canonical scope with a missing view fails closed in the provider.
    missing_run = str(uuid.uuid4())
    missing_scope = canonical_sandbox.chat_canonical_sandbox_scope("thread-shared", missing_run)
    with pytest.raises(RuntimeError, match="Canonical Run Skill view is missing"):
        provider.acquire(missing_scope, user_id="alice")


def test_local_provider_rejects_symlinked_frozen_view(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.agentplatform.resources import canonical_sandbox
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    run_id = str(uuid.uuid4())
    real_view = base / "elsewhere"
    (real_view / "custom").mkdir(parents=True)
    link = base / "resources" / "run-skill-views" / canonical_sandbox.canonical_run_key(run_id)
    link.parent.mkdir(parents=True)
    link.symlink_to(real_view, target_is_directory=True)
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: _skills_config(base / "skills"))
    monkeypatch.setattr(LocalSandboxProvider, "_setup_path_mappings", lambda self: [])
    _install_chat_resolvers(monkeypatch)
    provider = LocalSandboxProvider()
    scope = sandbox_identity.resolve_run_sandbox_identity("thread-symlink", run_id, provider=provider)
    # A symlinked view still selects the run scope so the provider rejects it
    # fail-closed instead of falling back to the mutable thread projection.
    assert canonical_sandbox.parse_chat_canonical_sandbox_scope(scope) == ("thread-symlink", run_id)
    with pytest.raises(RuntimeError, match="Canonical Run Skill view is missing"):
        provider.acquire(scope, user_id="alice")
    # A direct scope must also fail closed inside the provider.
    direct_scope = canonical_sandbox.chat_canonical_sandbox_scope("thread-symlink", run_id)
    with pytest.raises(RuntimeError, match="Canonical Run Skill view is missing"):
        provider.acquire(direct_scope, user_id="alice")


def test_chat_canonical_run_end_to_end_local_provider_with_flat_legacy_layout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from langgraph.runtime import Runtime

    from deerflow.sandbox.middleware import SandboxMiddleware
    from deerflow.sandbox.sandbox_provider import reset_sandbox_provider, set_sandbox_provider
    from deerflow.sandbox.tools import ensure_sandbox_initialized
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    base = _isolated_backend_paths(monkeypatch, tmp_path)
    flat_skills = base / "skills"
    (flat_skills / "data-report").mkdir(parents=True)
    (flat_skills / "data-report" / "SKILL.md").write_text("---\nname: data-report\ndescription: legacy flat copy\n---\n", encoding="utf-8")
    # Flat discovery finds the legacy copy, but the canonical run still mounts
    # only its frozen run-skill view at /mnt/skills.
    assert [skill.name for skill in LocalSkillStorage(host_path=str(flat_skills)).load_skills()] == ["data-report"]
    config = _skills_config(flat_skills)
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr(
        "deerflow.sandbox.local.local_sandbox_provider.is_host_bash_allowed",
        lambda: False,
    )
    monkeypatch.setattr(
        "deerflow.skills.projection.ensure_thread_skill_projection",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy thread projection must not be built")),
    )

    run_id, view, resource_ids = _publish_frozen_run_view(base, [("data-report", "# frozen report\n")])
    _install_chat_resolvers(monkeypatch)
    provider = LocalSandboxProvider()
    set_sandbox_provider(provider)
    try:
        middleware = SandboxMiddleware(lazy_init=True, available_skills={"data-report"})
        context = {"thread_id": "thread-e2e", "run_id": run_id, "user_id": "alice"}
        result = middleware.before_agent({}, Runtime(context=context))
        assert result is not None
        sandbox_id = result["sandbox"]["sandbox_id"]
        assert context["sandbox_id"] == sandbox_id
        sandbox = provider.get(sandbox_id)
        assert sandbox is not None
        assert sandbox.read_file("/mnt/skills/data-report/SKILL.md") == "# frozen report\n"
        assert sandbox.read_file("/mnt/skills/custom/data-report/SKILL.md") == "# frozen report\n"
        assert sandbox.read_file(f"/mnt/skills/custom/{resource_ids['data-report']}/SKILL.md") == "# frozen report\n"
        assert not get_paths().thread_skills_view_dir("thread-e2e", user_id="alice").exists()

        tool_runtime = SimpleNamespace(
            state={"sandbox": result["sandbox"]},
            context=context,
            config={"configurable": {"thread_id": "thread-e2e"}},
        )
        assert ensure_sandbox_initialized(tool_runtime) is sandbox
    finally:
        reset_sandbox_provider()

    # Only the frozen alias entries exist; no unbound or legacy skill leaked in.
    view_entries = sorted(path.name for path in view.iterdir())
    assert view_entries == ["custom", "data-report"]
