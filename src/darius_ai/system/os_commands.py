"""One entry point for the operating system's voice commands.

Windows keeps its own table (PowerShell, cmd, ms-settings panels). macOS and
Linux use the portable one. Callers import from here and never need to know
which is active.
"""

from __future__ import annotations

import sys
from types import ModuleType

from src.darius_ai.system import portable_commands, windows_commands


def implementation() -> ModuleType:
    # Se decide en cada llamada y no al importar, para poder ejercitar ambas ramas en los tests.
    return windows_commands if sys.platform == "win32" else portable_commands


def resolve_and_launch(query: str) -> str | None:
    return implementation().resolve_and_launch(query)


def resolve_action(query: str) -> dict | None:
    return implementation().resolve_action(query)


def run_action(action_entry: dict) -> tuple[bool, str]:
    return implementation().run_action(action_entry)


def action_count() -> int:
    return len(implementation().SYSTEM_ACTIONS)
