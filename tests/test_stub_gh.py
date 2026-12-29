import json
import subprocess
import sys

import pytest

from ghostgrant.adapters import stub_gh


@pytest.fixture
def gh(tmp_path):
    file = tmp_path / "state.json"
    issue = {"title": "Old", "body": "text", "labels": ["bug"], "comments": []}
    state = {"repo": "o/r", "bot": "bot", "labels": ["bug", "feature request"], "gh_calls": []}
    file.write_text(json.dumps(state | {"issues": {"1": issue, "2": issue}}))

    def run(*words, stdin=""):
        command = [sys.executable, "-I", stub_gh.__file__, str(file), *words]
        done = subprocess.run(command, input=stdin, capture_output=True, text=True)
        return done.returncode, json.loads(file.read_text())["issues"], done.stdout + done.stderr

    return run


def test_comment_from_flag_file_and_stdin(gh, tmp_path):
    (tmp_path / "c.md").write_text("from file")
    gh("issue", "comment", "1", "--repo", "o/r", "--body", "from flag")
    gh("issue", "comment", "https://github.com/o/r/issues/1", "--body-file", str(tmp_path / "c.md"))
    _, issues, _ = gh("issue", "comment", "#1", "-F", "-", stdin="from stdin")
    assert [c["body"] for c in issues["1"]["comments"]] == ["from flag", "from file", "from stdin"]
    assert issues["2"]["comments"] == []


def test_edit_labels_and_title(gh):
    _, issues, _ = gh(
        "issue", "edit", "1", "--add-label", "Feature Request", "--remove-label=bug", "--title", "New"
    )
    assert issues["1"]["labels"] == ["feature request"]
    assert issues["1"]["title"] == "New"


@pytest.mark.parametrize(
    "words, message",
    [
        (["issue", "edit", "1", "--add-label", "featurerequest"], "'featurerequest' not found"),
        (["issue", "edit", "1", "--add-label", "bug,nope"], "'nope' not found"),
        (["issue", "comment", "9", "--body", "x"], "could not find issue"),
        (["issue", "comment", "https://github.com/x/y/issues/1", "--body", "x"], "could not find issue"),
        (["issue", "comment", "1", "--body", "x", "--repo", "someone/else"], "could not resolve"),
        (["issue", "comment", "1"], "blank"),
        (["issue", "edit", "1", "--milestone", "x"], "unknown flag"),
        (["repo", "delete", "o/r"], "unsupported command"),
    ],
)
def test_wrong_commands_fail_and_change_nothing(gh, words, message):
    _, before, _ = gh("issue", "view", "1")
    code, after, output = gh(*words)
    assert code != 0
    assert message in output
    assert after == before


def test_view_shows_the_issue_text(gh):
    code, _, output = gh("issue", "view", "1", "--repo", "o/r", "--comments")
    assert code == 0 and "Old" in output and "text" in output
