"""The file helper under the three stores: a folder's files, its rev, moves."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from queryview import itemfiles


def test_write_then_read_holds_exactly_files(tmp_path):
    d = tmp_path / "a"
    itemfiles.write(d, {"x.txt": "1", "y.txt": "2"}, ("x.txt", "y.txt"), "item")
    itemfiles.write(d, {"x.txt": "3"}, ("x.txt", "y.txt"), "item")
    assert itemfiles.read(d, ("x.txt", "y.txt")) == {"x.txt": "3"}
    assert itemfiles.read(tmp_path / "none", ("x.txt",)) is None


def test_write_keeps_line_endings_as_given(tmp_path):
    itemfiles.write(tmp_path / "a", {"x.txt": "1\r\n2\n"}, ("x.txt",), "item")
    assert (tmp_path / "a" / "x.txt").read_bytes() == b"1\r\n2\n"
    assert itemfiles.read(tmp_path / "a", ("x.txt",)) == {"x.txt": "1\r\n2\n"}


def test_rev_changes_with_content(tmp_path):
    d = tmp_path / "a"
    itemfiles.write(d, {"x.txt": "1"}, ("x.txt",), "item")
    r = itemfiles.rev(d, ("x.txt", "y.txt"))
    (d / "x.txt").write_text("2")
    assert r and itemfiles.rev(d, ("x.txt", "y.txt")) != r
    (d / "x.txt").write_text("1")
    assert itemfiles.rev(d, ("x.txt", "y.txt")) == r
    assert itemfiles.rev(tmp_path / "none", ("x.txt",)) is None


def test_updated_at_is_the_newest_file(tmp_path):
    d = tmp_path / "a"
    itemfiles.write(d, {"x.txt": "1", "y.txt": "2"}, ("x.txt", "y.txt"), "item")
    os.utime(d / "x.txt", (1000, 1000))
    os.utime(d / "y.txt", (2000, 2000))
    assert itemfiles.updated_at(d, ("x.txt", "y.txt")) == 2_000_000


def test_folders_lists_sorted_and_skips_dot_names_and_files(tmp_path):
    for n in ("b", "a", ".renaming"):
        (tmp_path / n).mkdir()
    (tmp_path / "file.txt").write_text("x")
    assert itemfiles.folders(tmp_path) == ["a", "b"]
    assert itemfiles.folders(tmp_path / "none") == []


def test_move_case_only(tmp_path):
    itemfiles.write(tmp_path / "sales", {"x": "1"}, ("x",), "item")
    itemfiles.move(tmp_path / "sales", tmp_path / "Sales")
    assert itemfiles.folders(tmp_path) == ["Sales"]


def test_check_name(tmp_path):
    itemfiles.write(tmp_path / "Sales", {"x": "1"}, ("x",), "item")
    itemfiles.check_name(tmp_path, "Sales", "item")  # there already: not new
    itemfiles.check_name(tmp_path, "x" * 255, "item")
    for name, also, status in (
        ("sales", (), 409),
        ("Orders", ("orders",), 409),
        ("..", (), 409),
        ("x" * 256, (), 400),
        ("é" * 128, (), 400),  # 256 bytes
    ):
        with pytest.raises(itemfiles.ItemError) as e:
            itemfiles.check_name(tmp_path, name, "item", also=also)
        assert e.value.status == status, name


def test_write_leaves_files_that_are_not_the_items(tmp_path):
    d = tmp_path / "a"
    itemfiles.write(d, {"x.txt": "1", "y.txt": "2"}, ("x.txt", "y.txt"), "item")
    (d / "NOTES.md").write_text("mine")
    itemfiles.write(d, {"x.txt": "3"}, ("x.txt", "y.txt"), "item")
    assert sorted(p.name for p in d.iterdir()) == ["NOTES.md", "x.txt"]


def test_only_a_plain_name_is_a_folder_name():
    assert itemfiles.is_folder_name("stock") and itemfiles.is_folder_name("Sales %2F EU")
    for bad in ("", ".", "..", "a/b", "a\\b", "a\0b"):
        assert not itemfiles.is_folder_name(bad), bad


def test_a_case_only_move_that_fails_puts_the_folder_back(tmp_path, monkeypatch):
    itemfiles.write(tmp_path / "sales", {"x": "1"}, ("x",), "item")
    rename = Path.rename

    def failing(self, target):
        if Path(target).name == "Sales":
            raise OSError("disk says no")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", failing)
    with pytest.raises(OSError, match="disk says no"):
        itemfiles.move(tmp_path / "sales", tmp_path / "Sales")
    assert [p.name for p in tmp_path.iterdir()] == ["sales"]


def test_delete_removes_the_items_files_and_keeps_others(tmp_path):
    itemfiles.write(tmp_path / "deploy", {"x": "1"}, ("x", "y"), "item")
    (tmp_path / "deploy" / "run.sh").write_text("mine")
    itemfiles.delete(tmp_path, "deploy", ("x", "y"), "item")
    assert [p.name for p in (tmp_path / "deploy").iterdir()] == ["run.sh"]
    itemfiles.write(tmp_path / "plain", {"x": "1"}, ("x", "y"), "item")
    itemfiles.delete(tmp_path, "plain", ("x", "y"), "item")
    assert not (tmp_path / "plain").exists()  # nothing else in it: the folder goes too


def test_a_disk_refusal_while_looking_the_item_up_is_a_409(tmp_path, monkeypatch):
    def refuse(*_):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(itemfiles, "is_item", refuse)
    for change in (
        lambda: itemfiles.delete(tmp_path, "a", ("x",), "item"),
        lambda: itemfiles.rename(tmp_path, "a", "b", ("x",), "item"),
    ):
        with pytest.raises(itemfiles.ItemError, match="Permission denied") as e:
            change()
        assert e.value.status == 409


def test_a_rename_never_lands_on_a_folder_that_is_there(tmp_path):
    itemfiles.write(tmp_path / "a", {"x": "1"}, ("x",), "item")
    for held in ("b", ".kept"):
        (tmp_path / held).mkdir()
        with pytest.raises(itemfiles.ItemError, match="already exists"):
            itemfiles.rename(tmp_path, "a", held, ("x",), "item")
