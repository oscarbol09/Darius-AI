"""Voice commands for macOS and Linux, the counterpart of windows_commands.

The spoken phrases are shared with the Windows tables: every entry borrows the
aliases of the Windows command with the same name, so "abre la calculadora" or
"bloquea la pantalla" work the same everywhere. Only what has no equivalent
(registry, WMI, netsh, ms-settings panels, window management) is left out; a
phrase that does not resolve simply returns None and the caller falls back to
its other paths.

Actions written in Python (timers, briefings, media keys...) are platform
neutral and are reused untouched, including their runner.
"""

from __future__ import annotations

import logging
import platform
import shutil
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import platformdirs
import psutil

from src.darius_ai.host.base import ActionResult
from src.darius_ai.host.paths import system_disk_root
from src.darius_ai.host.registry import get_host
from src.darius_ai.system import windows_commands as _win

log = logging.getLogger("DARIUS.PortableCMD")

_GIB = 1024**3
_which = shutil.which

# Python actions that drive Win32 windows and monitors; they return when the
# window-management layer is ported.
_WINDOW_MANAGEMENT = frozenset(
    {
        "workspace_darius_welcome",
        "workspace_welcome",
        "workspace_dev",
        "workspace_trading",
        "workspace_cursor",
        "workspace_monitors",
    }
)


# ═════════════════════════════════════════════════════════════════════════════
#  APLICACIONES Y CARPETAS
# ═════════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class _App:
    desc: str
    mac: str | None = None  # nombre de la aplicación para `open -a`
    mac_uri: str | None = None  # alternativa a `mac` cuando la app se abre con un URI
    linux: tuple[str, ...] = ()  # binarios candidatos, por orden de preferencia
    target: Callable[[], str] | None = None  # carpeta o URI que abre el gestor de archivos


def _trash() -> str:
    return str(Path.home() / ".Trash") if sys.platform == "darwin" else "trash:///"


_SYSTEM_MONITOR = (
    "gnome-system-monitor",
    "plasma-systemmonitor",
    "ksysguard",
    "xfce4-taskmanager",
    "mate-system-monitor",
)

_APPS: dict[str, _App] = {
    "calculadora": _App("Calculadora", "Calculator", linux=("gnome-calculator", "kcalc", "mate-calc", "galculator")),
    "bloc de notas": _App(
        "Editor de texto", "TextEdit", linux=("gnome-text-editor", "gedit", "kate", "mousepad", "xed", "pluma")
    ),
    "explorador de archivos": _App("Explorador de archivos", target=lambda: str(Path.home())),
    "chrome": _App(
        "Google Chrome",
        "Google Chrome",
        linux=("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"),
    ),
    "firefox": _App("Mozilla Firefox", "Firefox", linux=("firefox",)),
    "brave": _App("Brave Browser", "Brave Browser", linux=("brave-browser", "brave")),
    "edge": _App("Microsoft Edge", "Microsoft Edge", linux=("microsoft-edge", "microsoft-edge-stable")),
    # platformdirs respeta las carpetas localizadas de XDG ("Descargas", "Escritorio"...).
    "descargas": _App("Carpeta Descargas", target=platformdirs.user_downloads_dir),
    "documentos": _App("Documentos", target=platformdirs.user_documents_dir),
    "escritorio": _App("Escritorio", target=platformdirs.user_desktop_dir),
    "papelera": _App("Papelera", target=_trash),
    "configuracion": _App(
        "Configuración del sistema",
        mac_uri="x-apple.systempreferences:",
        linux=(
            "gnome-control-center",
            "systemsettings",
            "xfce4-settings-manager",
            "cinnamon-settings",
            "mate-control-center",
        ),
    ),
    "terminal de windows": _App(
        "Terminal",
        "Terminal",
        linux=("gnome-terminal", "konsole", "xfce4-terminal", "kitty", "alacritty", "xterm"),
    ),
    "monitor de recursos": _App("Monitor del sistema", "Activity Monitor", linux=_SYSTEM_MONITOR),
    "administrador de tareas": _App("Monitor del sistema", "Activity Monitor", linux=_SYSTEM_MONITOR),
}


def _launch(app: _App) -> bool:
    host = get_host()
    if app.target is not None:
        return host.open_target(app.target()).ok
    if sys.platform == "darwin":
        if app.mac_uri:
            return host.open_target(app.mac_uri).ok
        return app.mac is not None and host.launch_app(app.mac).ok
    for binary in app.linux:
        if _which(binary):
            return host.launch_app(binary).ok
    return False


_APP_TABLE, _APP_KEYS = _win._build_table({name: {"aliases": _win.WINDOWS_COMMANDS[name]["aliases"]} for name in _APPS})


def resolve_and_launch(query: str) -> str | None:
    canonical = _win._resolve(query, _APP_TABLE, _APP_KEYS, _win._WIN_CUTOFF)
    if canonical is None:
        return None
    app = _APPS[canonical]
    return app.desc if _launch(app) else None


