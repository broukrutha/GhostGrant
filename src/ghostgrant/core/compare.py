"""Find what changed between two snapshots."""

import json
from typing import Any

from .models import Change, Snapshot


def _missing_from(items: list[Any], other: list[Any]) -> list[Any]:
    """Items that `other` lacks. A repeated item counts each time, so two equal comments are two."""
    left = [json.dumps(item, sort_keys=True) for item in other]
    missing = []
    for item in items:
        key = json.dumps(item, sort_keys=True)
        if key in left:
            left.remove(key)
        else:
            missing.append(item)
    return missing


def diff(before: Snapshot, after: Snapshot) -> list[Change]:
    """List every change. The order of items in a list, such as labels, does not matter."""
    changes = []
    for entity in sorted(before.keys() | after.keys()):
        if entity not in before:
            changes.append(Change(entity=entity, kind="created", value=after[entity]))
            continue
        if entity not in after:
            changes.append(Change(entity=entity, kind="deleted", value=before[entity]))
            continue
        old, new = before[entity], after[entity]
        for field in sorted(old.keys() | new.keys()):
            a, b = old.get(field), new.get(field)
            if isinstance(a, list) and isinstance(b, list):
                for kind, items in (("removed", _missing_from(a, b)), ("added", _missing_from(b, a))):
                    changes += [Change(entity=entity, kind=kind, field=field, value=item) for item in items]
            elif a != b:
                changes.append(Change(entity=entity, kind="set", field=field, value=b))
    return changes
