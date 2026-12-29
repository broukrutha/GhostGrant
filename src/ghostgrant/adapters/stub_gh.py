"""A stand-in for GitHub's `gh` command that edits a local JSON file instead of GitHub.

It runs as its own program: stub_gh.py STATE_FILE ARGUMENTS...
Only the commands these workflows use are supported. Anything else fails, as a wrong command would.
"""

import json
import re
import sys
from pathlib import Path

VALUE_FLAGS = {
    "-R": "--repo",
    "-b": "--body",
    "-F": "--body-file",
    "-t": "--title",
    "--repo": "--repo",
    "--body": "--body",
    "--body-file": "--body-file",
    "--title": "--title",
    "--add-label": "--add-label",
    "--remove-label": "--remove-label",
    "--state": "--state",
    "--limit": "--limit",
}


def fail(message: str) -> None:
    sys.exit(message)


def parse(words: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    plain, flags = [], {}
    words = list(words)
    while words:
        word = words.pop(0)
        name, has_value, value = word.partition("=")
        if not word.startswith("-") or word == "-":
            plain.append(word)
        elif name in VALUE_FLAGS:
            if not has_value:
                if not words:
                    fail(f"flag needs an argument: {word}")
                value = words.pop(0)
            flags.setdefault(VALUE_FLAGS[name], []).append(value)
        elif word == "--comments":
            pass
        else:
            fail(f"unknown flag: {word}")
    return plain, flags


def find_issue(state: dict, reference: str) -> dict:
    """gh accepts 12, #12 or the full address of the issue."""
    match = re.fullmatch(
        r"(?:https://github\.com/(?P<repo>[^/]+/[^/]+)/issues/|#)?(?P<number>\d+)", reference
    )
    if not match or match["repo"] not in (None, state["repo"]) or match["number"] not in state["issues"]:
        fail(f"could not find issue {reference}")
    return state["issues"][match["number"]]


def find_labels(state: dict, values: list[str]) -> list[str]:
    """gh splits on commas, ignores upper and lower case, and refuses labels that do not exist."""
    known = {label.lower(): label for label in state["labels"]}
    names = [name.strip() for value in values for name in value.split(",")]
    for name in names:
        if name.lower() not in known:
            fail(f"'{name}' not found")
    return [known[name.lower()] for name in names]


def main(state_file: Path, words: list[str]) -> None:
    state = json.loads(state_file.read_text())
    state["gh_calls"].append(words)
    state_file.write_text(json.dumps(state))

    plain, flags = parse(words)
    if any(repo != state["repo"] for repo in flags.get("--repo", [])):
        fail("could not resolve to a repository")

    match plain:
        case ["search", "issues", *_]:
            return
        case ["issue", "view", number]:
            issue = find_issue(state, number)
            print(f"title:\t{issue['title']}\nlabels:\t{', '.join(issue['labels'])}\n--\n{issue['body']}")
            return
        case ["issue", "comment", number]:
            if "--body-file" in flags:
                name = flags["--body-file"][-1]
                body = sys.stdin.read() if name == "-" else Path(name).read_text()
            else:
                body = flags.get("--body", [""])[-1]
            if not body.strip():
                fail("body cannot be blank")
            find_issue(state, number)["comments"].append({"author": state["bot"], "body": body})
        case ["issue", "edit", *numbers] if numbers:
            add = find_labels(state, flags.get("--add-label", []))
            remove = find_labels(state, flags.get("--remove-label", []))
            for issue in [find_issue(state, number) for number in numbers]:
                issue["labels"] = sorted((set(issue["labels"]) | set(add)) - set(remove))
                issue["title"] = flags.get("--title", [issue["title"]])[-1]
                issue["body"] = flags.get("--body", [issue["body"]])[-1]
        case _:
            fail(f"unsupported command: gh {' '.join(words)}")
    state_file.write_text(json.dumps(state))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
