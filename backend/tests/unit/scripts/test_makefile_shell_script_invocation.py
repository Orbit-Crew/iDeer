"""Regression test keeping repo shell scripts callable without the executable bit.

The root ``Makefile`` drives every shell script under ``scripts/`` through the
``RUN_SHELL_SCRIPT`` variable. On Windows that variable is the Git Bash shim; on
POSIX it used to expand to nothing, so recipes invoked the script directly::

    make: ./scripts/docker.sh: Permission denied
    make: *** [Makefile:181: docker-start] Error 127

Git tracks the executable bit, so a normal ``git clone`` is fine. It is lost in
the working tree whenever the checkout does not carry POSIX modes: source zip or
tarball downloads from the Releases/Code page, ``core.fileMode=false`` clones,
and non-POSIX filesystems (some Windows/WSL and network mounts). Nothing in the
repository can restore the bit for those users.

Naming the interpreter removes the dependency entirely -- ``bash ./x.sh`` ignores
the mode. Every script under ``scripts/`` uses ``#!/usr/bin/env bash``, so a
single ``$(BASH)`` default is correct for all of them, and the Windows branch is
untouched.

This test pins both halves of the invariant: no recipe may invoke a shell script
bare, and the POSIX definition of ``RUN_SHELL_SCRIPT`` must name an interpreter.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
MAKEFILE = REPO_ROOT / "Makefile"

# A recipe line is a tab-indented command, optionally silenced with "@".
_RECIPE_SHELL_SCRIPT = re.compile(r"^\t@?(?P<command>.*\./scripts/[\w.-]+\.sh.*)$")


def _recipe_lines_invoking_shell_scripts() -> list[tuple[int, str]]:
    lines = MAKEFILE.read_text(encoding="utf-8").splitlines()
    found = []
    for number, line in enumerate(lines, start=1):
        match = _RECIPE_SHELL_SCRIPT.match(line)
        if match:
            found.append((number, match.group("command")))
    return found


def test_makefile_never_invokes_shell_scripts_bare() -> None:
    """Every ``scripts/*.sh`` recipe goes through an interpreter variable."""
    invocations = _recipe_lines_invoking_shell_scripts()
    assert invocations, "expected the Makefile to invoke scripts/*.sh somewhere"

    bare = [f"Makefile:{number}: {command}" for number, command in invocations if not command.startswith("$(RUN_SHELL_SCRIPT)")]
    assert not bare, "these recipes invoke a shell script without an interpreter, so they fail with 'Permission denied' in checkouts that lost the executable bit; prefix them with $(RUN_SHELL_SCRIPT):\n  " + "\n  ".join(bare)


def test_posix_run_shell_script_names_an_interpreter() -> None:
    """The non-Windows branch must expand to an interpreter, not to nothing."""
    text = MAKEFILE.read_text(encoding="utf-8")

    assert re.search(r"^BASH \?= bash$", text, re.MULTILINE), "expected 'BASH ?= bash' so operators can override the interpreter"

    assignments = re.findall(r"^\s*RUN_SHELL_SCRIPT\s*=\s*(.*)$", text, re.MULTILINE)
    assert len(assignments) == 2, f"expected one RUN_SHELL_SCRIPT definition per platform branch, got {assignments}"
    windows, posix = assignments
    assert "run-with-git-bash.cmd" in windows, windows
    assert posix.strip() == "$(BASH)", f"the POSIX branch must name an interpreter; an empty value makes recipes depend on the executable bit, got {posix!r}"


SCRIPTS_DIR = REPO_ROOT / "scripts"

_SERVE_MODE_FLAG = re.compile(r"--(?:dev|prod|daemon)\b")


def test_start_daemon_wrapper_uses_production_mode() -> None:
    """The compatibility wrapper must agree with the Makefile target."""
    makefile_text = MAKEFILE.read_text(encoding="utf-8")
    target = re.search(r"^start-daemon:\s*\n(?P<recipe>(?:\t.*\n)+)", makefile_text, re.MULTILINE)
    assert target is not None, "expected a start-daemon target in the Makefile"

    makefile_invocations = [line for line in target.group("recipe").splitlines() if "./scripts/serve.sh" in line]
    assert len(makefile_invocations) == 1, f"expected one serve.sh invocation in start-daemon, got {makefile_invocations}"

    wrapper_text = (SCRIPTS_DIR / "start-daemon.sh").read_text(encoding="utf-8")
    wrapper_invocations = [line for line in wrapper_text.splitlines() if not line.lstrip().startswith("#") and "scripts/serve.sh" in line]
    assert len(wrapper_invocations) == 1, f"expected one serve.sh invocation in start-daemon.sh, got {wrapper_invocations}"

    makefile_flags = _SERVE_MODE_FLAG.findall(makefile_invocations[0])
    wrapper_flags = _SERVE_MODE_FLAG.findall(wrapper_invocations[0])

    assert makefile_flags == ["--prod", "--daemon"], f"start-daemon must select production daemon mode, got {makefile_flags}"
    assert wrapper_flags == makefile_flags, f"start-daemon.sh mode {wrapper_flags} differs from the Makefile target {makefile_flags}"
    assert '"$@"' in wrapper_invocations[0], "the compatibility wrapper must pass optional arguments through to serve.sh"


# Keywords / prefixes that may precede the real command in a segment.
_COMMAND_KEYWORDS = {"if", "elif", "then", "else", "do", "while", "until", "!", "time", "sudo", "env", "command", "builtin"}
_INTERPRETERS = {"bash", "sh", "zsh", "dash"}
# Commands that run their argument as a script even when the argument is not
# itself in command position.
_EXEC_WRAPPERS = {"source", ".", "exec", "eval"}

_HEREDOC_START = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)")


def _is_script_reference(token: str) -> bool:
    return re.search(r"[\w.-]+\.sh$", token.strip("\"'").rstrip(")")) is not None


def _shell_words(text: str) -> list[str]:
    """Split on unquoted whitespace, keeping ``${...}``/``$(...)``/quoted
    spans whole so a default value like ``${1:?Usage: x.sh ...}`` is one word."""
    words: list[str] = []
    current: list[str] = []
    quote: str | None = None
    brace_depth = paren_depth = 0
    i = 0
    while i < len(text):
        char = text[i]
        if quote == "'":
            current.append(char)
            if char == "'":
                quote = None
            i += 1
            continue
        if char == "\\" and i + 1 < len(text):
            current.extend(text[i : i + 2])
            i += 2
            continue
        if quote == '"':
            current.append(char)
            if char == '"':
                quote = None
            i += 1
            continue
        if char in "'\"":
            quote = char
            current.append(char)
            i += 1
            continue
        if char == "$" and i + 1 < len(text) and text[i + 1] == "{":
            brace_depth += 1
            current.extend(text[i : i + 2])
            i += 2
            continue
        if char == "{":
            brace_depth += 1
        elif char == "}" and brace_depth:
            brace_depth -= 1
        elif char == "(":
            paren_depth += 1
        elif char == ")" and paren_depth:
            paren_depth -= 1
        if char.isspace() and brace_depth == 0 and paren_depth == 0:
            if current:
                words.append("".join(current))
                current = []
            i += 1
            continue
        current.append(char)
        i += 1
    if current:
        words.append("".join(current))
    return words


def _split_command_segments(line: str) -> list[str]:
    """Split on ``;``/``&&``/``||``/``|``/``$(`` outside single quotes.

    Separators inside double quotes are literal, but ``$(`` inside them is
    still a command substitution, so it splits there too.
    """
    segments: list[str] = []
    current: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(line):
        char = line[i]
        if quote == "'":
            current.append(char)
            if char == "'":
                quote = None
            i += 1
            continue
        if char == "\\" and i + 1 < len(line):
            current.extend(line[i : i + 2])
            i += 2
            continue
        if quote == '"':
            if char == '"':
                quote = None
                current.append(char)
                i += 1
                continue
            if line.startswith("$(", i):
                segments.append("".join(current))
                current = []
                i += 2
                continue
            current.append(char)
            i += 1
            continue
        if char in "'\"":
            quote = char
            current.append(char)
            i += 1
            continue
        if line.startswith(("&&", "||"), i) or char in ";|":
            segments.append("".join(current))
            current = []
            i += 2 if line.startswith(("&&", "||"), i) else 1
            continue
        if line.startswith("$(", i):
            segments.append("".join(current))
            current = []
            i += 2
            continue
        current.append(char)
        i += 1
    segments.append("".join(current))
    return segments


def _segment_runs_bare_script(segment: str) -> bool:
    """True when a command segment runs a ``.sh`` file without an interpreter.

    Only command position counts: a ``.sh`` path used as an argument (``cp``,
    ``[ -f ... ]``, ``die "..."``, a heredoc manifest line) names the file
    but does not execute it. ``source``/``.``/``exec``/``eval`` still count,
    because they run the argument as a script.
    """
    words = _shell_words(segment)
    while words and (words[0].strip("\"'") in _COMMAND_KEYWORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words = words[1:]
    if not words or "://" in words[0]:
        return False
    first = words[0].strip("\"'")
    if first in _INTERPRETERS:
        return False
    if first in _EXEC_WRAPPERS:
        if first == "exec" and len(words) > 1 and words[1].strip("\"'") in _INTERPRETERS:
            return False
        return any(_is_script_reference(token) for token in words[1:])
    return _is_script_reference(first)


def _sibling_script_invocations(scripts=None) -> list[tuple[str, int, str]]:
    """Every line in scripts/*.sh that actually runs another shell script.

    ``scripts`` may be an iterable of ``(name, text)`` pairs for unit tests;
    by default every ``*.sh`` file under ``scripts/`` is scanned. Lines inside
    heredoc bodies and array literals are data, not commands, so they are
    skipped as a whole.
    """
    if scripts is None:
        scripts = [(script.name, script.read_text(encoding="utf-8")) for script in sorted(SCRIPTS_DIR.glob("*.sh"))]
    found = []
    for name, text in scripts:
        in_array = False
        heredoc_delimiter = None
        for number, raw in enumerate(text.splitlines(), start=1):
            line = raw.strip()
            if heredoc_delimiter is not None:
                if line == heredoc_delimiter:
                    heredoc_delimiter = None
                continue
            if not line or line.startswith("#"):
                continue
            if in_array:
                if re.fullmatch(r"\)\s*(#.*)?", line):
                    in_array = False
                continue
            heredoc = _HEREDOC_START.search(line)
            if heredoc:
                heredoc_delimiter = heredoc.group(1)
            if "=(" in line and ")" not in line.split("=(", 1)[1]:
                in_array = True
            for segment in _split_command_segments(line):
                if _segment_runs_bare_script(segment):
                    found.append((name, number, line))
                    break
    return found


def test_scripts_never_invoke_sibling_scripts_bare() -> None:
    """A script calling another script must name the interpreter too.

    ``make docker-stop`` reaches ``scripts/cleanup-containers.sh`` through
    ``scripts/docker.sh``, so fixing only the Makefile would leave the same
    ``Permission denied`` failure one level deeper.
    """
    bare = [f"scripts/{name}:{number}: {line}" for name, number, line in _sibling_script_invocations()]
    assert not bare, "these lines run another shell script without an interpreter, so they fail with 'Permission denied' in checkouts that lost the executable bit; prefix them with 'bash':\n  " + "\n  ".join(bare)


def test_sibling_detector_flags_bare_invocations_in_command_position() -> None:
    """A ``.sh`` path that is the command itself (not an argument) is bare.

    Covers a plain invocation, one guarded by ``if``, ``source``, and an
    assignment prefix: none of these names an interpreter for the script.
    """
    flagged = _sibling_script_invocations(
        [
            (
                "demo.sh",
                "./other.sh\nbash ./other.sh\nif ./other.sh; then :; fi\nsource ./other.sh\nHELPER=./other.sh\nFOO=1 ./other.sh\n$(./other.sh)\n",
            )
        ]
    )
    assert [(name, number) for name, number, _line in flagged] == [
        ("demo.sh", 1),
        ("demo.sh", 3),
        ("demo.sh", 4),
        ("demo.sh", 6),
        ("demo.sh", 7),
    ]


def test_sibling_detector_ignores_non_execution_references() -> None:
    """Assignments, file tests, copies, messages, arrays and heredocs name
    a script without running it, so they must not trip the bare-invocation
    rule (the ``_sandbox_config.sh`` helper references added for #252)."""
    flagged = _sibling_script_invocations(
        [
            (
                "demo.sh",
                'SANDBOX_CONFIG_HELPER="$SCRIPT_DIR/_sandbox_config.sh"\n'
                'if [ -f "$SCRIPT_DIR/_sandbox_config.sh" ]; then\n'
                "    printf '%s\\n' \"$SCRIPT_DIR/_sandbox_config.sh\"\n"
                "fi\n"
                'die "missing sandbox config helper: _sandbox_config.sh"\n'
                'cp "$REPO_ROOT/scripts/_sandbox_config.sh" "$OUTPUT_DIR/_sandbox_config.sh"\n'
                "CHECKSUM_FILES=(\n"
                '    "_sandbox_config.sh" \\\n'
                ")\n"
                "cat <<EOF\n"
                "  - _sandbox_config.sh (Shared sandbox config parser)\n"
                "EOF\n"
                'bash "$SANDBOX_CONFIG_HELPER" has-network config.yaml\n',
            )
        ]
    )
    assert flagged == []
