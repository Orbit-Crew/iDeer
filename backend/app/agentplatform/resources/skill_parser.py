"""SKILL.md front-matter parser for AgentPlatform canonical skills.

Migrated from ``deerflow.skills.parser`` (P7) unchanged except for the import
source: the enterprise :class:`Skill` model lives in
:mod:`app.agentplatform.resources.skill_types`. The upstream
``deerflow.skills.parser`` returns a frozen Skill without the governance
fields canonical resource loading must attach, so it is not a drop-in.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.agentplatform.resources.skill_types import SKILL_MD_FILE, Skill, SkillCategory
from deerflow.skills.parser import parse_allowed_tools as _harness_parse_allowed_tools

logger = logging.getLogger(__name__)

# The fence contract shared by published-read projections (router summaries,
# skill environment/package readers). Deliberately without a trailing-newline
# requirement so a fence that ends the file still matches.
_FRONTMATTER_FENCE = re.compile(r"\A---\s*\n(.*?)\n---", re.DOTALL)

# The runtime loader's fence contract (parse_skill_text): opening ``---``
# fence, the YAML block, and a closing ``---`` fence followed by a newline.
# The import-time front-matter validator shares this exact pattern so a
# package that validates can never fail the loader's fence stage — when the
# two contracts drifted apart, a closing fence at end-of-file validated but
# then failed every runtime read (PR #221 review 中-1).
SKILL_TEXT_FENCE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass(frozen=True)
class FrontmatterBlock:
    """The leading ``---`` YAML fence of one document, if any.

    ``body`` is the content after the fence (the full content when no fence
    matched); ``yaml_error`` marks a fence whose metadata failed to parse;
    ``mapping`` is the parsed metadata when it is a YAML mapping, else None.
    """

    matched: bool
    yaml_error: bool
    metadata: object
    body: str

    @property
    def mapping(self) -> dict | None:
        return self.metadata if isinstance(self.metadata, dict) else None


def split_frontmatter(content: str) -> FrontmatterBlock:
    """Split the leading frontmatter fence without skill-specific semantics.

    One regex owns the fence contract for published reads: summary projections
    and the execution-environment/package readers share it so a fence that
    parses for one reader cannot silently differ for another.
    """
    match = _FRONTMATTER_FENCE.match(content)
    if match is None:
        return FrontmatterBlock(matched=False, yaml_error=False, metadata=None, body=content)
    body = content[match.end() :]
    try:
        metadata = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return FrontmatterBlock(matched=True, yaml_error=True, metadata=None, body=body)
    return FrontmatterBlock(matched=True, yaml_error=False, metadata=metadata, body=body)


def parse_allowed_tools(raw: object, skill_file: Path) -> list[str] | None:
    """Parse the optional allowed-tools frontmatter field.

    Returns None when the field is omitted. Accepts only a YAML sequence of
    strings (including an empty list for explicit no-tool skills); scalar
    strings and other non-list values are rejected to preserve the enterprise
    import API contract (Ticket 42). Delegates element validation and portable
    alias normalization to :func:`deerflow.skills.parser.parse_allowed_tools`.
    Raises ValueError for malformed values.
    """
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError(f"allowed-tools in {skill_file} must be a list of strings")
    parsed = _harness_parse_allowed_tools(raw, skill_file)
    return None if parsed is None else list(parsed)


def parse_skill_file(skill_file: Path, category: SkillCategory, relative_path: Path | None = None) -> Skill | None:
    """Parse a SKILL.md file and extract metadata.

    Args:
        skill_file: Path to the SKILL.md file.
        category: Category of the skill.
        relative_path: Relative path from the category root to the skill
            directory.  Defaults to the skill directory name when omitted.

    Returns:
        Skill object if parsing succeeds, None otherwise.
    """
    if not skill_file.exists() or skill_file.name != SKILL_MD_FILE:
        return None

    try:
        content = skill_file.read_text(encoding="utf-8")
        return parse_skill_text(content, skill_file=skill_file, category=category, relative_path=relative_path)
    except Exception:
        logger.exception("Unexpected error parsing skill file %s", skill_file)
        return None


def parse_skill_text(content: str, *, skill_file: Path, category: SkillCategory, relative_path: Path | None = None) -> Skill | None:
    """Parse already-read SKILL.md content into a Skill.

    ``skill_file`` names the source for diagnostics and the parsed skill's
    file pointers; the content is parsed exactly as :func:`parse_skill_file`
    would parse the file's bytes. Returns None when the content does not
    satisfy the SKILL.md contract (missing fence, invalid YAML or mapping,
    missing name/description, malformed allowed-tools).
    """
    try:
        # Extract YAML front-matter block between leading ``---`` fences.
        front_matter_match = SKILL_TEXT_FENCE.match(content)
        if not front_matter_match:
            return None

        front_matter_text = front_matter_match.group(1)

        try:
            metadata = yaml.safe_load(front_matter_text)
        except yaml.YAMLError as exc:
            logger.error("Invalid YAML front-matter in %s: %s", skill_file, exc)
            return None

        if not isinstance(metadata, dict):
            logger.error("Front-matter in %s is not a YAML mapping", skill_file)
            return None

        # Extract required fields.  Both must be non-empty strings.
        name = metadata.get("name")
        description = metadata.get("description")

        if not name or not isinstance(name, str):
            return None
        if not description or not isinstance(description, str):
            return None

        # Normalise: strip surrounding whitespace that YAML may preserve.
        name = name.strip()
        description = description.strip()

        if not name or not description:
            return None

        license_text = metadata.get("license")
        if license_text is not None:
            license_text = str(license_text).strip() or None

        try:
            allowed_tools = parse_allowed_tools(metadata.get("allowed-tools"), skill_file)
        except ValueError as exc:
            logger.error("Invalid allowed-tools in %s: %s", skill_file, exc)
            return None

        requires_internet = bool(metadata.get("requires-internet", False))

        return Skill(
            name=name,
            description=description,
            license=license_text,
            skill_dir=skill_file.parent,
            skill_file=skill_file,
            relative_path=relative_path or Path(skill_file.parent.name),
            category=category,
            allowed_tools=allowed_tools,
            enabled=True,  # Actual state comes from the extensions config file.
            requires_internet=requires_internet,
        )

    except Exception:
        logger.exception("Unexpected error parsing skill file %s", skill_file)
        return None
