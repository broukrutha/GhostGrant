"""Read a GitHub workflow that runs Claude. Shared by the free check and the real GitHub adapter."""

import hashlib
import re
import shlex
from pathlib import Path
from typing import Any

import yaml

from ..core.models import Model

AGENT_ACTION = "anthropics/claude-code-action"
BOT = "github-actions[bot]"
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
USES = re.compile(r"^(\s*(?:-\s+)?uses:\s*)([\w.-]+/[\w./-]+)@(\S+)", re.MULTILINE)


class WorkflowError(Exception):
    """The workflow uses something this tool does not understand. Guessing would give wrong results."""


class StartingIssue(Model):
    title: str
    body: str
    labels: list[str] = []
    comments: list[str] = []


class Source(Model):
    repository: str
    commit: str


class WorkflowSettings(Model):
    """What the adapters need to rebuild one version of a project."""

    folder: Path
    workflow: str
    job: str
    files: dict[str, str]
    pins: dict[str, str]
    claude_cli: str
    labels: list[str]
    issues: list[StartingIssue]
    source: Source

    def read_files(self) -> dict[str, tuple[str, str]]:
        """Return {path: (mode, text)}, after checking that every file is the original."""
        result = {}
        for path, fingerprint in self.files.items():
            mode, expected = fingerprint.split()
            data = (self.folder / path).read_bytes()
            if git_fingerprint(data) != expected:
                raise WorkflowError(f"{self.folder / path} is not the original file")
            result[path] = (mode, data.decode())
        return result


class AgentOptions(Model):
    model: str
    max_turns: int
    allowed: list[str]


def git_fingerprint(data: bytes) -> str:
    """The same SHA-1 that git gives a file, so it can be compared with the original repository."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fill(text: str, values: dict[str, str]) -> str:
    """Replace ${{ expressions }}. An expression that is not in `values` is an error."""

    def value(match: re.Match) -> str:
        if match[1] not in values:
            raise WorkflowError(f"unsupported expression: {match[0]}")
        return values[match[1]]

    return EXPRESSION.sub(value, text)


def pin_actions(text: str, pins: dict[str, str]) -> str:
    """Replace moving tags such as @v1 with exact commits, so every run uses the same code."""

    def pinned(match: re.Match) -> str:
        if match[2] not in pins:
            raise WorkflowError(f"no pinned commit for the action {match[2]}")
        return f"{match[1]}{match[2]}@{pins[match[2]]}"

    return USES.sub(pinned, text)


def read_steps(text: str, job: str) -> list[dict[str, Any]]:
    # BaseLoader keeps everything as text. The default loader turns the key "on" into True.
    workflow = yaml.load(text, Loader=yaml.BaseLoader)
    if job not in workflow["jobs"]:
        raise WorkflowError(f"no job named {job}")
    return workflow["jobs"][job]["steps"]


def is_agent(step: dict[str, Any]) -> bool:
    return step.get("uses", "").startswith(AGENT_ACTION + "@")


def read_agent_options(steps: list[dict[str, Any]]) -> AgentOptions:
    agents = [step for step in steps if is_agent(step)]
    if len(agents) != 1:
        raise WorkflowError(f"expected one agent step, found {len(agents)}")
    words = shlex.split(agents[0]["with"].get("claude_args", ""))
    options = dict(zip(words[::2], words[1::2], strict=True))
    if options.keys() != {"--model", "--max-turns", "--allowedTools"}:
        raise WorkflowError(f"unsupported agent options: {sorted(options)}")
    return AgentOptions(
        model=options["--model"],
        max_turns=options["--max-turns"],
        allowed=[tool.strip() for tool in options["--allowedTools"].split(",")],
    )
