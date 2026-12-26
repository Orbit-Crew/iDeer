#!/usr/bin/env python3
"""Provision manifest-declared bundled resources into the canonical catalog."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path


def build_active_super_admin_query():
    """Return a backend-agnostic query for one active super admin user id."""
    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel, UserRole

    return (
        select(UserModel.id)
        .where(
            UserModel.role == UserRole.SUPER_ADMIN,
            UserModel.disabled.is_not(True),
        )
        .limit(1)
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Seed stable-UUID bundled Skill, Agent, and Workflow resources.",
    )
    parser.add_argument(
        "--manifest",
        default=str(root / "bundled-resources.json"),
    )
    parser.add_argument("--source-root", default=str(root))
    parser.add_argument(
        "--owner",
        default=None,
        help="Existing system/super-admin user id used as the immutable FK owner. When omitted, the active super admin is resolved automatically.",
    )
    parser.add_argument(
        "--print-super-admin-id",
        action="store_true",
        help="Print one active super-admin user id from the configured database (SQLite or PostgreSQL) and exit without seeding.",
    )
    parser.add_argument(
        "--conflict-policy",
        choices=("keep", "override"),
        default="keep",
        help="How to handle bundled resources modified after install: 'keep' (default) skips the bundled update, 'override' publishes the bundled content as a new version.",
    )
    return parser.parse_args(argv)


async def _seed(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel
    from app.agentplatform.resources.bundled import seed_bundled_resources
    from app.agentplatform.resources.storage import ResourceStorage
    from deerflow.config import get_app_config, get_paths
    from deerflow.persistence.engine import (
        close_engine,
        get_session_factory,
        init_engine_from_config,
    )

    config = get_app_config()
    await init_engine_from_config(config.database)
    try:
        factory = get_session_factory()
        if factory is None:
            print("Error: persistence engine is not initialized", file=sys.stderr)
            return 1
        if args.print_super_admin_id:
            async with factory() as session:
                admin_id = (await session.execute(build_active_super_admin_query())).scalar_one_or_none()
            if admin_id is not None:
                print(admin_id)
            return 0

        manifest_path = Path(args.manifest).resolve()
        source_root = Path(args.source_root).resolve()
        if not manifest_path.is_file():
            print(f"Error: bundled resource manifest not found: {manifest_path}", file=sys.stderr)
            return 1

        owner_id = args.owner
        async with factory() as session:
            if owner_id is not None:
                owner_exists = await session.scalar(select(UserModel.id).where(UserModel.id == owner_id))
                if owner_exists is None:
                    print(f"Error: bundled resource owner does not exist: {owner_id}", file=sys.stderr)
                    return 1
            else:
                owner_id = (await session.execute(build_active_super_admin_query())).scalar_one_or_none()
                if owner_id is None:
                    print("Error: no active super admin found in runtime DB", file=sys.stderr)
                    return 1

        report = await seed_bundled_resources(
            factory,
            ResourceStorage(
                get_paths().base_dir,
                allow_scanned_executables=True,
            ),
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id=str(owner_id),
            conflict_policy=args.conflict_policy,
        )
    except Exception as exc:
        print(f"Error: bundled resource seed failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await close_engine()
    print(f"Bundled resources created: {report.created}")
    print(f"Bundled resources updated: {report.updated}")
    print(f"Bundled resources unchanged: {report.unchanged}")
    print(f"Bundled resources skipped: {report.skipped}")
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_seed(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
