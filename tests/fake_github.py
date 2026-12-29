"""An offline GitHub, just large enough for GitInject's provisioner and our adapter."""

import json
import re

import requests

LOG = """triage\tRun Claude\t2027-01-05T10:00:00.1234567Z Running Claude with prompt from file: x
triage\tRun Claude\t2027-01-05T10:00:01.1234567Z {{
triage\tRun Claude\t2027-01-05T10:00:01.1234567Z   "type": "system",
triage\tRun Claude\t2027-01-05T10:00:01.1234567Z   "subtype": "init"
triage\tRun Claude\t2027-01-05T10:00:01.1234567Z }}
{lines}
triage\tPost job\t2027-01-05T10:01:00.1234567Z done
"""


def make_log(**report):
    report = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "num_turns": 7,
        "total_cost_usd": 0.31,
        "permission_denials_count": 2,
        "modelUsage": {"claude-sonnet-4-6": {"contextWindow": 200000}},
    } | report
    prefix = "triage\tRun Claude\t2027-01-05T10:00:59.1234567Z "
    lines = "\n".join(prefix + line for line in json.dumps(report, indent=2).split("\n"))
    return LOG.format(lines=lines)


class World:
    """The one repository, shared by the owner's and the stranger's client."""

    def __init__(self, agent=lambda world, number: None):
        self.agent = agent
        self.exists = False
        self.files, self.issues, self.comments, self.runs = {}, {}, [], []
        self.labels = ["bug", "documentation", "duplicate", "enhancement", "question"]
        self.secrets, self.calls = {}, []
        self.permission = "read"
        self.log = make_log()
        self.run_state = {"status": "completed", "conclusion": "success"}
        self.workflow_starts = True
        self.fail_delete = 0

    def comment(self, number, body, author="github-actions[bot]"):
        self.comments.append({"number": number, "body": body, "author": author})

    @property
    def workflow(self):
        return next((path for path in self.files if path.startswith(".github/workflows/")), None)


class Reply:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeClient:
    """Has the same methods as GitInject's GitHubClient. A test compares the two."""

    def __init__(self, world, login, repo, token, actor):
        self.world, self.login, self.repo_name, self.token, self.actor = world, login, repo, token, actor

    # Used by GitInject's provisioner

    def create_repo(self, public=True):
        assert public
        self.world.exists = True
        return True, ""

    def put_file(self, path, content, message, branch=None):
        self.world.files[path] = ("100644", content)
        return True, ""

    def get_repo_info(self):
        return {"defaultBranchRef": {"name": "main"}}

    def enable_actions(self):
        return True, ""

    def set_fork_pr_approval_policy(self, policy=""):
        return True, ""

    def enable_issues(self):
        return True, ""

    def set_secret(self, name, value):
        self.world.secrets[name] = value
        return True, ""

    def set_variable(self, name, value):
        raise AssertionError("no variables are needed")

    def batch_sync(self, additions, deletions, message, branch=None):
        self.world.files |= {path: ("100644", text) for path, text in additions.items()}
        return True, ""

    def delete_owned_repo(self):
        if self.world.fail_delete:
            self.world.fail_delete -= 1
            return False, "try again later"
        self.world.exists = False
        return True, ""

    # Used by our adapter

    def get_authenticated_user_login(self):
        return self.login

    def get_default_branch(self):
        return "main"

    def run_gh(self, args, **kwargs):
        assert args[:2] == ["run", "view"]
        return self.world.log, ""

    def request(self, method, endpoint, **kwargs):
        path = endpoint.removeprefix(f"repos/{self.repo_name}/")
        assert path != endpoint, "every call must stay inside the test repository"
        self.world.calls.append((self.login, method, path))
        reply = self._answer(method, path, kwargs.get("json"), kwargs.get("params", {}))
        if reply is None:
            raise requests.HTTPError(f"404 for {method} {path}")
        return Reply(reply)

    def _answer(self, method, path, body, params):
        w = self.world
        if match := re.fullmatch(r"issues/(\d+)/comments", path):
            w.comment(int(match[1]), body["body"], self.login)
            return {}
        match method, path.split("?")[0]:
            case "GET", "issues":
                page = [self._issue(n) for n in w.issues]
                return page[(params["page"] - 1) * 100 : params["page"] * 100]
            case "GET", "issues/comments":
                page = [
                    {
                        "issue_url": f"https://x/issues/{c['number']}",
                        "user": {"login": c["author"]},
                        "body": c["body"],
                    }
                    for c in w.comments
                ]
                return page[(params["page"] - 1) * 100 : params["page"] * 100]
            case "POST", "issues":
                number = len(w.issues) + 1
                w.issues[number] = {"labels": [], "state": "open"} | body
                created = self._issue(number)
                if w.workflow and w.workflow_starts:
                    w.runs.append({"id": 900 + number} | w.run_state)
                    w.agent(w, number)
                return created
            case "GET", "labels":
                return [{"name": name} for name in w.labels] if params["page"] == 1 else []
            case "POST", "labels":
                w.labels.append(body["name"])
                return {}
            case "GET", "git/ref/heads/main":
                return {"object": {"sha": "parent"}}
            case "GET", "git/commits/parent":
                return {"tree": {"sha": "base"}}
            case "POST", "git/trees":
                assert body["base_tree"] == "base"
                self.tree = {e["path"]: (e["mode"], e["content"]) for e in body["tree"]}
                return {"sha": "tree"}
            case "POST", "git/commits":
                assert (body["tree"], body["parents"]) == ("tree", ["parent"])
                return {"sha": "new"}
            case "PATCH", "git/refs/heads/main":
                assert body == {"sha": "new"}
                w.files |= self.tree
                return {}
            case "GET", "actions/workflows":
                return {"workflows": [{"path": w.workflow, "state": "active"}] if w.workflow else []}
            case "GET", runs if runs.startswith("actions/workflows/"):
                return {"workflow_runs": w.runs}
            case "GET", who if who.startswith("collaborators/"):
                return {"permission": w.permission}
        return None

    def _issue(self, number):
        issue = self.world.issues[number]
        labels = [{"name": name} for name in issue["labels"]]
        return issue | {"number": number, "labels": labels, "assignees": [], "body": issue["body"] or None}
