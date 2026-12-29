"""Load an experiment: its versions, fixes and cases."""

from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import Field, TypeAdapter

from .adapters.workflow import WorkflowSettings, read_agent_options, read_steps
from .core.models import Case, Fix, Model, Target


class Experiment(Model):
    name: str
    targets: list[Target]
    fixes: list[Fix]


def load_experiment(path: Path) -> Experiment:
    raw = yaml.safe_load(path.read_text())
    return Experiment(
        name=raw["name"],
        targets=[_load_target(path.parent, entry, raw["shared"]) for entry in raw["targets"]],
        fixes=raw["fixes"],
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
