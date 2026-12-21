"""Enterprise SKILL.md frontmatter validation.

Migrated from the deleted ``ideer.skills.validation`` module. The upstream
:mod:`deerflow.skills.validation` accepts only the upstream frontmatter key
set, while enterprise Skills additionally carry i18n / governance keys
(``description_zh``, ``visibility``, ``category`` ...). Both the bundled
skills under ``resources/skills/`` and the admin Skill draft editor rely on
the enterprise key set, so the gateway must validate against it.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.agentplatform.resources.skill_parser import SKILL_TEXT_FENCE, parse_allowed_tools
from app.agentplatform.resources.skill_types import SKILL_MD_FILE

# Allowed properties in SKILL.md frontmatter (enterprise superset)
ALLOWED_FRONTMATTER_PROPERTIES = {
    "name",
    "description",
    "description_zh",
    "description_en",
    "license",
    "allowed-tools",
    "metadata",
    "compatibility",
    "version",
    "author",
    "requires-internet",
    "display_name",
    "display_name_en",
    "homepage",
    "visibility",
    "enabled_at",
    "install_method",
    "install_source",
    "name_zh",
    "skill_id",
    "category",
    "icon",
    "permission_notes_zh",
    "permissions",
    "execution-environment",
}


def _validate_skill_frontmatter(skill_dir: Path) -> tuple[bool, str, str | None]:
    """Validate a skill directory's SKILL.md frontmatter.

    Args:
        skill_dir: Path to the skill directory containing SKILL.md.

    Returns:
        Tuple of (is_valid, message, skill_name).
    """
    skill_md = skill_dir / SKILL_MD_FILE
    if not skill_md.is_file():
        return False, f"{SKILL_MD_FILE} not found", None

    try:
        content = skill_md.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as e:
        # A directory member, an unreadable file, or undecodable content is a
        # field-level refusal, not an uncaught 500; the message never carries
        # a local path (same rule as the allowed-tools refusal below).
        return False, f"Cannot read {SKILL_MD_FILE}: {str(e).replace(str(skill_md), SKILL_MD_FILE)}", None
    if not content.startswith("---"):
        return False, "No YAML frontmatter found", None

    # Extract frontmatter
    # The fence is the runtime loader's own contract (SKILL_TEXT_FENCE), so a
    # package this validator accepts can never fail parse_skill_text's fence
    # stage; the former local regex also accepted a closing fence at
    # end-of-file that the loader then rejected (PR #221 review 中-1).
    match = SKILL_TEXT_FENCE.match(content)
    if not match:
        return False, "Invalid frontmatter format", None

    frontmatter_text = match.group(1)

    # Parse YAML frontmatter
    try:
        frontmatter = yaml.safe_load(frontmatter_text)
        if not isinstance(frontmatter, dict):
            return False, "Frontmatter must be a YAML dictionary", None
    except yaml.YAMLError as e:
        return False, f"Invalid YAML in frontmatter: {e}", None

    # Check for unexpected properties
    unexpected_keys = set(frontmatter.keys()) - ALLOWED_FRONTMATTER_PROPERTIES
    if unexpected_keys:
        return False, f"Unexpected key(s) in SKILL.md frontmatter: {', '.join(sorted(unexpected_keys))}", None

    # Check required fields
    if "name" not in frontmatter:
        return False, "Missing 'name' in frontmatter", None
    if "description" not in frontmatter:
        return False, "Missing 'description' in frontmatter", None

    # Validate name
    name = frontmatter.get("name", "")
    if not isinstance(name, str):
        return False, f"Name must be a string, got {type(name).__name__}", None
    name = name.strip()
    if not name:
        return False, "Name cannot be empty", None

    # Check naming convention (hyphen-case: lowercase with hyphens)
    if not re.match(r"^[a-z0-9-]+$", name):
        return False, f"Name '{name}' should be hyphen-case (lowercase letters, digits, and hyphens only)", None
    if name.startswith("-") or name.endswith("-") or "--" in name:
        return False, f"Name '{name}' cannot start/end with hyphen or contain consecutive hyphens", None
    if len(name) > 64:
        return False, f"Name is too long ({len(name)} characters). Maximum is 64 characters.", None

    # Validate description
    description = frontmatter.get("description", "")
    if not isinstance(description, str):
        return False, f"Description must be a string, got {type(description).__name__}", None
    description = description.strip()
    # The runtime loader (parse_skill_text) drops a Skill whose description is
    # blank, so accepting one here would publish a Skill that never loads
    # again — same contract as upstream deerflow.skills.validation.
    if not description:
        return False, "Description cannot be empty", None
    if "<" in description or ">" in description:
        return False, "Description cannot contain angle brackets (< or >)", None
    if len(description) > 1024:
        return False, f"Description is too long ({len(description)} characters). Maximum is 1024 characters.", None

    try:
        parse_allowed_tools(frontmatter.get("allowed-tools"), skill_md)
    except ValueError as e:
        return False, str(e).replace(str(skill_md), SKILL_MD_FILE), None

    # Issue 122: a declared execution environment is validated at draft/import
    # time so an unusable declaration can never enter the catalog. A Skill
    # without the key is unchanged; enforcement of "scripts need a
    # declaration" happens where execution is requested.
    from app.agentplatform.resources.skill_environment import SkillEnvironmentError, parse_execution_environment

    try:
        parse_execution_environment(frontmatter.get("execution-environment"))
    except SkillEnvironmentError as e:
        return False, str(e).replace(str(skill_md), SKILL_MD_FILE), None

    return True, "Skill is valid!", name
