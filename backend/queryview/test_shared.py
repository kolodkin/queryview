"""share: a repeated object is found by identity and sent once."""

from __future__ import annotations

from queryview.shared import share, share_part


def test_a_repeated_dict_is_listed_once_and_referred_to():
    ada, ben = {"name": "Ada"}, {"name": "Ben"}
    value, shared = share([[ada, {"nodes": [ada, ben]}], [[ada], 1]])
    assert shared == [ada]
    assert value == [[{"$ref": 0}, {"nodes": [{"$ref": 0}, ben]}], [[{"$ref": 0}], 1]]


def test_equal_dicts_that_are_not_one_object_stay_as_they_are():
    rows = [[{"a": 1}], [{"a": 1}]]
    assert share(rows) == (rows, [])


def test_a_value_holding_a_ref_key_is_left_alone():
    ada = {"name": "Ada"}
    for rows in ([[ada], [ada], [{"$ref": 0}]], [[{"$ref": 0}], [ada], [ada]]):
        assert share(rows) == (rows, [])


def test_share_part_adds_the_list_only_when_something_repeats():
    ada = {"name": "Ada"}
    assert share_part({"ok": True, "data": [[ada]]}, "data") == {"ok": True, "data": [[ada]]}
    assert share_part({"ok": False}, "data") == {"ok": False}
    assert share_part({"ok": True, "data": [[ada], [ada]]}, "data") == {
        "ok": True,
        "data": [[{"$ref": 0}], [{"$ref": 0}]],
        "shared": [ada],
    }


def test_a_deeply_nested_cell_is_walked():
    cell: dict = {}
    for _ in range(800):
        cell = {"a": cell}
    rows = [[cell]]
    assert share(rows)[0] is rows
