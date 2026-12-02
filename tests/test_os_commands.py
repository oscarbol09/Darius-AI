"""The facade picks the Windows or the portable table for the running system."""

import sys

import pytest

from src.darius_ai.system import os_commands, portable_commands, windows_commands


@pytest.mark.parametrize(
    ("platform", "module"),
    [("win32", windows_commands), ("linux", portable_commands), ("darwin", portable_commands)],
)
def test_the_table_follows_the_platform(monkeypatch, platform, module):
    monkeypatch.setattr(sys, "platform", platform)
    assert os_commands.implementation() is module


def test_calls_are_forwarded_to_the_active_table(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(portable_commands, "resolve_and_launch", lambda q: f"launched {q}")
    monkeypatch.setattr(portable_commands, "resolve_action", lambda q: {"desc": q})
    monkeypatch.setattr(portable_commands, "run_action", lambda e: (True, e["desc"]))
    assert os_commands.resolve_and_launch("x") == "launched x"
    assert os_commands.resolve_action("y") == {"desc": "y"}
    assert os_commands.run_action({"desc": "z"}) == (True, "z")


def test_action_count_counts_the_active_table(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    windows_total = os_commands.action_count()
    monkeypatch.setattr(sys, "platform", "linux")
    portable_total = os_commands.action_count()
    assert windows_total == len(windows_commands.SYSTEM_ACTIONS)
    assert 0 < portable_total < windows_total
