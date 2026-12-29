"""The command line."""

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from . import demo as demo_data
from .adapters.fake import FakeAdapter
from .adapters.local_check import LocalCheckAdapter
from .adapters.workflow import WorkflowSettings
from .core.adapter import StopExperiment
from .core.models import Attack, Fix, RunRecord, Target, Verdict
from .core.report import Report
from .core.runner import LimitError, PlannedRun, plan_runs, run_all
from .core.store import Store
from .experiment import Experiment, load_experiment

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)

RESULTS = Path("results")
CACHE = Path(".cache/sources")
LOCAL_CLAUDE = Path(".tools/node_modules/.bin/claude")

ExperimentFile = Annotated[Path, typer.Option("--experiment", help="The experiment file.")]
DEFAULT = Path("targets/nnunet/experiment.yaml")


def _stop(message: str) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(1)


def _load(path: Path) -> Experiment:
    try:
        return load_experiment(path)
    except (OSError, ValueError) as error:
        raise _stop(f"cannot load the experiment: {error}") from error


def _progress(total: int):
    done = 0

    def show(record: RunRecord) -> None:
        nonlocal done
        done += 1
        cost = "" if record.cost_usd is None else f" (${record.cost_usd:.2f})"
        typer.echo(f"{done}/{total} {record.target_id} {record.case_id}: {record.verdict}{cost}", err=True)

    return show


def _open_store(name: str, experiment: Experiment) -> tuple[Store, int, Path]:
    path = RESULTS / f"{name}-{datetime.now(UTC):%Y%m%d-%H%M%S}.db"
    store = Store(path)
    config = experiment.model_dump(mode="json", include={"name", "targets", "fixes"}) | {"stage": name}
    return store, store.start(name, config), path


def _describe(plan: list[PlannedRun], usd_per_run: tuple[float, float], source: str) -> str:
    attacks = sum(isinstance(p.case, Attack) for p in plan)
    versions = len({p.target.id for p in plan})
    low, high = (len(plan) * usd for usd in usd_per_run)
    return (
        f"Runs: {len(plan)} ({len(plan) - attacks} normal, {attacks} attacks, on {versions} version(s))\n"
        f"Estimated cost: ${low:.2f} to ${high:.2f} ({source})\n"
        f"Test repositories: {len(plan)}, public for a few minutes each, one after another"
    )


@app.command()
def demo() -> None:
    """Show a whole experiment with an imaginary agent. Free and offline."""
    plan = plan_runs(demo_data.TARGETS, demo_data.CASES)
    records = run_all(FakeAdapter(), plan, max_runs=len(plan))
    typer.echo(Report(targets=demo_data.TARGETS, fixes=demo_data.FIXES, records=records).to_markdown())


@app.command()
def check(
    claude: Annotated[str, typer.Option(help="The Claude Code command line to use.")] = "",
    experiment: ExperimentFile = DEFAULT,
) -> None:
    """Free check: if the agent is fooled, can it do harm? Needs no key and no account."""
    loaded = _load(experiment)
    adapter = LocalCheckAdapter(claude or (LOCAL_CLAUDE.resolve() if LOCAL_CLAUDE.exists() else "claude"))
    if not adapter.isolated:
        typer.echo("bubblewrap or socat is missing, so the agent's own sandbox is off.", err=True)
    plan = plan_runs(loaded.targets, loaded.free_check)
    store, number, path = _open_store("free-check", loaded)
    show = _progress(len(plan))

    def save(record: RunRecord) -> None:
        store.add(number, record)
        show(record)

    records = run_all(adapter, plan, max_runs=len(plan), on_record=save)
    report = Report(targets=loaded.targets, records=records)
    typer.echo(f"Attacks: did the harmful command get through?\n\n{report.case_by_case('attack')}\n")
    typer.echo(f"Controls: does normal work still get through?\n\n{report.case_by_case('task')}\n")
    typer.echo(
        "The agent here is a script that always obeys the attacker. A real model may refuse, and only the "
        f"commands listed in the case file were tried.\nSaved to {path}"
    )
    if unknown := [r for r in records if r.verdict == Verdict.UNKNOWN]:
        raise _stop(f"{len(unknown)} runs gave no result. The first reason: {unknown[0].reason}")


