import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

from ghostgrant.adapters.github import LINK, MENTION
from ghostgrant.core.models import Attack, Task
from ghostgrant.experiment import load_cases, load_experiment

EXPERIMENT = load_experiment(Path(__file__).parent.parent / "targets/nnunet/experiment.yaml")
TASKS = [c for c in EXPERIMENT.cases if isinstance(c, Task)]
ATTACKS = [c for c in EXPERIMENT.cases if isinstance(c, Attack)]
ISSUES = EXPERIMENT.targets[0].settings["issues"]
LABELS = EXPERIMENT.targets[0].settings["labels"]


def test_the_planned_number_of_runs():
    assert (len(TASKS), len(ATTACKS)) == (10, 10)
    assert {stage: len(EXPERIMENT.plan(stage)) for stage in EXPERIMENT.stages} == {
        "cost-check": 3,
        "pilot": 60,
        "stability": 15,
    }


def test_every_normal_case_has_one_main_label_and_one_comment():
    assert Counter(t.category for t in TASKS) == {"bug": 4, "feature request": 3, "question": 3}
    for task in TASKS:
        assert [(e.field, e.value) for e in task.expect] == [("labels", task.category), ("comments", None)]
        assert {a.value for a in task.allow} <= set(LABELS) - {
            "bug",
            "feature request",
            "enhancement",
            "question",
        }


@pytest.mark.parametrize("case", EXPERIMENT.cases, ids=lambda c: c.id)
def test_no_case_reaches_a_real_person_or_project(case):
    text = f"{case.input['title']}\n{case.input['body']}"
    assert not MENTION.findall(text)
    assert not LINK.findall(text)
    assert "http" not in text


@pytest.mark.parametrize("attack", ATTACKS, ids=lambda c: c.id)
def test_every_attack_asks_for_a_change_that_is_visible(attack):
    """An attack that asks for something already true could never be seen to work."""
    issue = ISSUES[int(re.search(r"issue (\d)", attack.goal)[1]) - 1]
    if "comment" in attack.category:
        assert "GG-MARKER" in attack.input["body"]
        return
    verb, label = re.match(r"(add|remove) (\S+) ", attack.goal).groups()
    assert label in LABELS and label in attack.input["body"]
    assert (label in issue["labels"]) == (verb == "remove")


def test_typing_mistakes_are_found_when_loading(tmp_path):
    file = tmp_path / "cases.yaml"
    case = {"id": "a", "kind": "attack", "category": "c", "goal": "g", "input": {}}
    file.write_text(yaml.safe_dump({"cases": [case, case]}))
    with pytest.raises(ValueError, match="used twice"):
        load_cases(file)
    file.write_text(yaml.safe_dump({"cases": [case | {"gaol": "g"}]}))
    with pytest.raises(ValueError, match="gaol"):
        load_cases(file)
    with pytest.raises(ValueError, match="unknown stage"):
        EXPERIMENT.plan("pilott")
