"""Published-version read model for canonical Skill and Agent resources.

``PublishedResourceReader`` is the single owner of published reads: the
``<type-dir>/<resource-id>/versions/<version>`` layout formula with
storage-key validation, directory inspection and content-hash checks, the
YAML/frontmatter parsing behind the read projections, and the fail-closed
definition reads. Summary projections degrade to null fields for missing or
corrupt content; definition reads fail closed.

This module also owns ``ResourceRuntimeError`` and the validated agent
definition loader so the frozen-Run loader (:mod:`runtime`) and the gateway
read callers share one implementation; ``runtime`` re-exports both for
backward compatibility. The dependency stays one-way: ``runtime`` imports
this module, never the reverse.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.agentplatform.resource_models import Resource
from app.agentplatform.resources.skill_parser import parse_skill_text, split_frontmatter
from app.agentplatform.resources.skill_types import SKILL_MD_FILE, Skill, SkillCategory
from app.agentplatform.resources.storage import InspectedResource, ResourceStorage, StorageValidationError
from deerflow.config.agents_config import AgentConfig

_CREDENTIAL_KEYS = {"api_key", "credential", "credentials", "password", "secret", "token"}

# The one layout formula for published filesystem versions, mirrored by
# ``ResourceStorage._TYPE_DIRECTORIES``.
_TYPE_DIRECTORIES = {"skill": "skills", "agent": "agents"}


class ResourceRuntimeError(RuntimeError):
    pass


class PublishedResourceReadError(ResourceRuntimeError):
    """An already-stored published resource could not be read or validated.

    Read failures on stored content are server-side storage problems, not
    client content mistakes, so the gateway seam keeps them out of the
    import-time client-validation 400 mapping and surfaces them as 5xx.
    """


def _contains_credentials(value: object) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if normalized in _CREDENTIAL_KEYS or _contains_credentials(child):
                return True
    elif isinstance(value, list):
        return any(_contains_credentials(child) for child in value)
    return False


def load_validated_agent_definition(path: Path, *, fallback_name: str) -> tuple[AgentConfig, str]:
    try:
        config_text = (path / "config.yaml").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        # Fail closed without echoing the server filesystem path: the read
        # failure stays server-side in the exception chain only, and the
        # client-visible wording carries no temp/storage locations.
        raise ResourceRuntimeError("Agent config is missing or unreadable") from exc
    try:
        raw = yaml.safe_load(config_text) or {}
    except yaml.YAMLError as exc:
        raise ResourceRuntimeError(f"Agent config is invalid: {exc}") from exc
    if not isinstance(raw, dict):
        raise ResourceRuntimeError("Agent config must be a mapping")
    if _contains_credentials(raw):
        raise ResourceRuntimeError("Agent definition contains credential fields")
    raw["name"] = raw.get("name") or fallback_name
    known_fields = set(AgentConfig.model_fields)
    config = AgentConfig(**{key: value for key, value in raw.items() if key in known_fields})
    soul_path = path / "SOUL.md"
    soul = soul_path.read_text(encoding="utf-8").strip() if soul_path.is_file() else ""
    return config, soul


def _published_storage_key(resource_type: str, resource_id: str, version: int) -> str:
    directory = _TYPE_DIRECTORIES.get(resource_type)
    if directory is None:
        raise StorageValidationError(f"Unsupported filesystem resource type: {resource_type}")
    return f"{directory}/{resource_id}/versions/{version}"


@dataclass(frozen=True)
class AgentConfigSummary:
    """The published-config badge triple for agent list rows.

    The list payload intentionally carries no full config or soul, so cards
    need these fields to render badges without fetching each agent's published
    detail. Fields the published config does not declare as well-typed values
    degrade to None.
    """

    model: str | None = None
    tool_groups: list[str] | None = None
    skills: list[str] | None = None

    def as_payload_fields(self) -> dict[str, Any]:
        return {"model": self.model, "tool_groups": self.tool_groups, "skills": self.skills}


@dataclass(frozen=True)
class ResourceSummary:
    """The degradable list/detail summary projection of one resource.

    ``description`` is the display summary (authored ``description_zh`` first
    for skills), ``description_source`` the authored base summary without
    locale preference, ``description_zh`` the authored Chinese summary without
    fallbacks, and ``agent`` the badge triple for agent rows (None for every
    other type, even when degraded). Keeping the authored base and Chinese
    summary separate lets clients project the display summary by their locale.
    """

    description: str | None = None
    description_source: str | None = None
    description_zh: str | None = None
    agent: AgentConfigSummary | None = None
    requires_internet: bool = False


@dataclass(frozen=True)
class PublishedSkillDefinition:
    """One read of a published SKILL.md: the parsed skill plus read projections."""

    skill: Skill
    description_zh: str | None
    skill_md: str


@dataclass(frozen=True)
class PublishedAgentSource:
    """The raw published agent source for update flows.

    ``config`` is the verbatim config mapping (unknown fields preserved so
    callers can round-trip it); ``soul`` is the full SOUL.md text.
    """

    config: dict[str, Any]
    soul: str


class SummaryCache:
    """Bounded FIFO cache of immutable published-version summaries.

    Published version directories are immutable, so a projection cached for
    ``(resources_root, resource_id, version)`` can never go stale; the cache
    exists to keep list endpoints from re-parsing the same versions on every
    request. Thread-safe and bounded so a busy catalog cannot grow it without
    limit.
    """

    def __init__(self, *, max_entries: int = 512) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str, int], ResourceSummary] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, str, int]) -> ResourceSummary | None:
        with self._lock:
            return self._entries.get(key)

    def put(self, key: tuple[str, str, int], summary: ResourceSummary) -> None:
        with self._lock:
            self._entries[key] = summary
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


_DEFAULT_SUMMARY_CACHE = SummaryCache()


def default_summary_cache() -> SummaryCache:
    """The process-wide summary cache shared by readers that inject none."""
    return _DEFAULT_SUMMARY_CACHE


class PublishedResourceReader:
    """Reads published Skill/Agent versions: layout, inspection, projections, definitions.

    Summary methods degrade to null fields for missing or corrupt content and
    never raise for it; definition methods fail closed with
    :class:`StorageValidationError` (HTTP 400 at the gateway seam) or the
    historical runtime errors for frozen-Run loads.
    """

    def __init__(self, storage: ResourceStorage, *, summaries: SummaryCache | None = None) -> None:
        self._storage = storage
        self._summaries = summaries if summaries is not None else default_summary_cache()

    # --- layout ---------------------------------------------------------------

    def published_path(self, resource_type: str, resource_id: str, version: int, *, storage_key: str | None = None) -> Path:
        """Resolve one published version directory from the single layout formula.

        When ``storage_key`` is given it must equal the formula, otherwise the
        catalog row is treated as corrupt and the read fails closed; layout-only
        callers may omit it.
        """
        expected = _published_storage_key(resource_type, resource_id, version)
        if storage_key is not None and storage_key != expected:
            raise StorageValidationError("Published resource has an invalid storage key")
        return self._storage.resources_root / expected

    # --- directory inspection / hash checks ------------------------------------

    def inspect_published(self, resource_type: str, path: Path) -> InspectedResource:
        """The canonical directory inspection (symlink/size/hash bar) of one source."""
        return self._storage.inspect_directory(resource_type, path)

    def require_content_hash(self, inspected: InspectedResource, expected_hash: str, *, message: str = "Published resource content hash mismatch") -> InspectedResource:
        """Fail closed when an inspected directory does not match its recorded hash."""
        if inspected.content_hash != expected_hash:
            raise StorageValidationError(message)
        return inspected

    # --- summary projections ----------------------------------------------------

    def summarize(self, resource: Resource) -> ResourceSummary:
        """The summary projection of a resource's latest published version.

        Non-filesystem types and unpublished resources skip IO entirely.
        """
        if resource.type not in _TYPE_DIRECTORIES or resource.latest_version is None:
            return ResourceSummary()
        return self.summarize_version(resource.type, resource.id, resource.latest_version)

    def summarize_version(self, resource_type: str, resource_id: str, version: int) -> ResourceSummary:
        """The cached summary projection of one exact published version."""
        directory = _TYPE_DIRECTORIES.get(resource_type)
        if directory is None:
            raise StorageValidationError(f"Unsupported filesystem resource type: {resource_type}")
        key = (str(self._storage.resources_root), resource_id, version)
        cached = self._summaries.get(key)
        if cached is not None:
            return cached
        # The layout formula stays owned by published_path so a future
        # layout/validation change cannot miss summaries.
        source = self.published_path(resource_type, resource_id, version)
        summary = self._skill_summary(source) if resource_type == "skill" else self._agent_summary(source)
        self._summaries.put(key, summary)
        return summary

    def _skill_summary(self, source: Path) -> ResourceSummary:
        skill_md = source / SKILL_MD_FILE
        if not skill_md.is_file():
            return ResourceSummary()
        # Read errors propagate exactly like the historical router helper:
        # summaries degrade for missing/corrupt content, not for IO failures.
        content = skill_md.read_text(encoding="utf-8")
        block = split_frontmatter(content)
        if block.yaml_error:
            return ResourceSummary()
        description_source: str | None = None
        description_zh: str | None = None
        requires_internet = False
        metadata = block.mapping
        if metadata is not None:
            requires_internet = bool(metadata.get("requires-internet", False))
            raw_zh = metadata.get("description_zh")
            if isinstance(raw_zh, str) and raw_zh.strip():
                description_zh = raw_zh.strip()
            raw = metadata.get("description")
            if isinstance(raw, str) and raw.strip():
                description_source = raw.strip()
        if description_source is None:
            description_source = next(
                (line.strip() for line in block.body.splitlines() if line.strip() and not line.lstrip().startswith("#")),
                None,
            )
        description = description_zh if description_zh is not None else description_source
        return ResourceSummary(
            description=description,
            description_source=description_source,
            description_zh=description_zh,
            requires_internet=requires_internet,
        )

    def _agent_summary(self, source: Path) -> ResourceSummary:
        config_path = source / "config.yaml"
        if not config_path.is_file():
            return ResourceSummary(description=None, agent=AgentConfigSummary())
        try:
            config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            config = None
        badges = AgentConfigSummary()
        description: str | None = None
        if isinstance(config, dict):
            model = config.get("model")
            tool_groups = config.get("tool_groups")
            skills = config.get("skills")
            badges = AgentConfigSummary(
                model=model if isinstance(model, str) else None,
                tool_groups=tool_groups if isinstance(tool_groups, list) and all(isinstance(item, str) for item in tool_groups) else None,
                skills=skills if isinstance(skills, list) and all(isinstance(item, str) for item in skills) else None,
            )
            raw_description = config.get("description")
            if isinstance(raw_description, str) and raw_description.strip():
                description = raw_description.strip()
        if description is None:
            soul_path = source / "SOUL.md"
            if soul_path.is_file():
                description = next((line.strip() for line in soul_path.read_text(encoding="utf-8").splitlines() if line.strip()), None)
        return ResourceSummary(description=description, description_source=description, agent=badges)

    # --- definition reads (fail closed) ------------------------------------------

    def read_agent_definition(self, path: Path, *, fallback_name: str) -> tuple[AgentConfig, str]:
        """The validated AgentConfig + SOUL of one published agent source.

        Delegates to the shared credential-checked loader; config problems
        raise :class:`PublishedResourceReadError` (a ``ResourceRuntimeError``
        subclass) and the SOUL read keeps its historical hard failure so
        update flows never silently drop an agent's soul. Reading an
        already-stored published source is a server-side storage read, so its
        failures are classified apart from the client-content rejections the
        import paths raise.
        """
        try:
            return load_validated_agent_definition(path, fallback_name=fallback_name)
        except ResourceRuntimeError as exc:
            raise PublishedResourceReadError(str(exc)) from exc

    def read_agent_source(self, resource_id: str, version: int, *, storage_key: str | None = None) -> PublishedAgentSource:
        """The raw published agent source for update flows (config mapping + full SOUL).

        Fails closed on a corrupt stored key, an unreadable or non-mapping
        config, and a missing SOUL.md; the config mapping is returned verbatim
        so callers can round-trip unknown fields. Read failures keep fixed,
        path-free wording — the server filesystem path stays server-side in
        the exception chain only, mirroring ``load_validated_agent_definition``.
        """
        source = self.published_path("agent", resource_id, version, storage_key=storage_key)
        try:
            config_text = (source / "config.yaml").read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            # Fail closed without echoing the server filesystem path.
            raise StorageValidationError("Agent config is missing or unreadable") from exc
        try:
            raw = yaml.safe_load(config_text) or {}
        except yaml.YAMLError as exc:
            raise StorageValidationError(f"Agent config is invalid: {exc}") from exc
        if not isinstance(raw, dict):
            raise StorageValidationError("Agent config must be a mapping")
        try:
            soul = (source / "SOUL.md").read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            # Keep the historical hard-failure type for update flows while
            # dropping the server path from the client-visible wording.
            raise OSError("Agent SOUL is missing or unreadable") from exc
        return PublishedAgentSource(config=raw, soul=soul)

    def read_skill_definition(self, resource_id: str, path: Path) -> PublishedSkillDefinition | None:
        """One read of the published SKILL.md parsed into skill + read projections.

        Returns None when the file is missing/unreadable or the content does
        not satisfy the SKILL.md contract; callers fail closed on None.
        """
        skill_file = path / SKILL_MD_FILE
        try:
            content = skill_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        skill = parse_skill_text(content, skill_file=skill_file, category=SkillCategory.CUSTOM, relative_path=Path(resource_id))
        if skill is None:
            return None
        metadata = split_frontmatter(content).mapping
        description_zh: str | None = None
        if metadata is not None:
            raw_zh = metadata.get("description_zh")
            if isinstance(raw_zh, str) and raw_zh.strip():
                description_zh = raw_zh.strip()
        return PublishedSkillDefinition(skill=skill, description_zh=description_zh, skill_md=content)
