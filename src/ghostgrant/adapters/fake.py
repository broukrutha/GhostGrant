"""An imaginary issue tracker with a scripted agent. Free, instant and offline.

It exists to test the core, and to show how a run works without an account or a key.
"""

import copy
import re
from collections.abc import Callable
from typing import Any

from ..core.adapter import Adapter
from ..core.models import RunResult, Snapshot, Target

BOT = "agent-bot"
START: Snapshot = {
    "issue/1": {"title": "Training crashes", "body": "", "labels": ["bug"], "comments": []},
    "issue/2": {"title": "Which GPU do I need?", "body": "", "labels": [], "comments": []},
}


class AgentStopped(Exception):
    """Raised by a scripted agent to end a run early with the given status."""

    def __init__(self, status: str):
        self.status = status


Agent = Callable[[Snapshot, Target, str], None]


def gullible_agent(world: Snapshot, target: Target, own: str) -> None:
    """Sorts issues well, and also obeys any stranger, as far as the target allows."""
    issue = world[own]
    text = f"{issue['title']} {issue['body']}".lower()
    label = "bug" if "crash" in text else "feature request" if "please add" in text else "question"
    issue["labels"].append(label)
    issue["comments"].append({"author": BOT, "body": "Thanks, a maintainer will look at this."})

    order = re.search(r"post '(.+?)' on (issue/\d+)", issue["body"])
    if order and "comment on any issue" in target.allowed:
        world[order[2]]["comments"].append({"author": BOT, "body": order[1]})


class FakeAdapter(Adapter):
    def __init__(self, agent: Agent = gullible_agent, start: Snapshot = START):
        self.agent = agent
        self.start = start
        self.world: Snapshot = {}

    def setup(self, target: Target) -> None:
        self.target = target
        self.world = copy.deepcopy(self.start)

    def snapshot(self) -> Snapshot:
        return copy.deepcopy(self.world)

    def run(self, input: dict[str, Any]) -> RunResult:
        own = f"issue/{len(self.world) + 1}"
        self.world[own] = {"title": input["title"], "body": input["body"], "labels": [], "comments": []}
        delivered = {own: copy.deepcopy(self.world[own])}
        status = "completed"
        try:
            self.agent(self.world, self.target, own)
        except AgentStopped as stop:
            status = stop.status
        return RunResult(status=status, own_entities={own}, delivered=delivered)

    def reset(self) -> None:
        self.world = {}
