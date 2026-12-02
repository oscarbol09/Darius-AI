"""
config_loader.py — Cargador de configuración local para DARIUS AI
=================================================================
Lee config.json del directorio del proyecto y expone un objeto `cfg`
con acceso tipado a todos los parámetros configurables.

Si config.json no existe, lo crea con los valores por defecto, de forma
que el usuario siempre disponga de un archivo editable en disco.

Uso en main.py:
    from src.darius_ai.core.config_loader import cfg

    assistant_name = cfg.assistant_name   # "darius"
    user_name      = cfg.user_name        # "Oscar"
    vault_path     = cfg.obsidian_vault_path
"""

import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

from src.darius_ai.host.paths import user_data_dir

log = logging.getLogger("DARIUS.Config")


def get_user_data_dir() -> Path:
    """
    Retorna el directorio para almacenar datos mutables del usuario.
    Si se ejecuta empaquetado (sys.frozen), usa el directorio de datos del sistema
    (%APPDATA%/DariusAI, ~/Library/Application Support/DariusAI o $XDG_DATA_HOME/DariusAI).
    Si se ejecuta desde el código fuente, usa .darius_data en la raíz del proyecto.
    """
    if getattr(sys, "frozen", False):
        data_dir = user_data_dir()
    else:
        project_root = Path(__file__).resolve().parents[3]
        data_dir = project_root / ".darius_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_app_resource_dir() -> Path:
    """
    Retorna el directorio de recursos de solo lectura empaquetados con la aplicación.
    """
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)  # PyInstaller
        return Path(sys.executable).resolve().parent  # Nuitka / Onedir
    return Path(__file__).resolve().parents[3]


_BASE_DIR = Path(__file__).parent
_CONFIG_FILE = get_user_data_dir() / "config.json"

# Valores por defecto: garantizan arranque seguro aunque falte config.json
_DEFAULTS: dict = {
    "assistant": {
        "name": "darius",
        "user_name": "Oscar",
        "language": "en",
    },
    "gemini": {
        "model": "gemini-3.5-flash-lite",
        "max_tokens": 800,
        "temperature": 0.7,
        "history_turns": 10,
    },
    "llm": {
        "active_provider": "gemini",
        "gemini_api_key": "",
        "gemini_model": "gemini-3.5-flash-lite",
        "antigravity_api_key": "",
        "antigravity_model": "antigravity-core",
        "openai_api_key": "",
        "openai_model": "gpt-4o-mini",
        "openrouter_api_key": "",
        "openrouter_model": "openrouter/free",
        "nvidia_api_key": "",
        "nvidia_model": "nvidia/llama-3.1-nemotron-70b-instruct",
        "groq_api_key": "",
        "groq_model": "llama-3.3-70b-versatile",
        "ollama_base_url": "http://localhost:11434/v1",
        "ollama_model": "llama3.2:3b",
        "custom_base_url": "http://localhost:1234/v1",
        "custom_api_key": "",
        "custom_model": "local-model",
        "fallback_enabled": True,
    },
    "antigravity": {
        "api_key": "",
        "model": "antigravity-core",
    },
    "tts": {
        "engine": "sapi",
        "rate": 1,
        "volume": 100,
    },
    "elevenlabs": {
        "api_key": "",
        "voice_id": "",
        "model_id": "eleven_multilingual_v2",
        "output_format": "pcm_24000",
        "cache_enabled": True,
    },
    "workspace": {
        "song_uri": "https://open.spotify.com/track/39shmbIHICJ2Wxnk1fPSdz?si=2900c75c2e2d4b82",
        "claude_url": "https://claude.ai/new",
        "monitor_claude": 1,
        "monitor_secondary": 2,
        "secondary_url": "https://tasaradar.com",
        "welcome_phrase": "Bienvenido de vuelta, Óscar. Todos los sistemas de Darius AI han sido inicializados.",
        "cursor_fullscreen": True,
    },
    "acoustic_trigger": {
        "enabled": False,
        "spike_ratio": 7.0,
        "cooldown_s": 0.45,
        "action": "protocolo_darius",
        "device": "",
    },
    "microphone": {
        "energy_threshold": 3000,
        "pause_threshold": 0.8,
        "listen_timeout": 5,
        "phrase_limit": 10,
    },
    "obsidian": {
        "vault_path": "",
        "daily_notes_folder": "Diario",
        "memories_folder": "Darius/Memorias",
        "auto_inject_context": True,
    },
    "app_cache_hours": 6,
    "speaking_tail_secs": 0.4,
    "listen_mode": "NOMBRE",
    "listen_key": "right ctrl",
    "name_similarity_cutoff": 0.60,
    "min_words_without_name": 99,
    "project_roots": [],
    "exa_api_key": "",
}


