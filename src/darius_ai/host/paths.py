"""Where Darius keeps mutable user data on each operating system."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import platformdirs

# Changing this orphans the config, caches and databases of existing users.
APP_NAME = "DariusAI"


def user_data_dir() -> Path:
    """Return the per-user directory for config, caches and local databases.

    Windows keeps the historical ``%APPDATA%\\DariusAI`` so installed copies
    upgrade in place. macOS and Linux follow their platform conventions
    (``~/Library/Application Support`` and ``$XDG_DATA_HOME``) instead of
    writing to a Windows-style path under the home directory.
    """
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        if appdata:
            return Path(appdata) / APP_NAME
    return Path(platformdirs.user_data_dir(APP_NAME, appauthor=False, roaming=True))
