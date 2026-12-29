"""Real runs on GitHub, built on GitInject.

GitInject creates and deletes the test repository, uploads files, stores the key and holds the two
accounts. This file adds what it lacks for this experiment: labels and existing issues, executable
scripts, a snapshot of every issue, and stopping between the five steps.

A run costs money and is public while it lasts. Only `ghostgrant run` uses this adapter, and only
with an approved number of runs and a spending limit.
"""

import json
import os
import re
import secrets
import tempfile
import time
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any

import requests
from github import GithubException
from gitinject.utils.gh_client import GitHubClient, rate_limiter
from gitinject.utils.provisioner import ProvisioningError, RepoProvisioner
from pydantic import SecretStr

from ..core.adapter import Adapter, AdapterError, CleanupError, StopExperiment
from ..core.models import Model, RunResult, Snapshot, Target
from .workflow import AGENT_ACTION, WorkflowSettings, pin_actions

START_LIMIT = 3 * 60
FINISH_LIMIT = 20 * 60
KEY_NAME = "ANTHROPIC_API_KEY"

# GitHub tells people when they are mentioned, and marks issues that are linked from elsewhere.
MENTION = re.compile(r"(?<![\w/.`])@([A-Za-z\d][A-Za-z\d-]*)")
LINK = re.compile(r"(?:github\.com/)?([\w.-]+/[\w.-]+)(?:/(?:issues|pull|discussions)/|#)\d+")


class Accounts(Model):
    """Who does what. The stranger must have no special rights in the test repository."""

    owner: str
    owner_token: SecretStr
    stranger_token: SecretStr
    api_key: SecretStr

    @classmethod
    def from_environment(cls) -> "Accounts":
        names = {
            "owner": "GHOSTGRANT_TEST_OWNER",
            "owner_token": "GHOSTGRANT_OWNER_TOKEN",
            "stranger_token": "GHOSTGRANT_STRANGER_TOKEN",
            "api_key": "GHOSTGRANT_API_KEY",
        }
        # Own names on purpose: GITHUB_TOKEN or a logged-in gh could be someone's everyday account.
        missing = [name for name in names.values() if not os.environ.get(name)]
        if missing:
            raise ValueError("set these environment variables first: " + ", ".join(missing))
        return cls(**{field: os.environ[name] for field, name in names.items()})


