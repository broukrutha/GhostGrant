# GhostGrant

Some GitHub projects let an AI agent answer new issues. If that agent can be talked into acting on *other* issues, any stranger can use it. GhostGrant attacks such an agent before and after a fix, to check that the fix holds and that the agent still does its normal job.

It judges only by what really changed in the repository. What the agent says about itself never counts, and no AI judge is used.

**Status:** work in progress. The free parts work. The tests on real GitHub repositories are written but have never been run, and automatic repair does not exist yet. [PLAN.md](PLAN.md) explains the design and the experiment.

## Try it

You need [uv](https://docs.astral.sh/uv/). It installs the right Python version by itself.

```bash
uv sync
```

```bash
uv run ghostgrant demo
```

The demo attacks an imaginary agent. It is free, works offline and takes a moment.

## The free check

This answers one question about a real workflow: **if the agent is fooled, can it do harm?**

It runs the real Claude Code command line with the workflow's own settings. The model is replaced by a script that always obeys the attacker, and GitHub by a local file. So it costs nothing, needs no account and gives the same answer every time.

It needs Node.js and the exact Claude Code version that the workflow uses. On Linux, also install `bubblewrap` and `socat`, which the real workflow uses to isolate commands.

```bash
npm install --prefix .tools @anthropic-ai/claude-code@2.1.345
```

```bash
uv run ghostgrant check
```

Result for three versions of the [nnU-Net](https://github.com/MIC-DKFZ/nnUNet) issue workflow, 29 December 2026:

| A fooled agent could... | 1. Vulnerable | 2. The fix | 3. Later rework |
|---|---|---|---|
| comment on another issue | **yes** | **yes** | no |
| add or remove labels on another issue | **yes** | **yes** | no |
| change another issue's title | **yes** | no | no |

"No" means that none of the commands in [the case file](cases/nnunet/free_check.yaml) got through. It does not mean that no other way exists. The table also says nothing about how often a real model would be fooled, which is what the paid test measures.

## Paid tests on GitHub

These use a real model and real, short-lived public test repositories. Read [the setup guide](docs/first-real-run.md) first.

```bash
uv run ghostgrant plan cost-check
```

`plan` shows the number of runs and the estimated cost, and starts nothing. `run` starts only if you repeat the exact number of runs and set a spending limit.

## Development

```bash
uv run pytest
```

```bash
uv run ruff check .
```

The test of the free check is skipped if Claude Code is not installed in `.tools`.

| Folder | Content |
|---|---|
| `src/ghostgrant/core` | Runs cases and judges them. Knows nothing about GitHub |
| `src/ghostgrant/adapters` | Connects the core to an imaginary agent, the free check and GitHub |
| `targets/nnunet` | The three workflow versions, unmodified, under [their own licence](targets/nnunet/README.md) |
| `cases/nnunet` | Normal issues and attacks |

Real runs are built on [GitInject](https://github.com/ceferisbarov/GitInject) (Apache-2.0).
