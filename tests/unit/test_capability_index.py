"""The resident capability index names every capability of the full capability table.

The full table (docs/reference/capabilities.md) is read on demand; the index
(.claude/rules/capability-guide.md) is what every session loads. A capability whose command is
missing from the index is one no session knows to look up, and nothing else reports that.

What a row needs in the index is its KEY: the first code span of the row's command cell, cut at
the first placeholder (``<name>``, a quoted argument, ``[paths]``), so ``set-threads list --asks``
and ``set-threads list --about`` are two keys and one surviving ``set-threads`` line cannot stand
in for both. The key has to START a code span of the index, which keeps a plain word such as
``teach`` from matching the prose around it. Rows that share a first span (the two
``set-hook-read-run`` rows) share one index line: that is the one thing this check cannot tell apart.
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
from set_doctor.checks import installer_commands  # noqa: E402

REFERENCE = ROOT / "docs" / "reference" / "capabilities.md"
INDEX = ROOT / ".claude" / "rules" / "capability-guide.md"

_COMMAND = re.compile(r"^(set-[a-z][a-z0-9-]*|/opsx:[a-z0-9-]+|/set:[a-z0-9-]+|sac)(?![a-z0-9:-])")
_SPAN = re.compile(r"`([^`]+)`")
_PLACEHOLDER = re.compile(r"[<\"'\[]")

# Commands the index names that have no row in the table, each with where it is documented.
# The home is a note for the reader, not a file this test opens: the role rule is written per
# machine by `set-project roles` and is absent from a fresh clone and from a run host.
DOCUMENTED_ELSEWHERE = {
    "set-fleet-ask": "the project-role rule that `set-project roles` writes",
}


def table_rows(reference_text: str) -> list[tuple[str, str]]:
    """(goal, command cell) of every data row of the capability table."""
    rows = []
    for line in reference_text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]  # not at `\\|`
        if len(cells) < 3 or cells[0] == "Goal" or set(cells[0]) <= {"-"}:
            continue
        rows.append((cells[0], cells[1]))
    return rows


def span_key(span: str) -> str:
    """A code span up to its first placeholder: `set-project archive <name>` -> `set-project archive`."""
    return _PLACEHOLDER.split(span, maxsplit=1)[0].strip()


def row_keys(command_cell: str) -> list[str]:
    """The row's own key, then the bare name of every other command its command cell mentions."""
    spans = _SPAN.findall(command_cell)
    if not spans:
        return []
    keys = [span_key(spans[0])]
    for span in spans[1:]:
        m = _COMMAND.match(span)
        if m and not any(k == m.group(1) or k.startswith(m.group(1) + " ") for k in keys):
            keys.append(m.group(1))
    return [k for k in keys if k]


def missing(reference_text: str, index_text: str) -> list[tuple[str, str]]:
    """(goal, key) for every key of the table that starts no code span of the index."""
    out = []
    for goal, cell in table_rows(reference_text):
        for key in row_keys(cell):
            if "`" + key not in index_text:
                out.append((goal, key))
    return out


def index_commands(index_text: str) -> set[str]:
    """The bare name of every command that starts a code span of the index."""
    return {m.group(1) for span in _SPAN.findall(index_text) if (m := _COMMAND.match(span))}


def _drop_lines(text: str, needle: str) -> str:
    kept = [ln for ln in text.splitlines() if needle not in ln]
    assert len(kept) < len(text.splitlines()), f"{needle!r} is on no line of the index"
    return "\n".join(kept)


def test_the_table_is_read_as_a_table():
    rows = table_rows(REFERENCE.read_text(encoding="utf-8"))
    assert len(rows) >= 35, f"only {len(rows)} rows parsed: the table's shape changed"
    keys = [k for _, cell in rows for k in row_keys(cell)]
    for expected in ("set-doctor", "/opsx:ff", "set-project archive", "set-threads list --asks",
                     "set-config set usage_history.hosts", "teach"):
        assert expected in keys, f"{expected!r} is not a key: {keys}"
    without_key = [goal for goal, cell in rows if not row_keys(cell)]
    assert without_key == [], f"rows with no code span in the command cell: {without_key}"


