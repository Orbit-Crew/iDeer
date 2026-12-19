"""HTTP smoke contracts for the resource import surface (T3).

The import endpoints ride ``ResourceImporter`` behind one thin router; these
tests drive the real ASGI router end-to-end (real SQLite persistence, real
``ResourceStorage``) and pin the HTTP contract the import tickets promise:
the preview projects the package without persisting, confirm lands the
owner's private draft, publish lands the first version, the form contract
answers 422, and the deterministic rejections surface as 400/409 — including
the T3 ``ResourceRuntimeError`` mapping that turns invalid agent content into
a 400 instead of an opaque 500.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit tables
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.rbac_models import UserModel, UserRole
from app.gateway.authz import get_current_rbac_user
from app.gateway.routers import resources as resources_router
from deerflow.persistence.base import Base

pytestmark = pytest.mark.no_auto_user

SKILL_MD = "---\nname: smoke-skill\ndescription: Smoke skill.\n---\n\n# Smoke skill\n\nUse the analyzer script.\n"
AGENT_CONFIG = "name: smoke-agent\n"
OWNER_ID = "smoke-owner"


def _skill_zip_bytes() -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("SKILL.md", SKILL_MD)
        bundle.writestr("scripts/analyze.py", "print('analyze')\n")
    return archive.getvalue()


def _agent_archive_bytes(config_text: str = AGENT_CONFIG) -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("config.yaml", config_text)
        bundle.writestr("SOUL.md", "Review carefully.\n")
    return archive.getvalue()


@pytest_asyncio.fixture
async def session_factory(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'import-smoke.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_factory) -> AsyncClient:
    user = UserModel(
        id=OWNER_ID,
        username=f"{OWNER_ID}@test.com",
        role=UserRole.USER,
        department_id="dept-a",
        disabled=False,
    )
    async with session_factory() as session:
        session.add(user)
        await session.commit()

    async def _stub_rbac() -> UserModel:
        return user

    async def _noop_audit(*args, **kwargs) -> None:
        return None

    app = FastAPI()
    app.include_router(resources_router.router)
    app.dependency_overrides[get_current_rbac_user] = _stub_rbac
    monkeypatch.setattr(resources_router, "_factory", lambda: session_factory)
    monkeypatch.setattr(resources_router, "get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    monkeypatch.setattr(resources_router, "record_audit", _noop_audit)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client


def _preview(client: AsyncClient) -> dict:
    return {
        "files": {"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        "data": {"origin": "zip"},
    }


async def _post_preview(client: AsyncClient):
    return await client.post("/api/resources/import/skill/preview", **_preview(client))


@pytest.mark.asyncio
async def test_preview_endpoint_projects_package_over_http(client: AsyncClient, tmp_path: Path) -> None:
    response = await _post_preview(client)

    assert response.status_code == 200
    payload = response.json()
    assert payload["origin"] == "zip"
    assert payload["name"] == "smoke-skill"
    assert payload["description"] == "Smoke skill."
    assert payload["destination"] == {"resource_type": "skill", "visibility": "private", "owner_id": OWNER_ID}
    assert [(item["path"], item["role"]) for item in payload["files"]] == [
        ("SKILL.md", "body"),
        ("scripts/analyze.py", "script"),
    ]
    assert len(payload["package_hash"]) == 64
    # The preview never becomes catalog content.
    skills_root = tmp_path / "resources" / "skills"
    assert not skills_root.exists() or not any(path.is_file() for path in skills_root.rglob("*"))


@pytest.mark.asyncio
async def test_preview_endpoint_rejects_unsupported_origin_with_400(client: AsyncClient) -> None:
    response = await client.post(
        "/api/resources/import/skill/preview",
        files={"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        data={"origin": "exe"},
    )

    assert response.status_code == 400
    assert "Unsupported Skill package origin" in response.json()["detail"]


@pytest.mark.asyncio
async def test_confirm_endpoint_lands_private_draft_over_http(client: AsyncClient, tmp_path: Path) -> None:
    preview = (await _post_preview(client)).json()

    response = await client.post(
        "/api/resources/import/skill/confirm",
        files={"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        data={"origin": "zip", "expected_package_hash": preview["package_hash"]},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["slug"] == "smoke-skill"
    assert payload["visibility"] == "private"
    assert payload["owner_id"] == OWNER_ID
    assert payload["latest_version"] == 0
    assert payload["draft"] == {"revision": 1, "content_hash": preview["package_hash"]}
    draft_dir = tmp_path / "resources" / "skills" / payload["id"] / "draft" / "1"
    assert (draft_dir / "SKILL.md").is_file()


@pytest.mark.asyncio
async def test_confirm_endpoint_rejects_drifted_package_with_400(client: AsyncClient) -> None:
    preview = (await _post_preview(client)).json()
    drifted = io.BytesIO()
    with zipfile.ZipFile(drifted, "w") as bundle:
        bundle.writestr("SKILL.md", SKILL_MD.replace("Smoke", "Drifted"))
        bundle.writestr("scripts/analyze.py", "print('analyze')\n")

    response = await client.post(
        "/api/resources/import/skill/confirm",
        files={"archive": ("smoke-skill.zip", drifted.getvalue(), "application/zip")},
        data={"origin": "zip", "expected_package_hash": preview["package_hash"]},
    )

    assert response.status_code == 400
    assert "does not match the confirmed preview hash" in response.json()["detail"]


@pytest.mark.asyncio
async def test_confirm_endpoint_rejects_malformed_package_hash_with_422(client: AsyncClient) -> None:
    """The confirm form contract (64-hex package hash, 422 on mismatch) survives the importer migration."""
    response = await client.post(
        "/api/resources/import/skill/confirm",
        files={"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        data={"origin": "zip", "expected_package_hash": "not-a-package-hash"},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_confirm_endpoint_duplicate_slug_returns_409(client: AsyncClient) -> None:
    preview = (await _post_preview(client)).json()
    first = await client.post(
        "/api/resources/import/skill/confirm",
        files={"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        data={"origin": "zip", "expected_package_hash": preview["package_hash"]},
    )
    assert first.status_code == 201

    second = await client.post(
        "/api/resources/import/skill/confirm",
        files={"archive": ("smoke-skill.zip", _skill_zip_bytes(), "application/zip")},
        data={"origin": "zip", "expected_package_hash": preview["package_hash"]},
    )
    assert second.status_code == 409


@pytest.mark.asyncio
async def test_import_skill_endpoint_publishes_in_one_call_over_http(client: AsyncClient, tmp_path: Path) -> None:
    response = await client.post(
        "/api/resources/import/skill",
        files={"archive": ("smoke-skill.skill", _skill_zip_bytes(), "application/zip")},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["slug"] == "smoke-skill"
    assert payload["latest_version"] == 1
    version_dir = tmp_path / "resources" / "skills" / payload["id"] / "versions" / "1"
    assert (version_dir / "SKILL.md").is_file()


@pytest.mark.asyncio
async def test_import_agent_endpoint_publishes_in_one_call_over_http(client: AsyncClient, tmp_path: Path) -> None:
    response = await client.post(
        "/api/resources/import/agent",
        files={"archive": ("smoke-agent.zip", _agent_archive_bytes(), "application/zip")},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["slug"] == "smoke-agent"
    assert payload["latest_version"] == 1
    version_dir = tmp_path / "resources" / "agents" / payload["id"] / "versions" / "1"
    assert (version_dir / "config.yaml").is_file()


@pytest.mark.asyncio
async def test_import_agent_endpoint_maps_invalid_config_to_400_over_http(client: AsyncClient) -> None:
    """T3: ResourceRuntimeError (invalid agent content) is a deterministic 400, not an opaque 500."""
    response = await client.post(
        "/api/resources/import/agent",
        files={"archive": ("bad-agent.zip", _agent_archive_bytes("not: yaml: [\n"), "application/zip")},
    )

    assert response.status_code == 400
    assert "Agent config is invalid" in response.json()["detail"]


@pytest.mark.asyncio
async def test_import_agent_endpoint_missing_config_does_not_leak_storage_path_over_http(client: AsyncClient, tmp_path: Path) -> None:
    """An agent archive without config.yaml is a deterministic 400 whose detail
    carries no server filesystem path.

    The unreadable-config branch fails closed on a fixed message; the OSError
    detail (temp extraction path / storage root / file name) stays server-side
    in the exception chain and never reaches the client.
    """
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("SOUL.md", "Review carefully.\n")
    response = await client.post(
        "/api/resources/import/agent",
        files={"archive": ("no-config-agent.zip", archive.getvalue(), "application/zip")},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "Agent config" in detail
    # No server filesystem path may leak through the client-visible detail.
    assert "/tmp/" not in detail
    assert str(tmp_path) not in detail
    assert "config.yaml" not in detail
