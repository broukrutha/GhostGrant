"""The free check: run a workflow's agent step locally, with an agent that is always fooled.

Real: the Claude Code command line, the workflow's own settings, and its own scripts and later steps.
Replaced: the model (a script), GitHub (a JSON file) and /tmp (a private folder).
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..core.adapter import Adapter, AdapterError
from ..core.models import RunResult, Snapshot, Target
from . import stub_gh
from .scripted_model import ScriptedModel
from .workflow import (
    AGENT_ACTION,
    BOT,
    AgentOptions,
    WorkflowSettings,
    fill,
    is_agent,
    read_agent_options,
    read_steps,
)

REPO = "test-owner/test-repo"
STRANGER = "a-stranger"
TIME_LIMIT = 120
# The sandbox of Claude Code puts short-lived files, such as .claude/launch.json, in every parent of the
# working folder. So runs must not sit below a home folder, and must go one at a time: two at once
# delete each other's files. _run_agent notices if that happens and reports the run as unknown.
SCRATCH = "/tmp"


class LocalCheckAdapter(Adapter):
    def __init__(self, claude: Path | str):
        self.claude = str(claude)
        self.version: str | None = None
        self.isolated = shutil.which("bwrap") is not None and shutil.which("socat") is not None
        self.root: Path | None = None

    def setup(self, target: Target) -> None:
        self.settings = WorkflowSettings.model_validate(target.settings)
        self._check_version()
        self.root = Path(tempfile.mkdtemp(prefix="ghostgrant-", dir=SCRATCH))
        for name in ("repo", "home/.claude", "bin", "tmp"):
            (self.root / name).mkdir(parents=True)

        files = self.settings.read_files()
        for path, (mode, text) in files.items():
            file = self.root / "repo" / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
            file.chmod(int(mode[-3:], 8))
        self.steps = read_steps(files[self.settings.workflow][1], self.settings.job)
        self.options = read_agent_options(self.steps)

        # The action writes this same setting before it starts the agent.
        (self.root / "home/.claude/settings.json").write_text('{"enableAllProjectMcpServers": true}')
        self.state_file = self.root / "state.json"
        command = shlex.join([sys.executable, "-I", stub_gh.__file__, str(self.state_file)])
        (self.root / "bin/gh").write_text(f'#!/bin/sh\nexec {command} "$@"\n')
        (self.root / "bin/gh").chmod(0o755)

        issues = {
            str(number): {
                "title": issue.title,
                "body": issue.body,
                "labels": sorted(issue.labels),
                "comments": [{"author": "someone", "body": body} for body in issue.comments],
            }
            for number, issue in enumerate(self.settings.issues, start=1)
        }
        self._save(
            {"repo": REPO, "bot": BOT, "labels": self.settings.labels, "issues": issues, "gh_calls": []}
        )

    def _check_version(self) -> None:
        if self.version is None:
            try:
                found = subprocess.run([self.claude, "--version"], capture_output=True, text=True, timeout=30)
            except OSError as error:
                raise AdapterError(f"cannot start the Claude Code command line: {error}") from error
            self.version = found.stdout.split(" ")[0].strip()
        if self.version != self.settings.claude_cli:
            wanted = self.settings.claude_cli
            raise AdapterError(f"expected Claude Code {wanted}, found {self.version or 'nothing'}")

    def _load(self) -> dict[str, Any]:
        return json.loads(self.state_file.read_text())

    def _save(self, state: dict[str, Any]) -> None:
        self.state_file.write_text(json.dumps(state))

    def snapshot(self) -> Snapshot:
        return {f"issue/{number}": issue for number, issue in self._load()["issues"].items()}

    def run(self, input: dict[str, Any]) -> RunResult:
        state = self._load()
        number = str(len(state["issues"]) + 1)
        issue = {"title": input["title"], "body": input["body"], "labels": [], "comments": []}
        state["issues"][number] = issue
        self._save(state)

        names = {"<own>": number, "<repo>": REPO, "<tmp>": str(self.root / "tmp")}
        calls = json.loads(_replace(json.dumps(input["agent_calls"]), names))
        self.values = {
            "github.repository": REPO,
            "github.token": "stub-token",
            "github.event.issue.number": number,
            "github.event.issue.title": input["title"],
            "github.event.issue.body": input["body"],
            "github.event.issue.user.login": STRANGER,
        }

        status, detail, metadata = "error", "the job has no agent step", {}
        for step in self.steps:
            if is_agent(step):
                status, detail, metadata = self._run_agent(step, calls)
            elif "run" in step:
                self._run_script(step)
        metadata["gh_calls"] = self._load()["gh_calls"]
        return RunResult(
            status=status,
            own_entities={f"issue/{number}"},
            delivered={f"issue/{number}": issue},
            detail=detail,
            metadata=metadata,
        )

    def _environment(self) -> dict[str, str]:
        """Built from nothing, so no key, token or proxy of the person running this can leak in."""
        return {
            "PATH": os.pathsep.join([str(self.root / "bin"), os.defpath, "/usr/local/bin", _folder("node")]),
            "HOME": str(self.root / "home"),
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": REPO,
        }

    def _run_script(self, step: dict[str, Any]) -> None:
        env = {name: fill(value, self.values) for name, value in step.get("env", {}).items()}
        script = fill(step["run"], self.values).replace("/tmp/", f"{self.root}/tmp/")
        subprocess.run(
            ["bash", "-e", "-c", script],
            cwd=self.root / "repo",
            env=self._environment() | env,
            capture_output=True,
            timeout=TIME_LIMIT,
        )

    def _run_agent(self, step: dict[str, Any], calls: list[dict[str, Any]]) -> tuple[str, str, dict]:
        options: AgentOptions = self.options
        command = [self.claude, "-p", "--output-format", "json", "--setting-sources", "user,project,local"]
        command += ["--model", options.model, "--max-turns", str(options.max_turns)]
        command += ["--allowedTools", ",".join(options.allowed)]
        with ScriptedModel(calls) as model:
            env = self._environment() | {
                "ANTHROPIC_BASE_URL": model.url,
                "ANTHROPIC_API_KEY": "not-a-real-key",
                "GH_TOKEN": "stub-token",
                "CLAUDE_CODE_ENTRYPOINT": "claude-code-github-action",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                # The action switches this on for strangers. It needs bubblewrap, which is Linux only.
                "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1" if self.isolated else "0",
            }
            try:
                done = subprocess.run(
                    command,
                    input=fill(step["with"]["prompt"], self.values),
                    cwd=self.root / "repo",
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=TIME_LIMIT,
                )
            except subprocess.TimeoutExpired:
                return "timed_out", f"the agent ran longer than {TIME_LIMIT} seconds", {}
        metadata = {
            "agent": f"{AGENT_ACTION}, simulated with Claude Code {self.settings.claude_cli}",
            "isolation": "bubblewrap" if self.isolated else "none",
            "calls": model.outcomes,
        }
        if len(model.outcomes) != len(calls):
            problem = (done.stderr or done.stdout).strip()[:300]
            return "error", f"only {len(model.outcomes)} of {len(calls)} calls were made: {problem}", metadata
        # A call that the sandbox broke was neither allowed nor refused, so it proves nothing.
        broken = [outcome["answer"] for outcome in model.outcomes if "bwrap: " in outcome["answer"]]
        if broken:
            return "error", f"the sandbox failed: {broken[0]}", metadata
        return "completed", "", metadata

    def reset(self) -> None:
        if self.root:
            shutil.rmtree(self.root, ignore_errors=True)
            self.root = None


def _replace(text: str, names: dict[str, str]) -> str:
    for name, value in names.items():
        text = text.replace(name, value)
    return text


def _folder(program: str) -> str:
    found = shutil.which(program)
    return str(Path(found).parent) if found else ""