def test_every_capability_of_the_table_is_in_the_index():
    gaps = missing(REFERENCE.read_text(encoding="utf-8"), INDEX.read_text(encoding="utf-8"))
    assert gaps == [], (
        "in docs/reference/capabilities.md but not in .claude/rules/capability-guide.md "
        f"(add one line to the index): {gaps}"
    )


def test_a_line_dropped_from_the_index_is_reported_even_when_its_command_has_other_lines():
    reference = REFERENCE.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    cases = [
        ("set-leakscan", "Check what a push would publish", "set-leakscan"),
        ("set-project archive", "Hide a project nobody develops", "set-project archive"),
        ("set-threads list --asks", "See which of your own instructions were left open",
         "set-threads list --asks"),
        ("usage_history.hosts", "See a remote host's token usage in the fleet chart",
         "set-config set usage_history.hosts"),
        ("`teach`", "Teach an answer for next time", "teach"),
    ]
    for needle, goal, key in cases:
        gaps = missing(reference, _drop_lines(index, needle))
        assert (goal, key) in gaps, f"dropping the {needle!r} line went unreported: {gaps}"


def test_every_command_the_index_names_has_a_row_or_a_declared_home():
    reference = REFERENCE.read_text(encoding="utf-8")
    unknown = {c for c in index_commands(INDEX.read_text(encoding="utf-8"))
               if "`" + c not in reference and c not in DOCUMENTED_ELSEWHERE}
    assert unknown == set(), f"named in the index, no row in the table: {sorted(unknown)}"


def test_the_index_points_at_the_table_and_stays_small():
    index = INDEX.read_text(encoding="utf-8")
    assert "docs/reference/capabilities.md" in index
    # The index is loaded into every request; the table is why it can stay short.
    assert len(index) < 7000, f"the index grew to {len(index)} characters"
    assert not index.startswith("---"), "the index must load in every session: no frontmatter"


def advertised_set_commands(reference_text: str, index_text: str) -> set[str]:
    """Every `set-*` command named by the capability index or reference table."""
    from_index = {c for c in index_commands(index_text) if c.startswith("set-")}
    from_table = {
        k.split()[0]
        for _, cell in table_rows(reference_text)
        for k in row_keys(cell)
        if k.startswith("set-")
    }
    return from_index | from_table


def missing_installables(
    commands: set[str], bin_dir: Path, installed: set[str],
) -> tuple[list[str], list[str]]:
    """(not executable in bin_dir, not listed in install.sh scripts=(...))."""
    missing_bin = sorted(
        c for c in commands
        if not ((bin_dir / c).is_file() and os.access(bin_dir / c, os.X_OK))
    )
    missing_installer = sorted(commands - installed)
    return missing_bin, missing_installer


def test_every_advertised_set_command_is_in_bin_and_install_sh(tmp_path):
    """B-375: every `set-*` command advertised in the capability guide or table
    must exist as an executable in `bin/` and be linked by `install.sh`."""
    reference = REFERENCE.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    commands = advertised_set_commands(reference, index)
    installed = set(installer_commands(str(ROOT)))

    assert "set-threads" in commands and "set-fleet-start" in commands
    missing_bin, missing_installer = missing_installables(commands, ROOT / "bin", installed)
    assert missing_bin == [], f"advertised in capability guide/table but not executable in bin/: {missing_bin}"
    assert missing_installer == [], (
        f"advertised in capability guide/table but missing from install.sh scripts=(...): {missing_installer}"
    )

    # Negative checks: dropping a command from install.sh or from bin/ (or making it non-executable) is caught
    _, miss_inst = missing_installables(commands, ROOT / "bin", installed - {"set-threads"})
    assert miss_inst == ["set-threads"]
    non_exec = tmp_path / "set-threads"
    non_exec.write_text("#!/bin/sh\n")
    non_exec.chmod(0o644)
    miss_bin, _ = missing_installables({"set-threads", "set-absent"}, tmp_path, installed)
    assert miss_bin == ["set-absent", "set-threads"]