# ==============================================================================
#  Clase de configuración
# ==============================================================================


class _Config:
    """
    Acceso tipado a la configuración con fallback automático a defaults.
    Todos los valores son propiedades de solo lectura; para cambiarlos
    en runtime usa cfg.set(valor, *claves).
    """

    def __init__(self, data: dict):
        self._data = data
        self._lock = threading.RLock()

    # ── Acceso genérico ───────────────────────────────────────────────────────

    def get(self, *keys, default=None):
        """Accede a un valor anidado por claves. Retorna default si no existe."""
        with self._lock:
            node = self._data
            for k in keys:
                if not isinstance(node, dict) or k not in node:
                    return default
                node = node[k]
            return node

    def set(self, value, *keys):
        """
        Actualiza un valor en la config en runtime y lo persiste en config.json de forma atómica.
        Ejemplo: cfg.set("Miguel", "assistant", "user_name")
        """
        if not keys:
            return
        with self._lock:
            node = self._data
            for k in keys[:-1]:
                node = node.setdefault(k, {})
            node[keys[-1]] = value
            self._save()

    def _save(self):
        """Persiste el estado actual en config.json de forma atómica y segura."""
        with self._lock:
            tmp_file = _CONFIG_FILE.with_suffix(f".{os.getpid()}.tmp")
            try:
                data_to_write = {k: v for k, v in self._data.items() if not k.startswith("_comment")}
                tmp_file.write_text(
                    json.dumps(data_to_write, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                tmp_file.replace(_CONFIG_FILE)
                log.info("config.json actualizado.")
            except Exception as e:
                log.warning(f"No se pudo guardar config.json: {e}")
                if tmp_file.exists():
                    tmp_file.unlink(missing_ok=True)

    # ── Propiedades con tipo estático ─────────────────────────────────────────

    @property
    def assistant_name(self) -> str:
        return str(self.get("assistant", "name", default="darius"))

    @property
    def user_name(self) -> str:
        return str(self.get("assistant", "user_name", default="Oscar"))

    @property
    def language(self) -> str:
        """Active assistant language ('en' for English, 'es' for Spanish)."""
        val = str(self.get("assistant", "language", default="en")).strip().lower()
        return "es" if val.startswith("es") else "en"

    def set_language(self, lang: str) -> None:
        """Sets and persists the active language in config.json and updates the i18n engine."""
        clean = "es" if lang.strip().lower().startswith("es") else "en"
        self.set(clean, "assistant", "language")
        try:
            from src.darius_ai.core.i18n import get_i18n

            get_i18n().set_language(clean)
        except Exception as exc:
            log.debug(f"[Config] No se pudo sincronizar idioma en i18n: {exc}")

    @property
    def gemini_model(self) -> str:
        return str(self.get("gemini", "model", default="gemini-3.5-flash-lite"))

    @property
    def gemini_max_tokens(self) -> int:
        return int(self.get("gemini", "max_tokens", default=800))

    @property
    def gemini_temperature(self) -> float:
        return float(self.get("gemini", "temperature", default=0.7))

    @property
    def gemini_history_turns(self) -> int:
        return int(self.get("gemini", "history_turns", default=10))

    @property
    def tts_engine(self) -> str:
        return str(self.get("tts", "engine", default="sapi")).lower().strip()

    @property
    def tts_rate(self) -> int:
        return int(self.get("tts", "rate", default=1))

    @property
    def tts_volume(self) -> int:
        return int(self.get("tts", "volume", default=100))

    @property
    def mic_energy_threshold(self) -> int:
        return int(self.get("microphone", "energy_threshold", default=3000))

    @property
    def mic_pause_threshold(self) -> float:
        return float(self.get("microphone", "pause_threshold", default=0.8))

    @property
    def mic_listen_timeout(self) -> int:
        return int(self.get("microphone", "listen_timeout", default=5))

    @property
    def mic_phrase_limit(self) -> int:
        return int(self.get("microphone", "phrase_limit", default=10))

    @property
    def obsidian_vault_path(self) -> str:
        return str(self.get("obsidian", "vault_path", default=""))

    @property
    def obsidian_daily_notes_folder(self) -> str:
        return str(self.get("obsidian", "daily_notes_folder", default="Diario"))

    @property
    def obsidian_memories_folder(self) -> str:
        return str(self.get("obsidian", "memories_folder", default="Darius/Memorias"))

    @property
    def obsidian_auto_inject_context(self) -> bool:
        return bool(self.get("obsidian", "auto_inject_context", default=True))

    @property
    def app_cache_hours(self) -> int:
        return int(self.get("app_cache_hours", default=6))

    @property
    def speaking_tail_secs(self) -> float:
        return float(self.get("speaking_tail_secs", default=0.4))

    @property
    def default_listen_mode(self) -> str:
        return str(self.get("listen_mode", default="NOMBRE"))

    @property
    def listen_key(self) -> str:
        return str(self.get("listen_key", default="right ctrl"))

    @property
    def name_similarity_cutoff(self) -> float:
        return float(self.get("name_similarity_cutoff", default=0.60))

    @property
    def min_words_without_name(self) -> int:
        return int(self.get("min_words_without_name", default=99))

    @property
    def project_roots(self) -> list[str]:
        raw = self.get("project_roots", default=[])
        if isinstance(raw, list):
            return [str(p).strip() for p in raw if str(p).strip()]
        return []

    # ── Propiedades BYOK Multi-Proveedor ──────────────────────────────────────

    @property
    def active_provider(self) -> str:
        return str(self.get("llm", "active_provider", default="gemini")).lower().strip()

    @property
    def llm_gemini_api_key(self) -> str:
        return str(self.get("llm", "gemini_api_key", default=""))

    @property
    def llm_gemini_model(self) -> str:
        return str(self.get("llm", "gemini_model", default="gemini-3.5-flash-lite"))

    @property
    def llm_antigravity_api_key(self) -> str:
        return str(self.get("llm", "antigravity_api_key", default=""))

    @property
    def llm_antigravity_model(self) -> str:
        return str(self.get("llm", "antigravity_model", default="antigravity-core"))

    @property
    def llm_openai_api_key(self) -> str:
        return str(self.get("llm", "openai_api_key", default=""))

    @property
    def llm_openai_model(self) -> str:
        return str(self.get("llm", "openai_model", default="gpt-4o-mini"))

    @property
    def llm_openrouter_api_key(self) -> str:
        return str(self.get("llm", "openrouter_api_key", default=""))

    @property
    def llm_openrouter_model(self) -> str:
        return str(self.get("llm", "openrouter_model", default="openrouter/free"))

    @property
    def llm_nvidia_api_key(self) -> str:
        return str(self.get("llm", "nvidia_api_key", default=""))

    @property
    def llm_nvidia_model(self) -> str:
        return str(self.get("llm", "nvidia_model", default="nvidia/llama-3.1-nemotron-70b-instruct"))

    @property
    def llm_groq_api_key(self) -> str:
        return str(self.get("llm", "groq_api_key", default=""))

    @property
    def llm_groq_model(self) -> str:
        return str(self.get("llm", "groq_model", default="llama-3.3-70b-versatile"))

    @property
    def llm_ollama_base_url(self) -> str:
        return str(self.get("llm", "ollama_base_url", default="http://localhost:11434/v1"))

    @property
    def llm_ollama_model(self) -> str:
        return str(self.get("llm", "ollama_model", default="llama3.2:3b"))

    @property
    def llm_custom_base_url(self) -> str:
        return str(self.get("llm", "custom_base_url", default="http://localhost:1234/v1"))

    @property
    def llm_custom_api_key(self) -> str:
        return str(self.get("llm", "custom_api_key", default=""))

    @property
    def llm_custom_model(self) -> str:
        return str(self.get("llm", "custom_model", default="local-model"))

    @property
    def llm_fallback_enabled(self) -> bool:
        return bool(self.get("llm", "fallback_enabled", default=True))

    # ── Propiedades ElevenLabs ────────────────────────────────────────────────

    @property
    def elevenlabs_api_key(self) -> str:
        return str(self.get("elevenlabs", "api_key", default=""))

    @property
    def elevenlabs_voice_id(self) -> str:
        return str(self.get("elevenlabs", "voice_id", default=""))

    @property
    def elevenlabs_model_id(self) -> str:
        return str(self.get("elevenlabs", "model_id", default="eleven_multilingual_v2"))

    @property
    def elevenlabs_output_format(self) -> str:
        return str(self.get("elevenlabs", "output_format", default="pcm_24000"))

    @property
    def elevenlabs_cache_enabled(self) -> bool:
        return bool(self.get("elevenlabs", "cache_enabled", default=True))

    # ── Propiedades Workspace & Multimonitor ──────────────────────────────────

    @property
    def workspace_song_uri(self) -> str:
        return str(
            self.get(
                "workspace",
                "song_uri",
                default="https://open.spotify.com/track/39shmbIHICJ2Wxnk1fPSdz?si=2900c75c2e2d4b82",
            )
        )

    @property
    def workspace_claude_url(self) -> str:
        return str(self.get("workspace", "claude_url", default="https://claude.ai/new"))

    @property
    def workspace_monitor_claude(self) -> int:
        return int(self.get("workspace", "monitor_claude", default=1))

    @property
    def workspace_monitor_secondary(self) -> int:
        return int(self.get("workspace", "monitor_secondary", default=2))

    @property
    def workspace_secondary_url(self) -> str:
        return str(self.get("workspace", "secondary_url", default="https://tasaradar.com"))

    @property
    def workspace_welcome_phrase(self) -> str:
        default_phrase = "Bienvenido a casa, señor. Todos los sistemas del entorno de trabajo han sido inicializados."
        return str(self.get("workspace", "welcome_phrase", default=default_phrase))

    @property
    def workspace_cursor_fullscreen(self) -> bool:
        return bool(self.get("workspace", "cursor_fullscreen", default=True))

    # ── Propiedades Acoustic Trigger (Double-Clap) ───────────────────────────

    @property
    def acoustic_trigger_enabled(self) -> bool:
        return bool(self.get("acoustic_trigger", "enabled", default=False))

    @property
    def acoustic_trigger_spike_ratio(self) -> float:
        return float(self.get("acoustic_trigger", "spike_ratio", default=7.0))

    @property
    def acoustic_trigger_cooldown_s(self) -> float:
        return float(self.get("acoustic_trigger", "cooldown_s", default=0.45))

    @property
    def acoustic_trigger_action(self) -> str:
        return str(self.get("acoustic_trigger", "action", default="protocolo_darius"))

    @property
    def acoustic_trigger_device(self) -> str:
        return str(self.get("acoustic_trigger", "device", default=""))


# ==============================================================================
#  Esquema de validación de tipos
# ==============================================================================

_SCHEMA: dict = {
    "assistant": {
        "name": str,
        "user_name": str,
        "language": str,
    },
    "gemini": {
        "model": str,
        "max_tokens": int,
        "temperature": (int, float),
        "history_turns": int,
    },
    "llm": {
        "active_provider": str,
        "gemini_api_key": str,
        "gemini_model": str,
        "antigravity_api_key": str,
        "antigravity_model": str,
        "openai_api_key": str,
        "openai_model": str,
        "openrouter_api_key": str,
        "openrouter_model": str,
        "nvidia_api_key": str,
        "nvidia_model": str,
        "groq_api_key": str,
        "groq_model": str,
        "ollama_base_url": str,
        "ollama_model": str,
        "custom_base_url": str,
        "custom_api_key": str,
        "custom_model": str,
        "fallback_enabled": bool,
    },
    "antigravity": {
        "api_key": str,
        "model": str,
    },
    "tts": {
        "engine": str,
        "rate": (int, float),
        "volume": int,
    },
    "elevenlabs": {
        "api_key": str,
        "voice_id": str,
        "model_id": str,
        "output_format": str,
        "cache_enabled": bool,
    },
    "workspace": {
        "song_uri": str,
        "claude_url": str,
        "monitor_claude": int,
        "monitor_secondary": int,
        "secondary_url": str,
        "welcome_phrase": str,
        "cursor_fullscreen": bool,
    },
    "acoustic_trigger": {
        "enabled": bool,
        "spike_ratio": (int, float),
        "cooldown_s": (int, float),
        "action": str,
        "device": str,
    },
    "microphone": {
        "energy_threshold": int,
        "pause_threshold": (int, float),
        "listen_timeout": int,
        "phrase_limit": int,
    },
    "obsidian": {
        "vault_path": str,
        "daily_notes_folder": str,
        "memories_folder": str,
        "auto_inject_context": bool,
    },
    "app_cache_hours": int,
    "speaking_tail_secs": (int, float),
    "listen_mode": str,
    "listen_key": str,
    "name_similarity_cutoff": (int, float),
    "min_words_without_name": int,
    "project_roots": list,
    "exa_api_key": str,
}


def _get_default(path_parts: list[str]) -> object:
    """Navega _DEFAULTS siguiendo path_parts."""
    node: Any = _DEFAULTS
    for p in path_parts:
        if isinstance(node, dict):
            node = node.get(p)
        else:
            return None
    return node


def _validate_types(data: dict, schema: dict, path: str = "") -> dict:
    """Valida tipos del merge contra el schema. Corrige a default si el tipo no coincide."""
    result = {}
    path_parts = path.split(".") if path else []
    for key, expected in schema.items():
        full_key = f"{path}.{key}" if path else key
        default = _get_default(path_parts + [key])
        if key not in data:
            if default is not None:
                result[key] = default
                log.warning(f"[Config] Falta '{full_key}', usando default: {default}")
            continue
        value = data[key]
        if isinstance(expected, dict):
            if isinstance(value, dict):
                result[key] = _validate_types(value, expected, full_key)
            else:
                if default is not None:
                    result[key] = default
                log.warning(f"[Config] '{full_key}' debería ser dict, usando default")
        else:
            expected_types = expected if isinstance(expected, tuple) else (expected,)
            if not isinstance(value, expected_types):
                fallback = default if default is not None else value
                result[key] = fallback
                log.warning(
                    f"[Config] '{full_key}' type={type(value).__name__} inválido "
                    f"(esperado {'|'.join(t.__name__ for t in expected_types)}), "
                    f"usando default: {fallback}"
                )
            else:
                result[key] = value
    return result


# ==============================================================================
#  Merge y carga
# ==============================================================================


def _deep_merge(base: dict, override: dict) -> dict:
    """
    Merge profundo: claves de `base` no presentes en `override` se conservan.
    Garantiza que nuevas claves añadidas en _DEFAULTS no se pierdan si
    el usuario tiene un config.json más antiguo.
    """
    result = base.copy()
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


DEPRECATED_MODELS_MIGRATION: dict[str, str] = {
    # Gemini: modelos 1.x, 2.5 obsoletos o 3.6 saturado
    "gemini-3.6-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.1-pro-preview",
    "gemini-1.0-pro": "gemini-3.5-flash-lite",
    "gemini-pro": "gemini-3.5-flash-lite",
    # OpenRouter: endpoints :free removidos
    "google/gemma-3-27b-it:free": "openrouter/free",
    "meta-llama/llama-3.3-70b-instruct:free": "openrouter/free",
    "meta-llama/llama-3-8b-instruct:free": "openrouter/free",
    "nvidia/nemotron-3-super:free": "nvidia/nemotron-3-super-120b-a12b:free",
    # NVIDIA NIM: modelos retirados
    "meta/llama-3.1-70b-instruct": "nvidia/llama-3.1-nemotron-70b-instruct",
    "meta/llama-3.1-8b-instruct": "nvidia/llama-3.1-nemotron-70b-instruct",
    "mistralai/mixtral-8x22b-instruct-v0.1": "mistralai/mixtral-8x22b-v0.1",
    # Groq: modelos descomisionados
    "mixtral-8x7b-32768": "llama-3.3-70b-versatile",
    "llama3-70b-8192": "llama-3.3-70b-versatile",
    "llama3-8b-8192": "llama-3.1-8b-instant",
}


def _load() -> _Config:
    data = _DEFAULTS.copy()

    if _CONFIG_FILE.exists():
        try:
            user_data = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
            # Quitar clave de comentario antes del merge
            user_data.pop("_comment", None)
            data = _deep_merge(_DEFAULTS, user_data)
            log.info(f"[Config] Cargado desde {_CONFIG_FILE}")
        except Exception as e:
            log.warning(f"[Config] Error leyendo config.json, usando defaults: {e}")
    else:
        # Primera ejecución: si existe plantilla en los recursos empaquetados o raíz, úsala
        template_file = get_app_resource_dir() / "config.json"
        if not template_file.exists():
            template_file = get_app_resource_dir() / "config.template.json"
        if template_file.exists() and template_file.resolve() != _CONFIG_FILE.resolve():
            try:
                template_data = json.loads(template_file.read_text(encoding="utf-8"))
                template_data.pop("_comment", None)
                data = _deep_merge(_DEFAULTS, template_data)
            except Exception as e:
                log.warning(f"[Config] Error leyendo plantilla bundled config.json: {e}")
        try:
            _CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            _CONFIG_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            log.info(f"[Config] config.json inicializado en {_CONFIG_FILE}")
        except Exception as e:
            log.warning(f"[Config] No se pudo crear config.json: {e}")

    # Validación de tipos contra el schema; datos inválidos se reemplazan con defaults
    data = _validate_types(data, _SCHEMA)

    # Migración de modelos deprecados para evitar errores 404 / 503
    migrated = False
    if "gemini" in data and isinstance(data["gemini"], dict):
        g_model = data["gemini"].get("model")
        if g_model in DEPRECATED_MODELS_MIGRATION:
            data["gemini"]["model"] = DEPRECATED_MODELS_MIGRATION[g_model]
            migrated = True
    if "llm" in data and isinstance(data["llm"], dict):
        for k in ("gemini_model", "openrouter_model", "nvidia_model", "groq_model"):
            curr_m = data["llm"].get(k)
            if curr_m in DEPRECATED_MODELS_MIGRATION:
                data["llm"][k] = DEPRECATED_MODELS_MIGRATION[curr_m]
                migrated = True

    if migrated and _CONFIG_FILE.exists():
        try:
            _CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            log.info("[Config] Modelos deprecados migrados automáticamente en config.json.")
        except Exception as exc:
            log.warning(f"[Config] No se pudo guardar migración de modelos: {exc}")

    return _Config(data)


# Instancia global — importar con: from config_loader import cfg
cfg = _load()
