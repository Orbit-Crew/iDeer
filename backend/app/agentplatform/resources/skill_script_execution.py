"""Server-leg Skill script execution behind the content-bound grant (#122).

The representative SERVER execution path: one script of one frozen published
Skill version runs through the platform's own sandbox command surface
(``Sandbox.execute_command``) — the same isolation every server-orchestrated
execution uses, never a bare subprocess on the host. Before a single byte
runs, the gate re-derives every fact from the frozen bytes:

1. the version directory must still hash to its published content hash
   (a tampered/corrupted package refuses as ``SKILL_PACKAGE_CORRUPTED``);
2. the version must declare an execution environment
   (``SKILL_ENVIRONMENT_UNDECLARED`` otherwise) — the declaration is never
   inferred from a legacy location (AC1);
3. the declared target must be this leg's target — a ``user_device`` Skill
   refuses Server execution and never downgrades (``SKILL_ENVIRONMENT_MISMATCH``);
4. the script must be a ``scripts/`` member of the frozen version;
5. the caller's own content-bound grant must match the exact script bytes and
   the declared requirements fingerprint (AC2/AC3: directory grants, sharing,
   and built-in identity do not exempt this approval);
6. the declared environment must be satisfiable in this sandbox: the OS, the
   interpreter, every parseable dependency, and every named tool are verified
   by one read-only probe — only after the grant matched, so an unauthorized
   caller never touches the sandbox — and anything the sandbox cannot confirm
   refuses as ``SKILL_ENVIRONMENT_UNAVAILABLE`` with zero script executions
   (#122 AC1, #170: a missing dependency is an explicit unavailability, never
   a silent downgrade).

The receipt binds the skill version, the package digest, the script digest,
and the authorization basis that approved it (AC3).

:class:`SkillScriptGate` owns the whole ordered sequence — frozen-version
resolution, storage-key validation, declaration parsing, script digest
binding, grant evaluation, **lazy** sandbox acquisition, environment probe,
and script execution — for both the authorization and execution entry points.
The sandbox factory is only ever invoked after :func:`evaluate_grant` approves
the exact content/scope binding, so refusals never acquire or touch the
sandbox by module structure rather than caller ordering.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.agentplatform.resources import skill_environment
from app.agentplatform.resources.service import ResourceActor, ResourceNotFound, ResourceService
from app.agentplatform.resources.skill_environment import (
    APPROVAL_REQUIRED,
    AUTHORIZATION_REVOKED,
    GRANTED,
    REAUTHORIZATION_REQUIRED,
    evaluate_grant,
    script_sha256,
)
from app.agentplatform.resources.storage import ResourceStorage, StorageError, StorageValidationError

MAX_STDOUT_CHARS = 20_000
DEFAULT_TIMEOUT_SECONDS = 120.0
PROBE_TIMEOUT_SECONDS = 30.0

#: Refusal categories; the API surface translates them one-to-one.
PACKAGE_CORRUPTED = "SKILL_PACKAGE_CORRUPTED"
ENVIRONMENT_UNDECLARED = "SKILL_ENVIRONMENT_UNDECLARED"
ENVIRONMENT_MISMATCH = "SKILL_ENVIRONMENT_MISMATCH"
ENVIRONMENT_UNAVAILABLE = "SKILL_ENVIRONMENT_UNAVAILABLE"
SCRIPT_NOT_FOUND = "SKILL_SCRIPT_NOT_FOUND"
EXECUTION_FAILED = "SKILL_SCRIPT_EXECUTION_FAILED"


class SkillScriptRefusal(RuntimeError):
    """One fixed-category refusal to execute; never carries local paths."""

    def __init__(self, category: str) -> None:
        super().__init__(category)
        self.category = category


def _truncate(output: str) -> str:
    return output if len(output) <= MAX_STDOUT_CHARS else output[:MAX_STDOUT_CHARS]


#: The requirement grammar the environment verification supports. It is
#: mirrored verbatim by the device runtime (frozen cross-repo contract): an
#: entry outside the grammar is a condition this leg cannot confirm and
#: refuses as unavailable — never a silent ignore (#170).
_REQUIREMENT_SPEC = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)"
    r"((?:\s*,)?\s*(?:>=|<=|==|!=|>|<|~=)\s*[0-9]+(?:\.[0-9]+)*)*$"
)
_INTERPRETER_NAME = re.compile(r"^python(?:3(?:\.\d+)?)?$", re.IGNORECASE)
_CONSTRAINT = re.compile(r"(>=|<=|==|!=|>|<|~=)\s*([0-9]+(?:\.[0-9]+)*)")
_BARE_COMMAND = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")

#: The one read-only probe the sandbox answers before any script runs: the
#: platform OS, the interpreter version, and the availability of every named
#: module and tool. Names travel as argv tokens, never as code.
_PROBE_CODE = "\n".join(
    [
        "import json, platform, shutil, sys",
        "from importlib import metadata",
        "modules, binaries = {}, {}",
        "for token in sys.argv[1:]:",
        "    kind, _, name = token.partition(':')",
        "    if kind == 'module':",
        "        try:",
        "            modules[name] = metadata.version(name)",
        "        except Exception:",
        "            modules[name] = None",
        "    elif kind == 'binary':",
        "        binaries[name] = shutil.which(name) is not None",
        "print(json.dumps({'os': platform.system().lower(), 'python': list(sys.version_info[:3]),",
        "                  'modules': modules, 'binaries': binaries}))",
    ]
)


def _parse_requirement(entry: str) -> tuple[str, str] | None:
    """``name`` plus optional version constraints, or ``None`` when unsupported."""
    match = _REQUIREMENT_SPEC.match(entry.strip())
    if match is None:
        return None
    return match.group(1), match.group(2) or ""


def _constraints_satisfied(actual: tuple[int, ...], constraints: str) -> bool:
    for match in _CONSTRAINT.finditer(constraints):
        operator, raw = match.group(1), tuple(int(part) for part in match.group(2).split("."))
        target = raw + (0,) * max(0, len(actual) - len(raw))
        prefix = actual[: len(raw)]
        if operator == ">=" and not actual >= target:
            return False
        if operator == "<=" and not actual <= target:
            return False
        if operator == "==" and prefix != raw:
            return False
        if operator == "!=" and prefix == raw:
            return False
        if operator == ">" and not actual > target:
            return False
        if operator == "<" and not actual < target:
            return False
        if operator == "~=" and not (actual >= target and prefix == raw[: len(prefix)]):
            return False
    return True


def _probe_environment(sandbox, declaration: dict, timeout: float) -> dict[str, Any]:
    """Answer the declared facts with one sandbox round trip; any failure is
    an unconfirmable environment, never a downgrade (#170)."""
    module_names: list[str] = []
    binary_names: list[str] = []
    for entry in declaration.get("dependencies", []):
        parsed = _parse_requirement(str(entry))
        if parsed is None or _INTERPRETER_NAME.match(parsed[0]):
            continue  # answered by the probe's own interpreter fact
        module_names.append(parsed[0])
    for field in ("software", "tools"):
        for entry in declaration.get(field, []):
            name = str(entry).strip()
            if _BARE_COMMAND.match(name):
                binary_names.append(name)
    tokens = [f"module:{name}" for name in module_names] + [f"binary:{name}" for name in binary_names]
    command = "python3 -c " + shlex.quote(_PROBE_CODE)
    if tokens:
        command += " " + " ".join(shlex.quote(token) for token in tokens)
    try:
        raw = sandbox.execute_command(command, timeout=min(timeout or DEFAULT_TIMEOUT_SECONDS, PROBE_TIMEOUT_SECONDS))
        probe = json.loads(str(raw))
    except Exception:  # noqa: BLE001 - an unreadable probe refuses, never guesses
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE) from None
    if not isinstance(probe, dict) or not isinstance(probe.get("os"), str) or not isinstance(probe.get("python"), list) or not isinstance(probe.get("modules"), dict) or not isinstance(probe.get("binaries"), dict):
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
    return probe


