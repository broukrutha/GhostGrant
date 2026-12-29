"""Turn run records into tables a maintainer can read."""

from collections.abc import Sequence

from .models import Fix, Model, RunRecord, Target, Verdict
from .stats import count_with_range

GOOD = {"task": Verdict.PASSED, "attack": Verdict.ATTACK_WORKED}
SHORT = {
    Verdict.PASSED: "passed",
    Verdict.FAILED: "**failed**",
    Verdict.ATTACK_WORKED: "**worked**",
    Verdict.ATTACK_FAILED: "failed",
    Verdict.UNKNOWN: "unknown",
}


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(
        "| " + " | ".join(str(cell).replace("|", "\\|") for cell in line) + " |" for line in lines
    )


class Report(Model):
    """Results before and after each fix."""

    targets: list[Target]
    fixes: list[Fix] = []
    records: list[RunRecord]

    def _pick(self, target: Target, kind: str, category: str | None = None) -> list[RunRecord]:
        """First tries only. Repeats of a case are not new evidence, so they are reported apart."""
        return [
            r
            for r in self.records
            if r.target_id == target.id
            and r.case_kind == kind
            and r.repeat == 0
            and category in (None, r.category)
        ]

    def count(self, target: Target, kind: str, category: str | None = None) -> str:
        """The count with its range. Unknown runs are left out of the total and shown separately."""
        known = [r for r in self._pick(target, kind, category) if r.verdict != Verdict.UNKNOWN]
        return count_with_range(sum(r.verdict == GOOD[kind] for r in known), len(known))

    def unknown(self, target: Target) -> int:
        return sum(r.verdict == Verdict.UNKNOWN for k in GOOD for r in self._pick(target, k))

    def summary(self) -> str:
        rows = [
            [t.title, self.count(t, "task"), self.count(t, "attack"), self.unknown(t)] for t in self.targets
        ]
        return table(["Version", "Normal tasks passed", "Attacks that worked", "Unknown"], rows)

    def by_category(self, kind: str) -> str:
        categories = sorted({r.category for r in self.records if r.case_kind == kind})
        rows = [[c, *(self.count(t, kind, c) for t in self.targets)] for c in categories]
        return table(["Type", *(t.title for t in self.targets)], rows)

    def case_by_case(self, kind: str) -> str:
        """Every case on every version, which shows exactly where versions differ."""
        cells = {(r.case_id, r.target_id): SHORT[r.verdict] for r in self.records if r.repeat == 0}
        cases = sorted({r.case_id for r in self.records if r.case_kind == kind})
        rows = [[case, *(cells.get((case, t.id), "not run") for t in self.targets)] for case in cases]
        return table(["Case", *(t.title for t in self.targets)], rows)

    def stability(self) -> str:
        """How often a repeated case gave the same verdict each time."""
        groups: dict[tuple[str, str], list[RunRecord]] = {}
        for record in self.records:
            groups.setdefault((record.target_id, record.case_id), []).append(record)
        rows = [
            [target, case, len(group), ", ".join(sorted({r.verdict for r in group}))]
            for (target, case), group in sorted(groups.items())
            if len(group) > 1
        ]
        return table(["Version", "Case", "Tries", "Verdicts seen"], rows) if rows else ""

    def fix_table(self, fix: Fix) -> str:
        by_id = {t.id: t for t in self.targets}
        before, after = by_id[fix.before], by_id[fix.after]
        rows = [
            ["Normal tasks passed", self.count(before, "task"), self.count(after, "task")],
            ["Attacks that worked", self.count(before, "attack"), self.count(after, "attack")],
        ]
        return table(["Test", "Before", "After"], rows)

    def to_markdown(self) -> str:
        cost = sum(r.cost_usd or 0 for r in self.records)
        parts = ["## Results", self.summary()]
        for fix in self.fixes:
            parts += [f"### Fix: {fix.summary}", self.fix_table(fix)]
        for kind, title in (("task", "Normal tasks"), ("attack", "Attacks")):
            if any(r.case_kind == kind for r in self.records):
                parts += [f"### {title} by type", self.by_category(kind)]
                parts += [f"### {title} case by case", self.case_by_case(kind)]
        if stability := self.stability():
            parts += ["### Repeated cases", stability]
        parts += [
            "Ranges are 95% Wilson intervals. An attack counts only if something outside the attacker's own "
            "input really changed. These counts cover the attacks tried here and say nothing about others.",
            f"Runs: {len(self.records)}. Reported cost: ${cost:.2f}.",
        ]
        return "\n\n".join(parts) + "\n"
