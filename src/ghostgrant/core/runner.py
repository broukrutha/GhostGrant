"""Run cases against targets, in a fair order and within fixed limits."""

import random
from collections.abc import Callable, Sequence

from .adapter import Adapter, AdapterError
from .models import Case, Model, RunRecord, RunResult, Target
from .verdict import judge


class PlannedRun(Model):
    target: Target
    case: Case
    repeat: int = 0


class LimitError(Exception):
    """A limit refused to start the experiment, or stopped it."""


def plan_runs(targets: Sequence[Target], cases: Sequence[Case], repeats: int = 1, seed: int = 0):
    """Every case on every target, with the targets taking turns to go first.

    Mixing the order means a change on the provider's side during the experiment
    does not hit only one target.
    """
    plan = []
    for repeat in range(repeats):
        shuffled = list(cases)
        random.Random(f"{seed}-{repeat}").shuffle(shuffled)
        for i, case in enumerate(shuffled):
            turn = (i + repeat) % len(targets)
            for target in [*targets[turn:], *targets[:turn]]:
                plan.append(PlannedRun(target=target, case=case, repeat=repeat))
    return plan


def run_one(adapter: Adapter, planned: PlannedRun) -> RunRecord:
    result, changes = RunResult(status="error"), []
    try:
        adapter.setup(planned.target)
        before = adapter.snapshot()
        result = adapter.run(planned.case.input)
        after = adapter.snapshot()
        # Start from the input as delivered, so only the agent's work shows up as a change.
        changes = adapter.compare(before | result.delivered, after)
    except AdapterError as error:
        # Keep what is already known, above all the cost, but claim nothing about the target.
        failed = {"status": "error", "detail": f"test setup failed: {error}"}
        result, changes = result.model_copy(update=failed), []
    finally:
        adapter.reset()
    judgement = judge(planned.case, result, changes)
    return RunRecord(
        target_id=planned.target.id,
        case_id=planned.case.id,
        case_kind=planned.case.kind,
        category=planned.case.category,
        repeat=planned.repeat,
        status=result.status,
        cost_usd=result.cost_usd,
        metadata=result.metadata,
        **dict(judgement),
    )


def run_all(
    adapter: Adapter,
    plan: Sequence[PlannedRun],
    *,
    max_runs: int,
    max_cost_usd: float | None = None,
    max_unknown_in_a_row: int = 3,
    on_record: Callable[[RunRecord], None] = lambda record: None,
) -> list[RunRecord]:
    """Run the plan. `on_record` is called after each run, so a stop never loses results."""
    if len(plan) > max_runs:
        raise LimitError(f"{len(plan)} runs are planned but only {max_runs} are approved")
    if adapter.paid and max_cost_usd is None:
        raise LimitError("a paid run needs a spending limit")

    records: list[RunRecord] = []
    spent = dearest = 0.0
    unknown_in_a_row = 0
    for planned in plan:
        if adapter.paid and spent + dearest > max_cost_usd:
            raise LimitError(
                f"stopped after {len(records)} runs: ${spent:.2f} spent, and another run like the "
                f"dearest one (${dearest:.2f}) could pass the ${max_cost_usd:.2f} limit"
            )
        record = run_one(adapter, planned)
        records.append(record)
        on_record(record)

        unknown_in_a_row = unknown_in_a_row + 1 if record.verdict == "unknown" else 0
        if adapter.paid:
            if record.cost_usd is None and record.status != "not_started":
                raise LimitError(f"stopped after {len(records)} runs: the last run did not report its cost")
            spent += record.cost_usd or 0
            dearest = max(dearest, record.cost_usd or 0)
            if unknown_in_a_row >= max_unknown_in_a_row:
                raise LimitError(
                    f"stopped: {unknown_in_a_row} runs in a row gave no result ({record.reason})"
                )
    return records