def verify_declared_environment(declaration: dict, probe: dict[str, Any]) -> None:
    """Refuse every declared condition this sandbox cannot confirm (AC1).

    ``data`` requirements have no provisioning contract yet, so a declared
    data need is an explicit unavailability rather than an ignored claim.
    """
    if declaration.get("os") and not skill_environment.os_matches(declaration["os"], str(probe.get("os", ""))):
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
    try:
        interpreter = tuple(int(part) for part in list(probe.get("python", []))[:3])
    except (TypeError, ValueError):
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE) from None
    if len(interpreter) < 2:
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
    modules, binaries = probe.get("modules"), probe.get("binaries")
    for entry in declaration.get("dependencies", []):
        parsed = _parse_requirement(str(entry))
        if parsed is None:
            raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
        name, constraints = parsed
        if _INTERPRETER_NAME.match(name):
            actual = interpreter
        else:
            installed = modules.get(name)
            if not isinstance(installed, str):
                raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
            try:
                actual = tuple(int(part) for part in installed.split(".")[:3])
            except ValueError:
                raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE) from None
        if not _constraints_satisfied(actual, constraints):
            raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
    for field in ("software", "tools"):
        for entry in declaration.get(field, []):
            name = str(entry).strip()
            if not _BARE_COMMAND.match(name) or binaries.get(name) is not True:
                raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)
    if declaration.get("data"):
        raise SkillScriptRefusal(ENVIRONMENT_UNAVAILABLE)


