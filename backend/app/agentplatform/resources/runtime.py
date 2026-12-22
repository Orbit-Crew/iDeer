"""Fail-closed loading of immutable canonical resources for a frozen Run."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agentplatform.rbac_models import ResourceVisibility
from app.agentplatform.resource_models import Resource, ResourceDependency, ResourceVersion, RunResourceSnapshot
from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.published_reader import PublishedResourceReader, ResourceRuntimeError, load_validated_agent_definition
from app.agentplatform.resources.skill_types import Skill
from app.agentplatform.resources.storage import ResourceStorage, StorageValidationError
from app.agentplatform.tool_adapter import effective_tool_groups
from deerflow.config.agents_config import AgentConfig


@dataclass(frozen=True)
class CanonicalAgentDefinition:
    resource_id: str
    version: int
    content_hash: str
    path: Path
    config: AgentConfig
    soul: str
    knowledge_resource_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CanonicalWorkflowDefinition:
    resource_id: str
    version: int
    content_hash: str
    content: dict


@dataclass(frozen=True)
class CanonicalSkillDefinition:
    resource_id: str
    version: int
    content_hash: str
    skill: Skill


def intersect_tool_groups(
    declared_groups: list[str] | None,
    runner_allowed_groups: frozenset[str] | None,
) -> list[str] | None:
    """Thin alias of :func:`app.agentplatform.tool_adapter.effective_tool_groups`.

    Candidate #5 (T5) collapsed the duplicated tool-group intersection rule
    into the ToolAssembler seam; this entry point keeps the historical
    resource-runtime name (and its ``__module__``) stable while delegating
    every call to the seam's single implementation.
    """
    return effective_tool_groups(declared_groups, runner_allowed_groups)


def resource_memory_key(runner_id: str, agent_resource_id: str) -> tuple[str, str]:
    return runner_id, agent_resource_id


def _translate_requested_skills_to_names(
    config: AgentConfig,
    definitions: list[CanonicalSkillDefinition],
) -> None:
    """Translate the in-memory ``config.skills`` from resource UUIDs to skill names.

    Bundled seeding and draft saves normalize declared skills to resource UUIDs
    before the frozen config is written, but every downstream consumer of
    ``config.skills`` (prompt ``<available_skills>`` rendering, skill activation
    whitelist, thread skill projection) matches by skill name. Translation runs
    on the in-memory copy only — the frozen config on disk and the
    ResourceVersion-pinned snapshot stay untouched. Entries that are already
    skill names (legacy agents, previously translated configs) pass through
    unchanged, which makes the translation idempotent.
    """
    if not config.skills:
        return
    names_by_resource_id = {definition.resource_id: definition.skill.name for definition in definitions}
    config.skills = [names_by_resource_id.get(entry, entry) for entry in config.skills]


def _json_hash(content: dict) -> str:
    return canonical_json_hash(content)


class CanonicalResourceLoader:
    def __init__(self, session: AsyncSession, storage: ResourceStorage) -> None:
        self.session = session
        self.storage = storage
        self._reader = PublishedResourceReader(storage)

    async def _frozen_version(
        self,
        run_id: str,
        resource_id: str,
        *,
        expected_type: str,
    ) -> tuple[Resource, ResourceVersion, RunResourceSnapshot]:
        snapshot = (
            await self.session.execute(
                select(RunResourceSnapshot).where(
                    RunResourceSnapshot.run_id == run_id,
                    RunResourceSnapshot.resource_id == resource_id,
                )
            )
        ).scalar_one_or_none()
        if snapshot is None:
            raise ResourceRuntimeError(f"Run {run_id} has no snapshot for resource {resource_id}")
        resource = await self.session.get(Resource, resource_id)
        if resource is None or resource.type != expected_type:
            raise ResourceRuntimeError(f"Snapshot resource {resource_id} is not a {expected_type}")
        # Deliberate asymmetry (decision 2026-10-15 product-semantics package,
        # item 02-L6): suspension is a reversible governance action that must
        # stop in-flight runs immediately; archive is terminal but only blocks
        # new usage (closure resolution is active-only), so a run already
        # holding a frozen snapshot still completes against the hash-verified
        # version it started with.
        if resource.lifecycle_status == "suspended":
            raise ResourceRuntimeError(f"Resource {resource_id} is suspended")
        version = (
            await self.session.execute(
                select(ResourceVersion).where(
                    ResourceVersion.resource_id == resource.id,
                    ResourceVersion.version == snapshot.version,
                )
            )
        ).scalar_one_or_none()
        if version is None:
            raise ResourceRuntimeError(f"Frozen resource version {resource.id}@{snapshot.version} is missing")
        if version.content_hash != snapshot.content_hash:
            raise ResourceRuntimeError(f"Frozen resource hash differs from snapshot for {resource.id}")
        return resource, version, snapshot

    async def load_agent(self, run_id: str, resource_id: str) -> CanonicalAgentDefinition:
        resource, version, _snapshot = await self._frozen_version(run_id, resource_id, expected_type="agent")
        try:
            path = self._reader.published_path("agent", resource.id, version.version, storage_key=version.storage_key)
        except StorageValidationError as exc:
            raise ResourceRuntimeError(f"Agent version has invalid storage key: {version.storage_key}") from exc
        try:
            inspected = self._reader.inspect_published("agent", path)
        except (OSError, StorageValidationError) as exc:
            raise ResourceRuntimeError(f"Agent version content is invalid: {exc}") from exc
        if inspected.content_hash != version.content_hash:
            raise ResourceRuntimeError(f"Agent version hash mismatch for {resource.id}@{version.version}")
        config, soul = load_validated_agent_definition(path, fallback_name=resource.slug)
        knowledge_resource_ids = frozenset(
            (
                await self.session.execute(
                    select(Resource.id)
                    .join(ResourceDependency, ResourceDependency.target_resource_id == Resource.id)
                    .where(
                        ResourceDependency.source_resource_id == resource.id,
                        Resource.type == "knowledge_base",
                    )
                )
            ).scalars()
        )
        return CanonicalAgentDefinition(
            resource_id=resource.id,
            version=version.version,
            content_hash=version.content_hash,
            path=path,
            config=config,
            soul=soul,
            knowledge_resource_ids=knowledge_resource_ids,
        )

    async def load_workflow(self, run_id: str, resource_id: str) -> CanonicalWorkflowDefinition:
        resource, version, _snapshot = await self._frozen_version(run_id, resource_id, expected_type="workflow")
        if version.content is None or _json_hash(version.content) != version.content_hash:
            raise ResourceRuntimeError(f"Workflow version hash mismatch for {resource.id}@{version.version}")
        return CanonicalWorkflowDefinition(
            resource_id=resource.id,
            version=version.version,
            content_hash=version.content_hash,
            content=version.content,
        )

    async def load_skill(self, run_id: str, resource_id: str) -> CanonicalSkillDefinition:
        resource, version, _snapshot = await self._frozen_version(run_id, resource_id, expected_type="skill")
        try:
            path = self._reader.published_path("skill", resource.id, version.version, storage_key=version.storage_key)
        except StorageValidationError as exc:
            raise ResourceRuntimeError(f"Skill version has invalid storage key: {version.storage_key}") from exc
        try:
            inspected = self._reader.inspect_published("skill", path)
        except (OSError, StorageValidationError) as exc:
            raise ResourceRuntimeError(f"Skill version content is invalid: {exc}") from exc
        if inspected.content_hash != version.content_hash:
            raise ResourceRuntimeError(f"Skill version hash mismatch for {resource.id}@{version.version}")
        definition = self._reader.read_skill_definition(resource.id, path)
        if definition is None:
            raise ResourceRuntimeError(f"Skill definition is invalid for {resource.id}@{version.version}")
        skill = definition.skill
        from app.agentplatform.skills.storage import is_skill_blocked_offline

        if is_skill_blocked_offline(requires_internet=skill.requires_internet):
            raise ResourceRuntimeError(f"Skill {resource.slug} requires internet access and is unavailable in offline mode")
        skill.enabled = True
        skill.visibility = ResourceVisibility(resource.visibility)
        skill.owner_id = resource.owner_id
        skill.department_id = resource.scope_department_id
        return CanonicalSkillDefinition(
            resource_id=resource.id,
            version=version.version,
            content_hash=version.content_hash,
            skill=skill,
        )

    async def load_agent_skill_definitions(
        self,
        run_id: str,
        agent_resource_id: str,
        *,
        definition: CanonicalAgentDefinition | None = None,
    ) -> list[CanonicalSkillDefinition]:
        # T3: callers that already loaded the Agent pass it in so the
        # definition (inspect + hash + parse) happens exactly once per Run.
        if definition is None:
            definition = await self.load_agent(run_id, agent_resource_id)
        targets = list(
            (
                await self.session.execute(
                    select(Resource)
                    .join(ResourceDependency, ResourceDependency.target_resource_id == Resource.id)
                    .where(
                        ResourceDependency.source_resource_id == agent_resource_id,
                        Resource.type == "skill",
                    )
                    .order_by(Resource.slug, Resource.id)
                )
            ).scalars()
        )
        by_slug = {target.slug: target for target in targets}
        by_id = {target.id: target for target in targets}

        def _match(name: str) -> Resource | None:
            return by_id.get(name) or by_slug.get(name)

        requested = definition.config.skills
        selected = targets if requested is None else [target for name in requested if (target := _match(name)) is not None]
        missing = [] if requested is None else [name for name in requested if _match(name) is None]
        if missing:
            raise ResourceRuntimeError(f"Agent {agent_resource_id} has unresolved Skill dependencies: {', '.join(missing)}")
        from app.agentplatform.config.network_mode import is_offline
        from app.agentplatform.skills.storage import is_skill_blocked_offline

        offline = is_offline()
        if offline and selected:
            summaries = await asyncio.to_thread(
                lambda: {target.id: self._reader.summarize(target) for target in selected},
            )
            selected = [target for target in selected if not is_skill_blocked_offline(requires_internet=summaries[target.id].requires_internet)]
        definitions = [await self.load_skill(run_id, target.id) for target in selected]
        _translate_requested_skills_to_names(definition.config, definitions)
        if offline and definition.config.skills:
            allowed_names = {value.skill.name for value in definitions}
            definition.config.skills = [name for name in definition.config.skills if name in allowed_names]
        return definitions

    async def load_agent_skills(self, run_id: str, agent_resource_id: str) -> list[Skill]:
        definitions = await self.load_agent_skill_definitions(run_id, agent_resource_id)
        return [definition.skill for definition in definitions]
