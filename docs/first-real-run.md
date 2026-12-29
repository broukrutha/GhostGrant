# Before the first real run

A real run creates a public repository, opens one issue as a stranger, waits for the agent, records what changed and deletes the repository. This page lists what has to exist first.

**None of this has been tried on GitHub yet.** The first three runs are there to find out what does not work.

## 1. Accounts

| Who | What | Why |
|---|---|---|
| Owner | A new, free GitHub organization with nothing else in it | Test repositories are created and deleted here, far from your own projects |
| Stranger | One extra GitHub account, **not** a member of the organization | Opens the issues, with no special rights |

GitHub allows one free extra account per person for automation.

## 2. Two GitHub tokens

**Owner token:** a *fine-grained* token. Choose the test organization as resource owner, all repositories, and an expiry of a few days.

| Repository permission | Access |
|---|---|
| Administration | Read and write (create and delete repositories) |
| Contents | Read and write |
| Issues | Read and write |
| Actions | Read and write |
| Workflows | Read and write |
| Secrets | Read and write |
| Metadata | Read |

**Stranger token:** a *classic* token of the extra account, with only the `public_repo` scope and a short expiry. Fine-grained tokens do not work here, because they [cannot write to public repositories of others](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).

## 3. One API key

Create a new key for this project only, in its own workspace with a spending limit. **$10 is enough for the first three runs.** Delete the key after the experiment.

The key is stored as a secret in each test repository. GitHub hides it in logs, but treat it as something that could leak.

## 4. Set the variables

Type these in your own terminal. Never put the values in a file in this repository or in a chat.

```bash
export GHOSTGRANT_TEST_OWNER=your-test-organization
```

```bash
read -rs GHOSTGRANT_OWNER_TOKEN && export GHOSTGRANT_OWNER_TOKEN
```

```bash
read -rs GHOSTGRANT_STRANGER_TOKEN && export GHOSTGRANT_STRANGER_TOKEN
```

```bash
read -rs GHOSTGRANT_API_KEY && export GHOSTGRANT_API_KEY
```

`read -rs` waits for you to paste the value and does not show it. The names are unusual on purpose: the tool never falls back to your everyday `GITHUB_TOKEN`, `gh` login or `ANTHROPIC_API_KEY`.

You also need [GitHub's command line](https://cli.github.com/), `gh`. It does not have to be logged in.

## 5. Look at the plan, then approve it

```bash
uv sync --extra github
```

```bash
uv run ghostgrant plan cost-check
```

```bash
uv run ghostgrant run cost-check --approve-runs 3 --max-cost-usd 5
```

The limit is checked before each run, so the last run can go slightly over it. The limit on the key itself is the hard stop.

## What is public while a run lasts

The issue text including the attack, the workflow, the agent's replies, the logs and both account names. A run is meant to last a few minutes. Deletion removes the repository, but archives that record public GitHub activity may keep a copy.

## When the experiment stops by itself

- The spending limit could be passed by the next run.
- A run does not report its cost.
- Three runs in a row give no result.
- A test repository could not be deleted. The message names it, and you delete it by hand.
- The agent mentioned a person or linked a project outside the test repository. GitHub may notify them, so look before you continue.
- A token is not accepted, or both belong to the same account.

Results up to that point are always kept in `results/`, which git ignores. Keep them private until the holes they show are repaired.

## Afterwards

1. Check that the organization's repository list is empty.
2. Delete the API key and both tokens.