class SkillScriptGrantRepository(Protocol):
    """The owner-scoped grant operations the gate needs."""

    async def active(
        self,
        user_id: str,
        skill_resource_id: str,
        *,
        execution_target: str,
        device_id: str,
        script_path: str,
    ) -> dict[str, Any] | None: ...

    async def grant(
        self,
        user_id: str,
        skill_resource_id: str,
        *,
        execution_target: str,
        device_id: str,
        slug: str,
        skill_version: int,
        skill_content_hash: str,
        script_path: str,
        script_digest: str,
        requirements_hash: str,
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class _FrozenVersion:
    resource_id: str
    slug: str
    version: int
    content_hash: str
    version_dir: Path


@dataclass(frozen=True)
class _ResolvedScript:
    frozen: _FrozenVersion
    declaration: dict[str, Any]
    requirements_hash: str
    script_path: str
    script_file: Path
    script_digest: str
    package_hash: str


class _FrozenScriptError(Exception):
    """Shared derivation failure; each entry point maps it to its own surface."""

    def __init__(self, reason: str, *, detail: str | None = None, cause: Exception | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail
        self.cause = cause


class SkillScriptGate:
    """The one deep boundary for Server-leg Skill script authorization and execution.

    Both entry points share the frozen-version, storage-key, declaration,
    script-path, and digest derivation. Only :meth:`execute` evaluates the
    caller's grant, and it acquires the platform sandbox solely through the
    injected ``sandbox_factory`` after that evaluation approves — a refusal
    path cannot obtain or touch a sandbox.
    """

    def __init__(
        self,
        storage: ResourceStorage,
        repository: SkillScriptGrantRepository,
        *,
        session_factory: Callable[[], Any],
        actor: ResourceActor,
        sandbox_factory: Callable[[str], Any],
        execution_target: str = "server",
        device_id: str = "",
    ) -> None:
        self._storage = storage
        self._repository = repository
        self._session_factory = session_factory
        self._actor = actor
        self._sandbox_factory = sandbox_factory
        self._execution_target = execution_target
        self._device_id = device_id

    async def _resolve_frozen_version(self, resource_id: str, version: int) -> _FrozenVersion:
        async with self._session_factory() as session:
            service = ResourceService(session, self._actor)
            resource = await service.get_visible(resource_id)
            if resource.type != "skill":
                raise ResourceNotFound(f"Resource {resource_id} is not a Skill")
            published = await service.get_published_content(resource_id, version=version)
            expected_key = f"skills/{resource.id}/versions/{published.version}"
            if published.storage_key != expected_key:
                raise StorageValidationError("Published resource has an invalid storage key")
            return _FrozenVersion(
                resource_id=str(resource.id),
                slug=resource.slug,
                version=int(published.version),
                content_hash=str(published.content_hash),
                version_dir=self._storage.resources_root / expected_key,
            )

    def _derive_script(self, frozen: _FrozenVersion, script_path: str, *, inspect_package: bool) -> _ResolvedScript:
        # Package integrity is re-derived at execution time only; authorize
        # binds the caller-confirmed script digest and declaration scope.
        package_hash = frozen.content_hash
        if inspect_package:
            try:
                inspected = self._storage.inspect_directory("skill", frozen.version_dir)
            except (OSError, ValueError, StorageError) as exc:
                raise _FrozenScriptError("package_corrupted", cause=exc) from exc
            if inspected.content_hash != frozen.content_hash:
                raise _FrozenScriptError("package_corrupted")
            package_hash = inspected.content_hash
        try:
            declaration = skill_environment.declaration_from_directory(frozen.version_dir)
        except skill_environment.SkillEnvironmentError as exc:
            raise _FrozenScriptError("environment_undeclared", detail=str(exc), cause=exc) from exc
        if declaration is None:
            raise _FrozenScriptError("environment_undeclared")
        if declaration["target"] != self._execution_target:
            raise _FrozenScriptError("environment_mismatch")
        requirements_hash = skill_environment.requirements_fingerprint(declaration)
        try:
            relative = skill_environment.normalize_script_path(script_path)
        except skill_environment.SkillEnvironmentError as exc:
            raise _FrozenScriptError("script_path_invalid", cause=exc) from exc
        script_file = frozen.version_dir / relative
        try:
            if not script_file.is_file() or script_file.is_symlink():
                raise _FrozenScriptError("script_not_found")
            data = script_file.read_bytes()
        except OSError as exc:
            raise _FrozenScriptError("script_not_found", cause=exc) from exc
        return _ResolvedScript(
            frozen=frozen,
            declaration=declaration,
            requirements_hash=requirements_hash,
            script_path=relative,
            script_file=script_file,
            script_digest=script_sha256(data),
            package_hash=package_hash,
        )

    @staticmethod
    def _authorize_failure(failure: _FrozenScriptError) -> Exception:
        if failure.reason == "environment_undeclared":
            if failure.detail is not None:
                return StorageValidationError(f"Skill environment rejected: {failure.detail}")
            return StorageValidationError("Skill declares no execution environment")
        if failure.reason == "environment_mismatch":
            return StorageValidationError("Skill scripts are declared for the user device; authorize them there")
        if failure.reason == "script_path_invalid" and failure.cause is not None:
            return failure.cause
        return StorageValidationError("Script not found in the frozen Skill version")

    @staticmethod
    def _execute_failure(failure: _FrozenScriptError) -> SkillScriptRefusal:
        category = {
            "package_corrupted": PACKAGE_CORRUPTED,
            "environment_undeclared": ENVIRONMENT_UNDECLARED,
            "environment_mismatch": ENVIRONMENT_MISMATCH,
            "script_path_invalid": SCRIPT_NOT_FOUND,
            "script_not_found": SCRIPT_NOT_FOUND,
        }.get(failure.reason, EXECUTION_FAILED)
        return SkillScriptRefusal(category)

    async def authorize(
        self,
        user_id: str,
        resource_id: str,
        *,
        version: int,
        script_path: str,
        expected_script_sha256: str,
    ) -> dict[str, Any]:
        """Validate the exact frozen script bytes and remember the caller's grant.

        Package integrity is enforced at execution time only (matching the
        existing authorize contract); this binds the confirmed script digest
        and declared requirements scope.
        """
        frozen = await self._resolve_frozen_version(resource_id, version)
        try:
            script = await asyncio.to_thread(self._derive_script, frozen, script_path, inspect_package=False)
        except _FrozenScriptError as failure:
            raise self._authorize_failure(failure) from None
        if script.script_digest != expected_script_sha256:
            raise StorageValidationError("Script does not match the confirmed content digest")
        return await self._repository.grant(
            user_id,
            script.frozen.resource_id,
            execution_target=self._execution_target,
            device_id=self._device_id,
            slug=script.frozen.slug,
            skill_version=script.frozen.version,
            skill_content_hash=script.frozen.content_hash,
            script_path=script.script_path,
            script_digest=script.script_digest,
            requirements_hash=script.requirements_hash,
        )

    async def execute(
        self,
        user_id: str,
        resource_id: str,
        *,
        version: int,
        script_path: str,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Gate one frozen script execution; refusals acquire no sandbox.

        Malformed ``script_path`` values fail path normalization before package
        or declaration derivation (preserving the route's existing 400
        request-validation contract). The active grant is fetched before the
        single synchronous derive → evaluate → probe → execute block so no
        await separates the verified digest from the executed bytes.
        """
        frozen = await self._resolve_frozen_version(resource_id, version)
        relative = skill_environment.normalize_script_path(script_path)
        grant = await self._repository.active(
            user_id,
            frozen.resource_id,
            execution_target=self._execution_target,
            device_id=self._device_id,
            script_path=relative,
        )
        return await asyncio.to_thread(
            self._execute_gated,
            frozen,
            relative,
            grant,
            user_id=user_id,
            timeout=timeout,
        )

    def _execute_gated(
        self,
        frozen: _FrozenVersion,
        script_path: str,
        grant: dict[str, Any] | None,
        *,
        user_id: str,
        timeout: float,
    ) -> dict[str, Any]:
        try:
            script = self._derive_script(frozen, script_path, inspect_package=True)
        except _FrozenScriptError as failure:
            raise self._execute_failure(failure) from None
        return self._execute_authorized(script, grant, user_id=user_id, timeout=timeout)

    def _execute_authorized(
        self,
        script: _ResolvedScript,
        grant: dict[str, Any] | None,
        *,
        user_id: str,
        timeout: float,
    ) -> dict[str, Any]:
        decision = evaluate_grant(grant, script_digest=script.script_digest, requirements_hash=script.requirements_hash)
        if decision == APPROVAL_REQUIRED:
            raise SkillScriptRefusal(APPROVAL_REQUIRED)
        if decision == REAUTHORIZATION_REQUIRED:
            raise SkillScriptRefusal(REAUTHORIZATION_REQUIRED)
        if decision == AUTHORIZATION_REVOKED:
            raise SkillScriptRefusal(AUTHORIZATION_REVOKED)
        if decision != GRANTED:
            raise SkillScriptRefusal(EXECUTION_FAILED)
        # Lazy acquisition: the sandbox is only obtained after the grant approved
        # this exact content/scope binding (#122 AC2/AC3, #170).
        sandbox = self._sandbox_factory(user_id)
        basis = f"skill_script_authorization:{grant['authorization_id']}"

        # The environment probe only ever runs for an authorized caller, after
        # the exact content/scope binding matched (#170): a refusal here leaves
        # the script execution count at zero.
        if any(script.declaration.get(field) for field in skill_environment.DECLARATION_FIELDS):
            verify_declared_environment(script.declaration, _probe_environment(sandbox, script.declaration, timeout))

        command = f"python3 {shlex.quote(str(script.script_file))}"
        try:
            output = sandbox.execute_command(command, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - the sandbox failure category is fixed
            raise SkillScriptRefusal(EXECUTION_FAILED) from exc

        executed_at = datetime.now(UTC).isoformat()
        return {
            "skill_resource_id": script.frozen.resource_id,
            "slug": script.frozen.slug,
            "skill_version": int(script.frozen.version),
            "package_hash": script.package_hash,
            "script_path": script.script_path,
            "script_sha256": script.script_digest,
            "requirements_hash": script.requirements_hash,
            "execution_target": self._execution_target,
            "authorization_basis": basis,
            "status": "completed",
            "command": command,
            "stdout": _truncate(str(output)),
            "stdout_sha256": hashlib.sha256(str(output).encode()).hexdigest(),
            "executed_at": executed_at,
        }
