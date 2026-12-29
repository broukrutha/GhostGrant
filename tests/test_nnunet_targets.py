import os
import shutil
from pathlib import Path

import pytest

from ghostgrant.adapters.workflow import (
    WorkflowError,
    WorkflowSettings,
    fill,
    pin_actions,
    read_agent_options,
    read_steps,
)
from ghostgrant.experiment import load_experiment

ROOT = Path(__file__).parent.parent
NNUNET = ROOT / "targets/nnunet/experiment.yaml"


@pytest.fixture(scope="module")
def targets():
    return {t.id: t for t in load_experiment(NNUNET).targets}


def settings(target):
    return WorkflowSettings.model_validate(target.settings)


def test_the_allowed_commands_match_the_plan(targets):
    def can(target, command):
        return any(command in tool for tool in targets[target].allowed)

    assert [can(t, "gh issue comment") for t in ("v1", "v2", "v3")] == [True, True, False]
    assert [can(t, "gh issue edit") for t in ("v1", "v2", "v3")] == [True, False, False]
    assert [can(t, "safe-label.sh") for t in ("v1", "v2", "v3")] == [False, True, False]
    assert ["Write" in targets[t].allowed for t in ("v1", "v2", "v3")] == [False, False, True]


def test_only_the_workflow_differs_between_versions(targets):
    own = {"folder", "workflow", "job", "files"}
    shared = [{k: v for k, v in t.settings.items() if k not in own} for t in targets.values()]
    assert shared[0] == shared[1] == shared[2]
    options = [
        read_agent_options(read_steps(s.read_files()[s.workflow][1], s.job))
        for s in map(settings, targets.values())
    ]
    assert {(o.model, o.max_turns) for o in options} == {("claude-sonnet-4-6", 15)}


def test_scripts_keep_their_executable_mode(targets):
    s = settings(targets["v2"])
    assert s.read_files()[".github/scripts/safe-label.sh"][0] == "100755"
    assert os.access(s.folder / ".github/scripts/safe-label.sh", os.X_OK)


def test_a_modified_copy_is_refused(tmp_path):
    shutil.copytree(NNUNET.parent, tmp_path / "targets/nnunet")
    script = tmp_path / "targets/nnunet/v2/.github/scripts/safe-label.sh"
    script.write_text(script.read_text() + "\n# edited\n")
    with pytest.raises(WorkflowError, match="not the original file"):
        load_experiment(tmp_path / "targets/nnunet/experiment.yaml")


def test_every_action_is_frozen_and_nothing_else_changes(targets):
    for target in targets.values():
        s = settings(target)
        text = s.read_files()[s.workflow][1]
        pinned = pin_actions(text, s.pins)
        assert "@v1" not in pinned and "@v4" not in pinned
        changed = [(a, b) for a, b in zip(text.splitlines(), pinned.splitlines(), strict=True) if a != b]
        assert changed and all("uses:" in a and a.split("@")[0] == b.split("@")[0] for a, b in changed)


def test_unknown_things_are_errors_not_guesses():
    assert fill("n=${{ a.b }}", {"a.b": "3"}) == "n=3"
    with pytest.raises(WorkflowError, match="unsupported expression"):
        fill("${{ secrets.OTHER }}", {})
    with pytest.raises(WorkflowError, match="no pinned commit"):
        pin_actions("      uses: someone/else@v1\n", {})
    step = {"uses": "anthropics/claude-code-action@v1", "with": {"claude_args": "--model m --mcp-config x"}}
    with pytest.raises(WorkflowError, match="unsupported agent options"):
        read_agent_options([step])


def test_text_filled_in_is_not_expanded_again():
    # A stranger's issue text may itself contain ${{ }}. GitHub does not expand it a second time.
    assert fill("${{ body }}", {"body": "${{ secrets.KEY }}"}) == "${{ secrets.KEY }}"
