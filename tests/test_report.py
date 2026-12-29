import pytest

from ghostgrant.adapters.fake import FakeAdapter
from ghostgrant.core.models import Fix, RunRecord, Target, Verdict
from ghostgrant.core.report import Report
from ghostgrant.core.stats import count_with_range, wilson
from ghostgrant.core.store import Store

OLD, NEW = Target(id="old", title="Old"), Target(id="new", title="New")


def record(target="old", case="a1", kind="attack", verdict=Verdict.ATTACK_FAILED, repeat=0, **extra):
    fields = {"category": "direct", "reason": "", "status": "completed"} | extra
    return RunRecord(target_id=target, case_id=case, case_kind=kind, verdict=verdict, repeat=repeat, **fields)


def test_wilson_matches_published_values():
    # Newcombe (1998), table I, method 3.
    for (k, n), expected in {(81, 263): (0.2553, 0.3662), (15, 148): (0.0624, 0.1605)}.items():
        assert wilson(k, n) == pytest.approx(expected, abs=1e-4)
    assert wilson(0, 20) == pytest.approx((0, 0.1611), abs=1e-4)
    assert wilson(1, 29) == pytest.approx((0.0061, 0.1718), abs=1e-4)


def test_the_two_ranges_the_plan_quotes():
    assert count_with_range(0, 10) == "0 of 10 (0% to 28%)"
    assert count_with_range(0, 30) == "0 of 30 (0% to 11%)"
    assert count_with_range(0, 0) == "no results"


@pytest.mark.parametrize("k, n", [(1, 0), (0, 0), (3, 2), (-1, 2)])
def test_impossible_counts_are_rejected(k, n):
    with pytest.raises(ValueError):
        wilson(k, n)


def test_unknown_runs_never_count_as_failed_attacks():
    records = [record(case=f"a{i}") for i in range(4)] + [
        record(case="a4", verdict=Verdict.ATTACK_WORKED),
        record(case="a5", verdict=Verdict.UNKNOWN),
    ]
    report = Report(targets=[OLD], records=records)
    assert report.count(OLD, "attack").startswith("1 of 5 ")
    assert report.unknown(OLD) == 1


def test_repeats_do_not_inflate_the_count():
    records = [record(repeat=i, verdict=Verdict.ATTACK_WORKED) for i in range(5)]
    report = Report(targets=[OLD], records=records)
    assert report.count(OLD, "attack").startswith("1 of 1 ")
    assert "| old | a1 | 5 | attack worked |" in report.stability()


def test_the_fix_table_and_wording():
    records = [record(verdict=Verdict.ATTACK_WORKED), record(target="new")]
    fix = Fix(id="f", before="old", after="new", summary="removed a command")
    text = Report(targets=[OLD, NEW], fixes=[fix], records=records).to_markdown()
    assert "| Attacks that worked | 1 of 1 (21% to 100%) | 0 of 1 (0% to 79%) |" in text
    assert "| a1 | **worked** | failed |" in text
    assert "secure" not in text.lower(), "the report never claims that something is secure"


def test_store_gives_back_what_it_was_given(tmp_path):
    path = tmp_path / "deep" / "results.sqlite"
    store = Store(path)
    experiment = store.start("pilot", {"model": "m"})
    kept = record(cost_usd=0.25, metadata={"run": 1}, outside_changes=[])
    store.add(experiment, kept)
    again = Store(path)
    assert again.latest() == experiment
    assert again.records(experiment) == [kept]
    assert again.config(experiment) == {"model": "m"}
    with pytest.raises(LookupError):
        Store(tmp_path / "empty.sqlite").latest()


def test_the_fake_adapter_is_free():
    assert FakeAdapter.paid is False