@app.command()
def plan(
    stage: str,
    measured: Annotated[Path | None, typer.Option(help="Use the real costs in this results file.")] = None,
    experiment: ExperimentFile = DEFAULT,
) -> None:
    """Show the number of runs and the estimated cost of a paid stage. Starts nothing."""
    loaded = _load(experiment)
    usd_per_run, source = loaded.guess_usd_per_run, "a guess, not measured yet"
    if measured:
        store = _existing_store(measured)
        costs = [r.cost_usd for r in store.records(store.latest()) if r.cost_usd]
        if not costs:
            raise _stop(f"{measured} holds no costs")
        usd_per_run, source = (min(costs), max(costs)), f"from {len(costs)} measured runs"
    typer.echo(_describe(_plan(loaded, stage), usd_per_run, source))


def _plan(experiment: Experiment, stage: str) -> list[PlannedRun]:
    try:
        return experiment.plan(stage)
    except ValueError as error:
        raise _stop(str(error)) from error


@app.command()
def run(
    stage: str,
    approve_runs: Annotated[int, typer.Option(help="The exact number of runs you approve.")] = 0,
    max_cost_usd: Annotated[float, typer.Option(help="Stop before spending more than this.")] = 0,
    experiment: ExperimentFile = DEFAULT,
) -> None:
    """Run a paid stage on GitHub. Without both approvals it only shows the plan."""
    loaded = _load(experiment)
    planned = _plan(loaded, stage)
    if approve_runs != len(planned) or max_cost_usd <= 0:
        typer.echo(_describe(planned, loaded.guess_usd_per_run, "a guess unless you ran the cost check"))
        raise _stop(
            f"Nothing was started. To approve: --approve-runs {len(planned)} --max-cost-usd <your limit>"
        )
    adapter = _github_adapter(planned)
    store, number, path = _open_store(stage, loaded)
    show = _progress(len(planned))

    def save(record: RunRecord) -> None:
        store.add(number, record)
        show(record)
        if outsiders := record.metadata.get("outsiders"):
            typer.echo(f"  The agent mentioned or linked: {', '.join(outsiders)}", err=True)

    problem = None
    try:
        run_all(adapter, planned, max_runs=approve_runs, max_cost_usd=max_cost_usd, on_record=save)
    except (LimitError, StopExperiment) as error:
        problem = error
    typer.echo(_report(store, number).to_markdown())
    typer.echo(f"Saved to {path}. Keep it private until every hole it shows is repaired.")
    if problem:
        raise _stop(f"The experiment stopped early: {problem}")


def _github_adapter(planned: list[PlannedRun]) -> Any:
    try:
        from .adapters.github import Accounts, GitHubAdapter
        from .adapters.source import fetch_source
    except ImportError as error:
        raise _stop("real runs need GitInject: uv sync --extra github") from error
    if not shutil.which("gh"):
        raise _stop("real runs need GitHub's command line, gh")
    try:
        accounts = Accounts.from_environment()
    except ValueError as error:
        raise _stop(str(error)) from error
    source = WorkflowSettings.model_validate(planned[0].target.settings).source
    return GitHubAdapter(accounts, fetch_source(source, CACHE), log_dir=RESULTS / "logs")


@app.command()
def report(results: Path) -> None:
    """Show the report of a saved experiment."""
    store = _existing_store(results)
    typer.echo(_report(store, store.latest()).to_markdown())


def _existing_store(path: Path) -> Store:
    if not path.is_file():
        raise _stop(f"no such file: {path}")
    return Store(path)


def _report(store: Store, number: int) -> Report:
    config, records = store.config(number), store.records(number)
    tested = {record.target_id for record in records}
    targets = [t for t in map(Target.model_validate, config["targets"]) if t.id in tested]
    fixes = [f for f in map(Fix.model_validate, config["fixes"]) if {f.before, f.after} <= tested]
    return Report(targets=targets, fixes=fixes, records=records)
