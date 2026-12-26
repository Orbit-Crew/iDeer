import logging
from typing import Protocol

from deerflow.skills.types import Skill

logger = logging.getLogger(__name__)


class NamedTool(Protocol):
    name: str


# Framework built-ins that remain available even when a frozen skill declares
# allowed-tools. They support controlled file/review/discovery workflows rather
# than extending the frozen skill's own business-tool authority.
# In particular, promotion through tool_search does not restore a tool removed
# by frozen eager filtering, and describe_skill only returns catalog metadata.
ALWAYS_AVAILABLE_BUILTIN_TOOL_NAMES = frozenset(
    {
        "describe_skill",
        "read_file",
        "review_skill_package",
        "tool_search",
    }
)


def allowed_tool_names_for_skills(skills: list[Skill]) -> set[str] | None:
    """Return the union of skill tool permissions.

    None means allow-all behavior. It is returned when no skills are loaded or
    when any bound skill leaves allowed-tools undeclared (None), so a narrow
    skill cannot strip tools needed by unrestricted sibling skills on the same
    agent. When every loaded skill explicitly declares allowed-tools, returns
    the union of those declarations (possibly an empty set).
    """
    if not skills:
        return None

    allowed: set[str] = set()
    for skill in skills:
        if skill.allowed_tools is None:
            return None
        if not skill.allowed_tools:
            logger.info("Skill %s declared empty allowed-tools", skill.name)
        allowed.update(skill.allowed_tools)

    return allowed


def filter_tools_by_skill_allowed_tools[ToolT: NamedTool](
    tools: list[ToolT],
    skills: list[Skill],
    *,
    always_allowed_tool_names: set[str] | frozenset[str] = frozenset(),
) -> list[ToolT]:
    allowed = allowed_tool_names_for_skills(skills)
    if allowed is None:
        return tools

    allowed_with_framework_tools = allowed | set(always_allowed_tool_names)
    return [tool for tool in tools if tool.name in allowed_with_framework_tools]
