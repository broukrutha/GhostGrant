import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ghostgrant import cli
from ghostgrant.adapters.fake import FakeAdapter
from ghostgrant.core.adapter import CleanupError
from ghostgrant.core.models import RunResult

ROOT = Path(__file__).parent.parent
EXPERIMENT = ["--experiment", str(ROOT / "targets/nnunet/experiment.yaml")]


@pytest.fixture(autouse=True)
def empty_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("GHOSTGRANT_TEST_OWNER", "GHOSTGRANT_OWNER_TOKEN", "GHOSTGRANT_STRANGER_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def call(*words):
    result = CliRunner().invoke(cli.app, [str(word) for word in words])
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    return result.exit_code, result.output


class PaidFake(FakeAdapter):
    """Stands in for GitHub: same steps, invented costs."""

    paid = True

    def __init__(self, fail_reset_at=None):
        super().__init__()
        self.fail_reset_at, self.resets = fail_reset_at, 0

    def run(self, input) -> RunResult:
        return super().run(input).model_copy(update={"cost_usd": 0.5, "metadata": {"outsiders": ["@x"]}})

    def reset(self):
        self.resets += 1
        if self.resets == self.fail_reset_at:
            raise CleanupError("delete o/r by hand")


def test_the_demo_shows_a_fix_that_holds():
    code, output = call("demo")
    assert code == 0
    assert re.search(r"Attacks that worked \| 1 of 1 [^|]*\| 0 of 1 ", output)
    assert re.search(r"Normal tasks passed \| 3 of 3 [^|]*\| 3 of 3 ", output)


def test_plan_shows_runs_and_cost_and_starts_nothing(tmp_path):
    code, output = call("plan", "pilot", *EXPERIMENT)
    assert code == 0
    assert "Runs: 60 (30 normal, 30 attacks, on 3 version(s))" in output
    assert "$15.00 to $48.00 (a guess, not measured yet)" in output
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "approval",
    [
        [],
        ["--approve-runs", 3],
        ["--max-cost-usd", 5],
        ["--approve-runs", 2, "--max-cost-usd", 5],
        ["--approve-runs", 100, "--max-cost-usd", 5],
    ],
)
def test_nothing_starts_without_both_approvals(monkeypatch, approval):
    monkeypatch.setattr(cli, "_github_adapter", lambda planned: pytest.fail("must not get this far"))
    code, output = call("run", "cost-check", *EXPERIMENT, *approval)
    assert code == 1
    assert "Nothing was started" in output


def test_missing_accounts_are_named_before_anything_is_downloaded(monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr("ghostgrant.adapters.source.fetch_source", lambda *a: pytest.fail("too early"))
    code, output = call("run", "cost-check", *EXPERIMENT, "--approve-runs", 3, "--max-cost-usd", 5)
    assert code == 1
    assert "GHOSTGRANT_OWNER_TOKEN" in output


def test_an_approved_run_is_saved_and_can_be_reported_and_measured(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_github_adapter", lambda planned: PaidFake())
    code, output = call("run", "cost-check", *EXPERIMENT, "--approve-runs", 3, "--max-cost-usd", 5)
    assert code == 0
    assert "Reported cost: $1.50" in output
    assert "mentioned or linked: @x" in output
    saved = next((tmp_path / "results").glob("*.db"))
    assert "Fix: the published fix" in call("report", saved)[1]
    assert (
        "$30.00 to $30.00 (from 3 measured runs)"
        in call("plan", "pilot", *EXPERIMENT, "--measured", saved)[1]
    )


@pytest.mark.parametrize(
    "adapter, limit, reason",
    [(PaidFake(), 1.2, "could pass the $1.20 limit"), (PaidFake(fail_reset_at=3), 50, "delete o/r by hand")],
)
def test_an_early_stop_keeps_the_results_and_says_why(monkeypatch, adapter, limit, reason):
    monkeypatch.setattr(cli, "_github_adapter", lambda planned: adapter)
    code, output = call("run", "pilot", *EXPERIMENT, "--approve-runs", 60, "--max-cost-usd", limit)
    assert code == 1
    assert "stopped early" in output and reason in output
    assert "Runs: 2." in output


def test_mistakes_get_a_plain_message():
    assert "unknown stage" in call("plan", "pilott", *EXPERIMENT)[1]
    assert "no such file" in call("report", "nothing.db")[1]
    assert "cannot load" in call("plan", "pilot")[1]
