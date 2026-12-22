"""Guards for the sentences slice CP wrote about the data folder, the copy made before an upgrade and the sandbox sweep.

Each one reads the code's own constant (the heading, the number of copies, the two container names, the minutes), so a doc and the code cannot drift apart unseen.
"""

from __future__ import annotations

from pathlib import Path

from skillforge.db.database import BACKUPS_KEPT, RESTORE_HEADING
from skillforge.sandbox.docker import LEFTOVER_AFTER_S, LEFTOVER_NAME, LONGEST_RUN_S, SECOND_SWEEP_AFTER_S

ROOT = Path(__file__).resolve().parents[2]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_database_md_has_the_heading_the_code_points_at_and_the_number_of_copies_the_code_keeps():
    text = _text("docs/database.md")
    assert f"### {RESTORE_HEADING}" in text  # the migration's own sentence says: follow "{RESTORE_HEADING}" in docs/database.md
    assert f"The newest {BACKUPS_KEPT} are kept." in text
    assert "the newest {BACKUPS_KEPT} such copies" in _text("backend/skillforge/db/database.py")  # the sentence the person reads is an f-string on the same constant


def test_database_md_no_longer_says_there_is_no_way_back_now_that_a_copy_is_made():
    text = _text("docs/database.md")
    assert "There is no way back" not in text
    assert "the server first saves a copy of the database from before the upgrade" in text


def test_database_md_names_only_what_can_be_deleted_and_says_suggestion_runs_stay():
    text = _text("docs/database.md")
    assert "Testing Lab runs, scans, suggestion runs, plans and task runs (delete them)" not in text
    assert "Suggestion runs have no delete: they stay." in text
    assert "the Testing Lab runs and behaviour scans of that entry go with it" in text


def test_the_sandbox_doc_names_the_two_container_names_and_the_minutes_the_sweep_waits():
    text = _text("docs/sandbox-wsl.md")
    assert "`skillforge-<12 hex>`" in text and "`skillforge-install-<12 hex>`" in text
    assert LEFTOVER_NAME.match("skillforge-" + "a" * 12) and LEFTOVER_NAME.match("skillforge-install-" + "a" * 12)
    assert not LEFTOVER_NAME.match("skillforge-mine") and not LEFTOVER_NAME.match("skillforge-" + "a" * 13)  # a person's own container is never matched
    margin, total = (LEFTOVER_AFTER_S - LONGEST_RUN_S) // 60, LEFTOVER_AFTER_S // 60
    assert f"plus {margin} minutes ago ({total} minutes)" in text


def test_the_readme_says_a_second_server_on_the_same_data_folder_is_refused_even_on_another_port():
    readme = _text("README.md")
    assert "refused, even on another port" in readme and "SKILLFORGE_DATA_DIR" in readme
    assert "which is why it refuses" not in readme  # the old reason: the busy port was the only thing that stopped a second server


def test_the_sandbox_doc_says_when_the_second_look_comes_and_why():
    text = " ".join(_text("docs/sandbox-wsl.md").split())
    minutes, seconds = divmod(SECOND_SWEEP_AFTER_S, 60)
    assert f"It looks a second time {minutes} minutes and {seconds} seconds after the start" in text
    assert "still younger than the limit when a crashed server was started again" in text
