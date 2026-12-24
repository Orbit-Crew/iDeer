"""Validate every bundled SKILL.md under skills/public/.

Catches regressions like #2443 — a SKILL.md whose YAML front-matter fails to
parse (e.g. an unquoted description containing a colon, which YAML interprets
as a nested mapping). Each bundled skill is checked individually so the
failure message identifies the exact file.
"""

from pathlib import Path

import pytest

from deerflow.skills.package_paths import is_eval_fixture_skill_md
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.validation import _validate_skill_frontmatter

SKILLS_PUBLIC_DIR = Path(__file__).resolve().parents[2] / "skills" / "public"
# The vercel-deploy skill is canonical under resources/skills/ (PATH_POLICY
# #9/#10 dropped the skills/public landing-zone copies in the v2.2.0 merge),
# so its mounted-path regression loads the canonical tree instead.
RESOURCES_SKILLS_DIR = Path(__file__).resolve().parents[2] / "resources" / "skills"


BUNDLED_SKILL_DIRS = sorted(p.parent for p in SKILLS_PUBLIC_DIR.rglob("SKILL.md") if not is_eval_fixture_skill_md(p.relative_to(SKILLS_PUBLIC_DIR)))


@pytest.mark.parametrize(
    "skill_dir",
    BUNDLED_SKILL_DIRS,
    ids=lambda p: str(p.relative_to(SKILLS_PUBLIC_DIR)),
)
def test_bundled_skill_frontmatter_is_valid(skill_dir: Path) -> None:
    valid, msg, name = _validate_skill_frontmatter(skill_dir)
    assert valid, f"{skill_dir.relative_to(SKILLS_PUBLIC_DIR)}: {msg}"
    assert name, f"{skill_dir.relative_to(SKILLS_PUBLIC_DIR)}: no name extracted"
    assert name == skill_dir.name, f"{skill_dir.relative_to(SKILLS_PUBLIC_DIR)}: frontmatter name {name!r} must match directory name {skill_dir.name!r}"


def test_skills_public_dir_has_skills() -> None:
    assert BUNDLED_SKILL_DIRS, f"no SKILL.md found under {SKILLS_PUBLIC_DIR}"


def test_vercel_deploy_commands_use_the_mounted_script_path() -> None:
    skills = get_or_new_skill_storage(skills_path=str(RESOURCES_SKILLS_DIR)).load_skills(enabled_only=False)
    skill = next(skill for skill in skills if skill.name == "vercel-deploy")
    mounted_script = f"{skill.get_container_path()}/scripts/deploy.sh"
    content = skill.skill_file.read_text(encoding="utf-8")

    assert content.count(mounted_script) == 4
    assert content.count("deploy.sh") == content.count(mounted_script)


def test_runtime_registry_excludes_skill_reviewer_eval_fixtures() -> None:
    skills = get_or_new_skill_storage(skills_path=SKILLS_PUBLIC_DIR.parent).load_skills(enabled_only=False)
    names = {skill.name for skill in skills}

    assert "skill-reviewer" in names
    assert all("evals/fixtures" not in skill.skill_file.as_posix() for skill in skills)


# --- Local iDeer regressions merged from backend/tests/unit/skills/test_skills_bundled.py (Decision 3 Wave 4-d) ---


def test_runtime_registry_excludes_eval_fixture_skills(tmp_path: Path) -> None:
    """Nested ``evals/fixtures`` SKILL.md files must never register as skills.

    The registry walks the whole ``public/`` tree, so a fixture package nested
    under an owner skill's ``evals/fixtures/`` is physically present; the
    storage must filter it out by path rather than by trust in the tree shape.
    """
    skills_root = tmp_path / "skills"
    owner = skills_root / "public" / "fixture-owner"
    (owner / "evals" / "fixtures" / "blocked").mkdir(parents=True)
    (owner / "SKILL.md").write_text(
        "---\nname: fixture-owner\ndescription: Owner skill that must register.\n---\n",
        encoding="utf-8",
    )
    (owner / "evals" / "fixtures" / "blocked" / "SKILL.md").write_text(
        "---\nname: blocked-fixture\ndescription: Nested fixture skill that must not register.\n---\n",
        encoding="utf-8",
    )

    skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)
    names = {skill.name for skill in skills}

    assert "fixture-owner" in names
    assert "blocked-fixture" not in names
    assert all("evals/fixtures" not in skill.skill_file.as_posix() for skill in skills)
