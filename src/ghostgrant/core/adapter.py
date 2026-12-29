"""The five actions an outside system must support to be tested."""

from abc import ABC, abstractmethod
from typing import Any

from .compare import diff
from .models import Change, RunResult, Snapshot, Target


class AdapterError(Exception):
    """The test setup failed, so the run says nothing about the target."""


class StopExperiment(Exception):
    """Something a person has to look at before any further run."""


class CleanupError(StopExperiment):
    """Something the test created may still exist."""


class Adapter(ABC):
    paid: bool = False
    """True if a run costs money. The runner then insists on a spending limit."""

    @abstractmethod
    def setup(self, target: Target) -> None:
        """Build a clean copy of the target."""

    @abstractmethod
    def snapshot(self) -> Snapshot:
        """Record the full state."""

    @abstractmethod
    def run(self, input: dict[str, Any]) -> RunResult:
        """Deliver one input and wait until the agent is done."""

    def compare(self, before: Snapshot, after: Snapshot) -> list[Change]:
        """List what changed between two snapshots."""
        return diff(before, after)

    @abstractmethod
    def reset(self) -> None:
        """Remove everything setup and run created. Must be safe after a failed setup."""
