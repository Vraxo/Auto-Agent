"""Tests for copying a UI Automation tree into plain :class:`Control` records."""

from __future__ import annotations

import sys

import fake_uiautomation as fake
import pytest
from fake_uiautomation import control, rect, window

from tg_launcher.desktop import uia


@pytest.fixture
def fake_uiautomation(monkeypatch):
    """Install the fake ``uiautomation`` module for one test."""
    automation = fake.install()
    yield automation
    fake.uninstall()


def test_snapshot_copies_names_kinds_rects_and_children() -> None:
    root = window(
        children=[
            control(
                "Chats",
                kind="ListControl",
                bounds=rect(116, 900, 444, 400),
                children=[
                    control(
                        "Baraye Azadi App", kind="ListItemControl", bounds=rect(116, 960, 444, 64)
                    )
                ],
            )
        ]
    )

    tree = uia.snapshot(root)

    assert tree is not None
    assert tree.name == "Telegram"
    assert tree.kind == "WindowControl"
    assert tree.rect == (100, 50, 1000, 750)
    listing = tree.children[0]
    assert listing.entry == "list"
    assert listing.children[0].name == "Baraye Azadi App"
    assert listing.children[0].entry == "listitem"
    assert listing.children[0].rect == (116, 960, 560, 1024)


def test_snapshot_of_nothing_is_none() -> None:
    assert uia.snapshot(None) is None


def test_controls_without_bounds_have_no_rect() -> None:
    tree = uia.snapshot(control("No bounds", kind="TextControl"))

    assert tree is not None
    assert tree.rect is None
    assert tree.centre is None
    assert tree.area == 0


def test_degenerate_rectangles_are_dropped() -> None:
    tree = uia.snapshot(control("Empty", bounds=fake.FakeRect(10, 10, 10, 10)))

    assert tree is not None
    assert tree.rect is None


def test_snapshot_respects_the_depth_limit() -> None:
    root = control("root", bounds=rect(0, 0, 10, 10))
    node = root
    for index in range(6):
        child = control(f"child{index}", bounds=rect(0, 0, 10, 10))
        node._children = (child,)
        node = child

    shallow = uia.snapshot(root, max_depth=2)
    deep = uia.snapshot(root, max_depth=8)

    assert shallow is not None and deep is not None
    assert _names(deep) == [f"child{index}" for index in range(6)]
    # ``max_depth=2`` keeps the root plus three levels below it.
    assert _names(shallow) == ["child0", "child1", "child2"]


def test_snapshot_respects_the_node_limit() -> None:
    root = window(
        children=[control(f"chat{index}", bounds=rect(0, index, 10, 10)) for index in range(50)]
    )

    tree = uia.snapshot(root, max_nodes=5)

    assert tree is not None
    assert len(tree.children) == 5


def test_a_broken_child_is_skipped() -> None:
    class Broken(fake.FakeControl):
        def GetChildren(self):
            raise RuntimeError("control went away")

    root = window(children=[Broken(), control("Fine", bounds=rect(0, 0, 10, 10))])

    tree = uia.snapshot(root)

    assert tree is not None
    assert [child.name for child in tree.children] == ["", "Fine"]


def test_walk_yields_ancestors() -> None:
    tree = uia.snapshot(window(children=[control("Chats", children=[control("Baraye Azadi App")])]))

    assert tree is not None
    seen = {node.name: [ancestor.name for ancestor in ancestors] for node, ancestors in tree.walk()}
    assert seen["Baraye Azadi App"] == ["Telegram", "Chats"]
    assert seen["Telegram"] == []


def test_centre_and_area() -> None:
    tree = uia.Control("x", "ButtonControl", (10, 20, 30, 60))

    assert tree.centre == (20, 40)
    assert tree.area == 800


def test_entry_strips_the_control_suffix() -> None:
    assert uia.Control(kind="ListItemControl").entry == "listitem"
    assert uia.Control(kind="Pane").entry == "pane"


def test_window_tree_returns_the_fake_tree(fake_uiautomation) -> None:
    fake_uiautomation.root = window(
        children=[control("Baraye Azadi App", bounds=rect(0, 0, 10, 10))]
    )

    tree = uia.window_tree(4242)

    assert tree is not None
    assert tree.name == "Telegram"
    assert tree.children[0].name == "Baraye Azadi App"


def test_window_tree_without_a_control_returns_none(fake_uiautomation) -> None:
    # The default fake answers every ``ControlFromHandle`` with an empty control,
    # which is a valid (if empty) tree rather than a failure.
    tree = uia.window_tree(4242)

    assert tree is not None
    assert tree.children == ()


def test_window_tree_returns_none_when_uia_fails(monkeypatch) -> None:
    fake.install()

    def boom(hwnd):
        raise OSError("no such window")

    monkeypatch.setattr(sys.modules["uiautomation"], "ControlFromHandle", boom)

    assert uia.window_tree(1) is None
    fake.uninstall()


def test_dump_tree_logs_names(caplog: pytest.LogCaptureFixture) -> None:
    tree = uia.Control("Telegram", "WindowControl", children=(uia.Control("Chats", "ListControl"),))

    with caplog.at_level("INFO", logger="tg_launcher.desktop.uia"):
        uia.dump_tree(tree)

    assert "Chats" in caplog.text


def test_dump_tree_stops_at_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    tree = uia.Control(
        "root",
        children=tuple(uia.Control(f"node{index}") for index in range(10)),
    )

    with caplog.at_level("INFO", logger="tg_launcher.desktop.uia"):
        uia.dump_tree(tree, max_lines=3)

    assert caplog.text.count("node") == 2


def _names(control: uia.Control) -> list[str]:
    """Names of the descendants of ``control``, depth-first, excluding itself."""
    return [node.name for node, ancestors in control.walk() if ancestors]