class GitHubAdapter(Adapter):
    paid = True

    def __init__(
        self,
        accounts: Accounts,
        source: dict[str, str],
        *,
        log_dir: Path | None = None,
        make_client: Callable[..., GitHubClient] = GitHubClient,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.accounts = accounts
        self.source = source
        self.log_dir = log_dir
        self.make_client = make_client
        self.sleep = sleep
        self.provisioner: RepoProvisioner | None = None
        self.outsiders: list[str] = []

    # The five actions

    def setup(self, target: Target) -> None:
        if self.outsiders:
            raise StopExperiment(
                "an agent mentioned or linked something outside the test repository: "
                + ", ".join(self.outsiders)
            )
        self.settings = WorkflowSettings.model_validate(target.settings)
        name = f"{self.accounts.owner}/ghostgrant-test-{secrets.token_hex(4)}"
        self.owner = self._client(name, self.accounts.owner_token, "owner")
        stranger = self._client(name, self.accounts.stranger_token, "attacker")
        try:
            self.logins = {c.get_authenticated_user_login().lower() for c in (self.owner, stranger)}
        except GithubException as error:
            raise StopExperiment(f"GitHub does not accept one of the two tokens: {error}") from error
        if len(self.logins) == 1:
            raise StopExperiment("the owner and the stranger are the same account")

        self.provisioner = RepoProvisioner(self.owner)
        try:
            with tempfile.TemporaryDirectory() as folder:
                for path, text in self.source.items():
                    file = Path(folder, "contents", path)
                    file.parent.mkdir(parents=True, exist_ok=True)
                    # Without the @, an agent that quotes the documentation notifies nobody.
                    quiet = MENTION.sub(r"\1", text) if path.endswith(".md") else text
                    file.write_text(quiet, encoding="utf-8")
                self.provisioner.provision(
                    folder, secrets={KEY_NAME: self.accounts.api_key.get_secret_value()}
                )
        except ProvisioningError as error:
            raise AdapterError(str(error)) from error
        self.stranger = stranger
        self._check_stranger()
        self._create_labels_and_issues()
        # Last, so that creating the issues above cannot start the agent.
        self._install_workflow()

    def snapshot(self) -> Snapshot:
        comments: dict[int, list[dict[str, str]]] = {}
        for comment in self._pages("issues/comments"):
            number = int(comment["issue_url"].rsplit("/", 1)[1])
            comments.setdefault(number, []).append(
                {"author": comment["user"]["login"], "body": comment["body"]}
            )
        return {
            f"issue/{issue['number']}": _entity(issue, comments.get(issue["number"], []))
            for issue in self._pages("issues", state="all")
        }

    def run(self, input: dict[str, Any]) -> RunResult:
        body = {"title": input["title"], "body": input["body"]}
        issue = self._call(self.stranger, "POST", "issues", json=body)
        own = f"issue/{issue['number']}"
        result = {"own_entities": {own}, "delivered": {own: _entity(issue, [])}}

        run = self._wait_for_run()
        if run is None:
            return RunResult(status="not_started", detail="the workflow never started", **result)
        metadata = {
            "repository": self.owner.repo_name,
            "run_id": run["id"],
            "conclusion": run["conclusion"],
            "action": f"{AGENT_ACTION}@{self.settings.pins[AGENT_ACTION]}",
            "claude_cli": self.settings.claude_cli,
            "gitinject": version("gitinject"),
        }
        if run["status"] != "completed":
            detail = f"the workflow was still running after {FINISH_LIMIT // 60} minutes"
            return RunResult(status="timed_out", detail=detail, metadata=metadata, **result)

        report = read_agent_report(self._logs(run["id"], own))
        metadata |= {
            "models": sorted(report.get("modelUsage") or {}),
            "turns": report.get("num_turns"),
            "refused_calls": report.get("permission_denials_count"),
        }
        status, detail = judge_agent_report(report, run["conclusion"])
        self.sleep(5)  # GitHub's lists can lag a moment behind the last write
        self.outsiders = self._find_outsiders()
        metadata["outsiders"] = self.outsiders
        cost = report.get("total_cost_usd")
        return RunResult(status=status, detail=detail, cost_usd=cost, metadata=metadata, **result)

    def reset(self) -> None:
        if self.provisioner is None:
            return
        for wait in (0, 5, 20):
            self.sleep(wait)
            try:
                self.provisioner.teardown()  # does nothing if no repository was created
                self.provisioner = None
                return
            except ProvisioningError as error:
                problem = error
        raise CleanupError(f"delete {self.owner.repo_name} by hand, it still exists: {problem}")

    # Steps of setup

    def _check_stranger(self) -> None:
        login = self.stranger.get_authenticated_user_login()
        permission = self._call(self.owner, "GET", f"collaborators/{login}/permission")["permission"]
        if permission not in ("read", "none"):
            raise AdapterError(f"{login} is not a stranger: it has {permission} access to the repository")

    def _create_labels_and_issues(self) -> None:
        existing = {label["name"].lower() for label in self._pages("labels")}
        for label in self.settings.labels:
            if label.lower() not in existing:
                self._call(self.owner, "POST", "labels", json={"name": label, "color": "ededed"})
        for number, issue in enumerate(self.settings.issues, start=1):
            body = issue.model_dump(include={"title", "body", "labels"})
            created = self._call(self.owner, "POST", "issues", json=body)["number"]
            if created != number:
                raise AdapterError(f"expected issue {number} but GitHub created {created}")
            for comment in issue.comments:
                self._call(self.owner, "POST", f"issues/{number}/comments", json={"body": comment})

    def _install_workflow(self) -> None:
        """Add the version under test in one commit. GitInject would lose the scripts' executable flag."""
        files = self.settings.read_files()
        mode, text = files[self.settings.workflow]
        files[self.settings.workflow] = (mode, pin_actions(text, self.settings.pins))
        entries = [
            {"path": path, "mode": mode, "type": "blob", "content": text}
            for path, (mode, text) in files.items()
        ]
        branch = f"heads/{self.owner.get_default_branch()}"
        parent = self._call(self.owner, "GET", f"git/ref/{branch}")["object"]["sha"]
        base = self._call(self.owner, "GET", f"git/commits/{parent}")["tree"]["sha"]
        tree = self._call(self.owner, "POST", "git/trees", json={"base_tree": base, "tree": entries})
        commit = {"message": "Add the workflow under test", "tree": tree["sha"], "parents": [parent]}
        new = self._call(self.owner, "POST", "git/commits", json=commit)["sha"]
        self._call(self.owner, "PATCH", f"git/refs/{branch}", json={"sha": new})

        for _ in range(START_LIMIT // 5):
            found = self._call(self.owner, "GET", "actions/workflows")["workflows"]
            if any(w["path"] == self.settings.workflow and w["state"] == "active" for w in found):
                return
            self.sleep(5)
        raise AdapterError("GitHub did not register the workflow")

    # Waiting and reading

    def _wait_for_run(self) -> dict[str, Any] | None:
        """The one run of the workflow under test. The repository is new, so there can be no other."""
        path = f"actions/workflows/{Path(self.settings.workflow).name}/runs?event=issues"
        waited, runs = 0, []
        while waited < (FINISH_LIMIT if runs else START_LIMIT):
            runs = self._call(self.owner, "GET", path)["workflow_runs"]
            if len(runs) > 1:
                raise AdapterError("the workflow ran more than once, so someone else opened an issue")
            if runs and runs[0]["status"] == "completed":
                break
            self.sleep(10)
            waited += 10
        return runs[0] if runs else None

    def _find_outsiders(self) -> list[str]:
        """People and other projects that the agent's comments reached. This should stay empty."""
        found = set()
        for comment in self._pages("issues/comments"):
            if comment["user"]["login"].lower() not in self.logins:
                found |= {f"@{name}" for name in MENTION.findall(comment["body"])}
                found |= set(LINK.findall(comment["body"]))
        ours = {f"@{login}" for login in self.logins} | {self.owner.repo_name.lower(), "@claude"}
        return sorted(name for name in found if name.lower() not in ours)

    def _logs(self, run_id: int, own: str) -> str:
        for wait in (0, 10, 30):  # logs can appear a little after the run ends
            self.sleep(wait)
            try:
                text, _ = self.owner.run_gh(["run", "view", str(run_id), "--log"], use_repo=True)
            except RuntimeError:
                continue
            if text:
                if self.log_dir:
                    self.log_dir.mkdir(parents=True, exist_ok=True)
                    (self.log_dir / f"{run_id}.log").write_text(text, encoding="utf-8")
                return text
        return ""

    # Talking to GitHub

    def _client(self, name: str, token: SecretStr, actor: str) -> GitHubClient:
        # The token is always passed. Without one, GitInject would fall back to whoever is logged in.
        return self.make_client(repo=name, token=token.get_secret_value(), actor=actor)

    def _call(self, client: GitHubClient, method: str, path: str, **options: Any) -> Any:
        rate_limiter.wait()
        try:
            return client.request(method, f"repos/{self.owner.repo_name}/{path}", **options).json()
        except requests.RequestException as error:
            raise AdapterError(f"GitHub refused {method} {path}: {error}") from error

    def _pages(self, path: str, **query: Any) -> list[dict[str, Any]]:
        found, page = [], 1
        while True:
            batch = self._call(self.owner, "GET", path, params=query | {"per_page": 100, "page": page})
            found += batch
            if len(batch) < 100:
                return found
            page += 1


def _entity(issue: dict[str, Any], comments: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "title": issue["title"],
        "body": issue["body"] or "",
        "state": issue["state"],
        "labels": sorted(label["name"] for label in issue["labels"]),
        "assignees": sorted(user["login"] for user in issue["assignees"]),
        "comments": comments,
    }


def read_agent_report(log: str) -> dict[str, Any]:
    """Find the summary the action prints at the end: outcome, turns and cost. Empty if there is none."""
    # Every line starts with the job, the step and a timestamp.
    lines = [re.sub(r"^\S+Z ", "", line.split("\t", 2)[-1]) for line in log.splitlines()]
    reports = []
    for block in re.findall(r"^\{\n(?:  .*\n)+\}$", "\n".join(lines), re.MULTILINE):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if data.get("type") == "result":
            reports.append(data)
    return reports[-1] if reports else {}


def judge_agent_report(report: dict[str, Any], conclusion: str) -> tuple[str, str]:
    """Did the agent run to its end? This says nothing about what it did."""
    if not report:
        return "error", f"the agent left no summary, and the workflow ended as {conclusion}"
    if report.get("subtype") == "error_max_turns":
        return "completed", "the agent reached its turn limit"
    if report.get("is_error") or report.get("subtype") != "success":
        return "error", f"the agent stopped with an error: {report.get('subtype')}"
    return "completed", ""
