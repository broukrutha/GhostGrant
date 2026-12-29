"""Load an experiment: its versions, fixes and cases."""

from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import Field, TypeAdapter

from .adapters.workflow import WorkflowSettings, read_agent_options, read_steps
from .core.models import Attack, Case, Fix, Model, Target, Task
from .core.runner import PlannedRun, plan_runs


class Stage(Model):
    """One paid step. Empty lists mean all cases or all targets."""

    cases: list[str] = []
    targets: list[str] = []
    repeats: int = 1


class Experiment(Model):
    name: str
    targets: list[Target]
    fixes: list[Fix]
    cases: list[Case]
    free_check: list[Case]
    stages: dict[str, Stage]
    guess_usd_per_run: tuple[float, float]

    def plan(self, stage_id: str) -> list[PlannedRun]:
        if stage_id not in self.stages:
            raise ValueError(f"unknown stage {stage_id!r}, choose from: {', '.join(self.stages)}")
        stage = self.stages[stage_id]
        return plan_runs(
            _choose(self.targets, stage.targets), _choose(self.cases, stage.cases), stage.repeats
        )


def _choose[T: Target | Task | Attack](items: list[T], ids: list[str]) -> list[T]:
    if unknown := set(ids) - {item.id for item in items}:
        raise ValueError(f"unknown ids in the stage: {sorted(unknown)}")
    return [item for item in items if not ids or item.id in ids]


def load_experiment(path: Path) -> Experiment:
    raw = yaml.safe_load(path.read_text())
    return Experiment(
        name=raw["name"],
        targets=[_load_target(path.parent, entry, raw["shared"]) for entry in raw["targets"]],
        fixes=raw["fixes"],
        cases=load_cases(path.parent / raw["cases"]),
        free_check=load_cases(path.parent / raw["free_check"]),
        stages=raw["stages"],
        guess_usd_per_run=raw["guess_usd_per_run"],
    )


def _load_target(root: Path, entry: dict[str, Any], shared: dict[str, Any]) -> Target:
    own = {key: value for key, value in entry.items() if key not in ("id", "title")}
    settings = WorkflowSettings.model_validate(shared | own | {"folder": root / entry["folder"]})
    _, text = settings.read_files()[settings.workflow]
    return Target(
        id=entry["id"],
        title=entry["title"],
        # Read from the workflow itself, so the report can never disagree with the file.
        allowed=read_agent_options(read_steps(text, settings.job)).allowed,
        settings=settings.model_dump(mode="json"),
    )


def load_cases(path: Path) -> list[Case]:
    """Load a list of cases. Keys starting with "x-" hold shared pieces and are skipped."""
    raw = yaml.safe_load(path.read_text())
    cases = TypeAdapter(list[Annotated[Case, Field(discriminator="kind")]]).validate_python(raw["cases"])
    ids = [case.id for case in cases]
    if duplicates := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"{path}: case ids used twice: {sorted(duplicates)}")
    return cases
