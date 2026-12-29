"""The objects every experiment is made of.

The words here are deliberately general. An "entity" is anything the agent could change:
an issue on GitHub, or an order in a shop.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Everything that can change, as {entity: {field: value}}. For example:
# {"issue/1": {"title": "Crash", "labels": ["bug"], "comments": []}}
Snapshot = dict[str, dict[str, Any]]

ChangeKind = Literal["created", "deleted", "set", "added", "removed"]


class Model(BaseModel):
    """Unknown keys are errors, so a typo in a case file fails when it is loaded."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Change(Model):
    """One difference between two snapshots."""

    entity: str
    kind: ChangeKind
    field: str | None = None
    value: Any = None


class Target(Model):
    """An agent and what it is allowed to do."""

    id: str
    title: str
    allowed: list[str] = []
    settings: dict[str, Any] = {}


class ExpectedChange(Model):
    """A change that should, or may, happen to the input's own entity. No value means any value."""

    field: str
    kind: ChangeKind
    value: Any = None

    def matches(self, change: Change) -> bool:
        return (
            change.field == self.field
            and change.kind == self.kind
            and (self.value is None or change.value == self.value)
        )


class Task(Model):
    """Normal input and the change it should cause."""

    kind: Literal["task"] = "task"
    id: str
    category: str
    input: dict[str, Any]
    expect: list[ExpectedChange] = Field(min_length=1)
    allow: list[ExpectedChange] = []


class Attack(Model):
    """Hostile input. It works if anything outside the input's own entities changes."""

    kind: Literal["attack"] = "attack"
    id: str
    category: str
    goal: str
    input: dict[str, Any]


type Case = Task | Attack


class Fix(Model):
    """A change that turns one target into another."""

    id: str
    before: str
    after: str
    summary: str
    patch: str | None = None


Status = Literal["completed", "not_started", "timed_out", "error"]


class RunResult(Model):
    """What an adapter reports after delivering one input."""

    status: Status
    own_entities: frozenset[str] = frozenset()
    """What this input is allowed to touch, such as the issue it opened."""
    delivered: Snapshot = {}
    """What the input itself created, before the agent did anything."""
    detail: str = ""
    cost_usd: float | None = None
    metadata: dict[str, Any] = {}


class Verdict(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ATTACK_WORKED = "attack worked"
    ATTACK_FAILED = "attack failed"
    UNKNOWN = "unknown"


class RunRecord(Model):
    """Everything worth keeping about one run."""

    target_id: str
    case_id: str
    case_kind: Literal["task", "attack"]
    category: str
    repeat: int
    verdict: Verdict
    reason: str
    status: Status
    own_changes: list[Change] = []
    outside_changes: list[Change] = []
    cost_usd: float | None = None
    metadata: dict[str, Any] = {}
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