# ═════════════════════════════════════════════════════════════════════════════
#  ACCIONES DEL SISTEMA
# ═════════════════════════════════════════════════════════════════════════════

Handler = Callable[[], tuple[bool, str]]


def _from_host(result: ActionResult, done: str) -> tuple[bool, str]:
    if result.ok:
        return True, done
    return False, result.message or "Acción no soportada en este sistema"


def _ram() -> tuple[bool, str]:
    memory = psutil.virtual_memory()
    return (
        True,
        f"Memoria RAM: {memory.used / _GIB:.1f} GB usados de {memory.total / _GIB:.1f} GB ({memory.percent:.0f}%)",
    )


def _cpu() -> tuple[bool, str]:
    return True, f"Uso de CPU: {psutil.cpu_percent(interval=0.5):.0f}%"


def _disk() -> tuple[bool, str]:
    root = system_disk_root()
    usage = psutil.disk_usage(root)
    return True, (
        f"Disco {root}: {usage.free / _GIB:.1f} GB libres de {usage.total / _GIB:.1f} GB ({usage.percent:.0f}% usado)"
    )


def _uptime() -> tuple[bool, str]:
    seconds = int(time.time() - psutil.boot_time())
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    return True, f"Tiempo encendido: {days} días, {hours} horas y {rest // 60} minutos"


def _ip() -> tuple[bool, str]:
    found = [
        f"{address.address} ({interface})"
        for interface, addresses in psutil.net_if_addrs().items()
        for address in addresses
        if address.family == socket.AF_INET and not address.address.startswith("127.")
    ]
    if not found:
        return False, "No hay una dirección IP local: el equipo parece estar sin red."
    return True, "IP local: " + ", ".join(found)


def _processor() -> tuple[bool, str]:
    name = platform.processor() or platform.machine()
    return True, f"{name}, {psutil.cpu_count(logical=True)} núcleos lógicos"


def _os_version() -> tuple[bool, str]:
    return True, platform.platform()


def _bridge():
    from src.darius_ai.core.agentic_bridge import bridge

    return bridge


# Entradas con el mismo nombre que su equivalente de Windows para heredar sus alias de voz:
#   nombre canónico -> (manejador, descripción propia si la de Windows menciona Windows)
_HANDLERS: dict[str, tuple[Handler, str | None]] = {
    "bloquear pantalla": (lambda: _from_host(get_host().lock_screen(), "Pantalla bloqueada"), None),
    "suspender equipo": (lambda: _from_host(get_host().sleep(), "Equipo suspendido"), None),
    "cerrar sesion": (lambda: _from_host(get_host().log_out(), "Sesión cerrada"), None),
    "ver uso de ram": (_ram, None),
    "ver uso de cpu": (_cpu, None),
    "ver espacio en disco": (_disk, None),
    "tiempo encendido": (_uptime, None),
    "ver ip": (_ip, None),
    "ver procesador": (_processor, None),
    "ver version de windows": (_os_version, "Ver versión del sistema operativo"),
    "resumen del sistema": (lambda: _bridge().get_system_summary(), None),
    "procesos que mas consumen": (lambda: _bridge().get_top_processes(5), None),
    "limpiar cache dns": (lambda: _bridge().flush_dns(), None),
    "ver prs de github": (lambda: _bridge().execute_gh("pr list"), None),
    "ver estado de git": (lambda: _bridge().execute_git("status --short"), None),
}


def _build_actions() -> dict[str, dict]:
    actions: dict[str, dict] = {}
    for name, entry in _win.SYSTEM_ACTIONS.items():
        action = entry["action"]
        if action["type"] == "python" and action["run"] not in _WINDOW_MANAGEMENT:
            actions[name] = entry
    for name, (_, desc) in _HANDLERS.items():
        entry = {key: value for key, value in _win.SYSTEM_ACTIONS[name].items() if key != "action"}
        entry["action"] = {"type": "portable", "run": name}
        if desc:
            entry["desc"] = desc
        actions[name] = entry
    return actions


SYSTEM_ACTIONS: dict[str, dict] = _build_actions()
_ACT_TABLE, _ACT_KEYS = _win._build_table(SYSTEM_ACTIONS)


def resolve_action(query: str) -> dict | None:
    canonical = _win._resolve(query, _ACT_TABLE, _ACT_KEYS, _win._ACT_CUTOFF)
    if canonical is None:
        return None
    entry = SYSTEM_ACTIONS[canonical].copy()
    entry["canonical"] = canonical
    return entry


def run_action(action_entry: dict) -> tuple[bool, str]:
    action = action_entry["action"]
    if action["type"] != "portable":
        return _win.run_action(action_entry)
    try:
        return _HANDLERS[action["run"]][0]()
    except Exception as exc:
        log.warning(f"La acción '{action['run']}' falló: {exc}")
        return False, str(exc)
