"""Stable, fail-closed provisioning for manifest-declared bundled resources."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.storage import ResourceStorage


@dataclass(frozen=True)
class BundledResource:
    id: str
    type: str
    slug: str
    display_name: str
    visibility: str
    source: str
    system_owned: bool = False


@dataclass(frozen=True)
class BundledManifest:
    schema_version: int
    resources: tuple[BundledResource, ...]


@dataclass(frozen=True)
class BundledSeedReport:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0


def load_bundled_manifest(path: str | Path) -> BundledManifest:
    manifest_path = Path(path)
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ValueError("Bundled resource manifest must use schema_version 1")
    values = raw.get("resources")
    if not isinstance(values, list):
        raise ValueError("Bundled resource manifest resources must be a list")
    resources: list[BundledResource] = []
    ids: set[str] = set()
    identities: set[tuple[str, str]] = set()
    for raw_item in values:
        if not isinstance(raw_item, dict):
            raise ValueError("Bundled resource entries must be objects")
        system_owned = raw_item.get("system_owned", False)
        if not isinstance(system_owned, bool):
            raise ValueError(f"Invalid bundled resource system_owned: {raw_item.get('slug', '')}")
        item = BundledResource(
            id=str(raw_item.get("id", "")),
            type=str(raw_item.get("type", "")),
            slug=str(raw_item.get("slug", "")),
            display_name=str(raw_item.get("display_name", "")),
            visibility=str(raw_item.get("visibility", "")),
            source=str(raw_item.get("source", "")),
            system_owned=system_owned,
        )
        try:
            canonical_id = str(uuid.UUID(item.id))
        except ValueError as exc:
            raise ValueError(f"Invalid bundled resource UUID: {item.id}") from exc
        if canonical_id != item.id:
            raise ValueError(f"Bundled resource UUID is not canonical: {item.id}")
        if item.type not in {"skill", "agent", "workflow"}:
            raise ValueError(f"Invalid bundled resource type: {item.type}")
        if item.visibility not in {"private", "public"}:
            raise ValueError(f"Invalid bundled resource visibility: {item.visibility}")
        if not item.slug or len(item.slug) > 128:
            raise ValueError("Bundled resource slug is empty or too long")
        if not item.display_name or len(item.display_name) > 255:
            raise ValueError(f"Bundled resource display_name is empty or too long: {item.slug}")
        relative = PurePosixPath(item.source)
        if relative.is_absolute() or ".." in relative.parts or "\\" in item.source:
            raise ValueError(f"Invalid bundled resource source: {item.source}")
        if item.id in ids or (item.type, item.slug) in identities:
            raise ValueError(f"Duplicate bundled resource identity: {item.type}/{item.slug}")
        ids.add(item.id)
        identities.add((item.type, item.slug))
        resources.append(item)
    return BundledManifest(schema_version=1, resources=tuple(resources))


def _database_hash(content: dict) -> str:
    return canonical_json_hash(content)


async def seed_bundled_resources(
    session_factory,
    storage: ResourceStorage,
    *,
    manifest_path: str | Path,
    source_root: str | Path,
    owner_id: str,
    conflict_policy: str = "keep",
) -> BundledSeedReport:
    """Publish one immutable canonical version for every manifest entry.

    Thin compatibility wrapper: the seed pipeline lives on
    ``ResourceImporter.seed_manifest``, which keeps the batched
    single-transaction catalog semantics and the shared deterministic-failure
    cleanup. The manifest schema stays in this module (importers import it
    from here) so the public symbols keep their historical home without a
    circular module-level import — the importer is therefore resolved lazily.

    conflict_policy controls what happens when a bundled resource was
    modified after install (its latest version is no longer the bundled
    original): "keep" skips the bundled update, "override" publishes the
    bundled content as a new version.
    """
    from app.agentplatform.resources.importer import ResourceImporter

    importer = ResourceImporter(storage, session_factory=session_factory)
    return await importer.seed_manifest(
        manifest_path=manifest_path,
        source_root=source_root,
        owner_id=owner_id,
        conflict_policy=conflict_policy,
    )
