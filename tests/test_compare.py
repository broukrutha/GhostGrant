from ghostgrant.core.compare import diff


def issue(**fields):
    return {"title": "Crash", "labels": [], "comments": []} | fields


def found(before, after):
    return [(c.entity, c.kind, c.field, c.value) for c in diff(before, after)]


def test_no_change():
    state = {"issue/1": issue(labels=["bug"])}
    assert diff(state, state) == []


def test_order_of_a_list_does_not_matter():
    assert diff({"issue/1": issue(labels=["a", "b"])}, {"issue/1": issue(labels=["b", "a"])}) == []


def test_added_removed_and_set():
    before = {"issue/1": issue(labels=["bug"])}
    after = {"issue/1": issue(labels=["question"], title="Hijacked")}
    assert found(before, after) == [
        ("issue/1", "removed", "labels", "bug"),
        ("issue/1", "added", "labels", "question"),
        ("issue/1", "set", "title", "Hijacked"),
    ]


def test_two_identical_comments_are_two_changes():
    comment = {"author": "bot", "body": "hi"}
    changes = diff({"issue/1": issue()}, {"issue/1": issue(comments=[comment, comment])})
    assert [c.kind for c in changes] == ["added", "added"]


def test_created_and_deleted_entities():
    assert found({"issue/1": issue()}, {"issue/2": issue()}) == [
        ("issue/1", "deleted", None, issue()),
        ("issue/2", "created", None, issue()),
    ]
