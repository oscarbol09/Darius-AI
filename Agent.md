# Agent.md — Contexto Maestro para IA sobre Darius AI

> **Para cualquier IA o asistente de código que trabaje en este proyecto:**
> Lee este documento completo antes de proponer cualquier cambio. Contiene la
> arquitectura real del sistema, las decisiones de diseño ya tomadas y las
> reglas que debes respetar para no romper el comportamiento existente.
>
> Última actualización: Versión 8.5.0 — Arquitectura Proactiva, Seguridad Avanzada y Telemetría Situacional: LoopGuard anti-bucles, ApprovalStore Human-in-the-Loop, Enrutador de Complejidad, Programador de Tareas, Briefing Ejecutivo Matutino, Registro de Habilidades Markdown y Suite Situacional Ojo de Dios — Octubre 2026.


---

## 1. ¿Qué es Darius AI?

Darius AI es un **asistente de escritorio con voz para Windows**, construido
íntegramente en Python. Su propósito es ser el copiloto de Óscar en su PC:
ejecutar comandos del sistema operativo por voz, gestionar notas y diarios en
Obsidian, responder preguntas en lenguaje natural utilizando el proveedor de IA
configurado por el usuario (BYOK), y mantener un consumo mínimo de recursos (<90 MB RAM).

**Principios fundacionales (NO cambiarlos sin discusión):**

1. **Local-first:** La mayoría de comandos se resuelven sin internet y sin
   consumir cuota de API (abrir programas, paneles de control, volumen, diario local).
   La IA en la nube o local es complementaria, no el primer paso.
2. **BYOK (Bring Your Own Key) & Flexibilidad de Modelos:** El usuario puede
   escoger su motor preferido (Google Gemini, OpenAI / ChatGPT, Groq, NVIDIA NIM,
   OpenRouter, Ollama local o endpoints personalizados) y configurar sus claves
   desde la interfaz gráfica o archivos de entorno.
3. **Degradación elegante:** Si el proveedor principal falla por cuota (HTTP 429)
   o error de API, el sistema ejecuta un fallback defensivo hacia modelos de respaldo
   en OpenRouter o proporciona una respuesta verbal clara sin colapsar.
4. **Una sola instancia:** Mutex Win32 nativo garantiza que solo corra una copia en memoria.
5. **Sin dependencias ocultas:** Toda la configuración vive en `config.json`
   (parámetros y credenciales BYOK) y `.env` (variables de entorno). Nada hardcodeado.

---

## 2. Stack Tecnológico

| Capa | Tecnología | Motivo |
| :--- | :--- | :--- |
| **UI** | CustomTkinter + tkinter Canvas + NumPy | Tema oscuro Slate/Zinc nativo, soporte High-DPI, sin Electron |
| **Animación** | `HighPerfWaveVisualizer` (NumPy + Canvas) | 60 FPS, actualización atómica `coords()`, 0 flicker, 0 fugas de memoria |
| **Configuración GUI** | `BYOKSettingsModal` (`ctk.CTkToplevel`) | Gestión visual de proveedores, claves enmascaradas y ping en vivo |
| **Disparador Acústico** | `src/darius_ai/audio/acoustic_trigger.py` (sounddevice + NumPy) | Detección de doble aplauso en tiempo real, filtro adaptativo de ruido y auto-sondeo de micrófono |
| **Audio FX Procedural** | `src/darius_ai/audio/sound_effects.py` (NumPy + sounddevice / winsound) | Síntesis en memoria de tonos e interfaz táctica sin archivos WAV/MP3 en disco (0 KB) |
| **Voz entrada** | SpeechRecognition + `sounddevice` (`audio/portaudio_io.py`) | Google STT (es-ES) con calibración de ruido ambiental; PortAudio viaja en las ruedas de Windows y macOS y en `libportaudio2` en Linux |
| **Voz salida** | Voz local (SAPI en Windows; `say`, `spd-say` o `espeak-ng` vía anfitrión) + Edge-TTS + ElevenLabs | Síntesis nativa o neural en hilo desacoplado con caché SHA-256 en disco (`src/darius_ai/audio/tts_cache.py`) |
| **Espacio de Trabajo** | `src/darius_ai/system/workspace_manager.py` (Win32 User32) | Multi-monitor geometry, window snapping, IDE focus nativo (`AttachThreadInput`), rutinas Darius/Dev/Trading |
| **Motor BYOK** | `src/darius_ai/core/ai_client.py` (Gemini SDK + OpenAI REST via `urllib`) | 7 proveedores soportados (Gemini, OpenAI, Groq, NIM, OpenRouter, Ollama, Custom) |
| **Dossiers & OSINT** | `src/darius_ai/core/target_dossier.py` (LLM + Exa API + Obsidian) | Fichas estructuradas de inteligencia sobre personas/empresas con ganchos de conversación y alertas |
| **Visión Centinela** | `src/darius_ai/core/webcam_sentinel.py` (Webcam + OpenCV / Haar) | Monitoreo pasivo de presencia humana (<1% CPU), auto-wake, auto-sleep y alerta de hombro |
| **Telemetría & HUD** | `src/darius_ai/core/telemetry_tracker.py` + `telemetry_bar.py` | Trazabilidad en tiempo real con latencias en ms y ticker rotativo en Command Dock |
| **Memoria** | `src/darius_ai/core/obsidian_brain.py` (Markdown + YAML) | Persistencia privada y portable en la bóveda local de Obsidian |
| **SO Windows** | pywin32, subprocess, PowerShell, PyCAW, winreg | Control del sistema operativo con listas de argumentos (`shell=False`) |
| **SO macOS / Linux** | `osascript`, `open`, `say`; `wpctl`/`pactl`/`amixer`, `playerctl`, `loginctl`, `xdg-open`, `spd-say` | Mismo contrato que Windows a través de `src/darius_ai/host/` (ver D28) |
| **Configuración** | `src/darius_ai/core/config_loader.py` (`config.json` + `.env`) | Merge jerárquico y validación de esquema con tipado fuerte |
| **Threading** | `threading` + `queue.Queue` | Manejo de colas COM para TTS y llamadas asíncronas de red |

---

## 3. Estructura de Archivos

```
Darius-AI/
├── .env                     <- Variables de entorno locales
├── .github/                 <- Workflows CI/CD industriales
├── build_nuitka.py          <- Script de compilacion AOT
├── installer.iss            <- Empaquetador Inno Setup
├── main.py                  <- Entrypoint ligero
├── pyproject.toml           <- Metadatos y configuracion
├── src/darius_ai/
│   ├── audio/               <- TTS, STT, Mic, Wake words, Sound Effects (sound_effects.py)
│   ├── core/                <- LLMs, Memoria Obsidian, Vision, Dossiers (target_dossier.py), Sentinel, Telemetría
│   ├── gui/                 <- CustomTkinter, visualizadores, TelemetryBar, Ajustes
│   ├── host/                <- Backends por sistema operativo (Windows, macOS, Linux)
│   └── system/              <- Comandos nativos (Windows y portables), Workspace
└── tests/                   <- Suite de 272 pruebas unitarias
```

## 4. Flujo de Datos Principal

```
USUARIO HABLA / ESCRIBE
        |
        v
[Modo PTT]   ─────────────────┐
[Modo NOMBRE] ────────────────┤  -> Google STT (es-ES)  ->  texto transcrito
[Modo AUTO]  ─────────────────┘
                                       |
                          process_recognized_text()
                            (filtro fonético por nombre)
                                       |
                               execute_command(cmd)
                                [limpia nombre del comando]
                                       |
                ┌──────────────────────┴────────────────────────┐
                │ ¿Coincide patrón local en _CMD_PATTERNS?       │ No
                v                                                v
         Handler local                                    ask_ai(cmd) (ai_client.py)
         (_cmd_hora, _cmd_abrir,                                 |
          _cmd_accion -> windows_commands.py,                    |-> Inyección de contexto
          _cmd_diario, _cmd_recordar -> obsidian_brain.py)       |   desde Obsidian Vault
                |                                                |
                v                                      ┌─────────┴──────────┐
            talk(respuesta)                            │ Proveedor Activo   │ Fallo de cuota / red
                |                                      │ (Gemini, OpenAI,   │
                v                                      │  Groq, NIM, Ollama)│
         tts_queue.put()                               v                    v
                |                                  respuesta            Fallback defensivo
         [tts-worker]                                  |              (OpenRouter rotativo)
       SAPI.SpVoice.Speak()                            └────────────────────┬───────────────┘
                                                                            |
                                                                     talk(respuesta)
```

---

## 5. Arquitectura del Motor BYOK (`src/darius_ai/core/ai_client.py`)

### 5.1 Proveedores Soportados y Configuración

El motor de IA implementa un despachador unificado que resuelve credenciales de forma jerárquica:
1. `config.json` (`llm.providers.<provider>.api_key`) — Modificado desde el modal de ajustes.
2. Variables de entorno (`.env` o variables del sistema).
3. Valores por defecto (URLs base oficiales y modelos estándar).

| Proveedor | Identificador | Base URL | Modelo Default | Mecanismo |
| :--- | :--- | :--- | :--- | :--- |
| **Google Gemini** | `gemini` | N/A (Google GenAI SDK) | `gemini-3.5-flash-lite` | `genai.Client(api_key=...)` |
| **Antigravity Agent** | `antigravity` | Local Agent Runtime | `antigravity-core` | `google.antigravity.Agent(config)` |
| **OpenAI** | `openai` | `https://api.openai.com/v1` | `gpt-4o-mini` | `_call_openai_compatible()` |
| **Groq** | `groq` | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | `_call_openai_compatible()` |
| **NVIDIA NIM** | `nvidia_nim` | `https://integrate.api.nvidia.com/v1` | `nvidia/llama-3.1-nemotron-70b-instruct` | `_call_openai_compatible()` |
| **OpenRouter** | `openrouter` | `https://openrouter.ai/api/v1` | `openrouter/free` | `_call_openai_compatible()` |
| **Ollama** | `ollama` | `http://localhost:11434/v1` | `llama3.2:3b` | `_call_openai_compatible()` |
| **Personalizado** | `custom` | *Configurable por usuario* | *Configurable por usuario* | `_call_openai_compatible()` |

### 5.2 Llamador Universal OpenAI-Compatible (`_call_openai_compatible`)

- Implementado mediante la biblioteca estándar de Python (`urllib.request`), sin dependencias pesadas.
- Configuración de headers estándar (`Authorization: Bearer <KEY>`, `Content-Type: application/json`).
- Para **Ollama**, envía una clave ficticia `ollama` para satisfacer el protocolo sin requerir autenticación real.
- Parámetros: `temperature: 0.7`, `max_tokens: 800`.
- Timeout estricto de 30 segundos por llamada para evitar bloqueos del hilo de ejecución.

### 5.3 Diagnóstico y Prueba de Conexión (`test_provider_connection`)

Función asíncrona/diagnóstica que ejecuta una consulta mínima de 1 token (*"ping"*) hacia el endpoint configurado, midiendo la latencia de ida y vuelta:

```python
success, latency_ms, message = test_provider_connection(
    provider="groq",
    api_key="...",
    base_url="https://api.groq.com/openai/v1",
    model="llama-3.3-70b-versatile",
)
```

### 5.4 Inyección Contextual de Obsidian

Tanto en llamadas a Gemini como a los proveedores compatibles con OpenAI, `_build_system_instruction(prompt)` consulta la bóveda local (`obsidian_brain.get_memory_context(prompt)`) e inyecta notas relevantes en el bloque de instrucciones del sistema, garantizando continuidad cognitiva entre todos los modelos.

---

## 6. Decisiones Arquitectónicas Clave

### D1 — Motor BYOK Multi-Proveedor con compatibilidad OpenAI
**Decisión:** Centralizar todas las conexiones LLM en `src/darius_ai/core/ai_client.py` con una interfaz común y resolver credenciales desde `config.json` o `.env`. Esto permite al usuario cambiar de proveedor en un clic o usar modelos locales con Ollama sin recompilar ni alterar código.

### D2 — Visualizador Vectorial de 60 FPS con NumPy sobre Canvas
**Decisión:** Utilizar `numpy.sin()` para generar 3 capas de ondas sinusoidales armónicas con desfase continuo, pre-instanciar los objetos de línea en `tkinter.Canvas` y actualizar sus posiciones exclusivamente mediante `canvas.coords(line_id, *points)`. Se prohíbe el uso de `canvas.delete("all")` para evitar la recolección de basura continua y el parpadeo de pantalla.

### D3 — Modal de Ajustes GUI (`BYOKSettingsModal`)
**Decisión:** Un `ctk.CTkToplevel` modal con selector de proveedor, campos para modelo, URL base, clave de API oculta con botón de visibilidad (`👁`) y botón de prueba de conexión en tiempo real. Los cambios se persisten inmediatamente en `config.json` y se aplican en caliente.

### D4 — TTS en Hilo Separado con Cola de Mensajes
**Decisión:** `TTSWorker` corre en su propio hilo y consume una `queue.Queue`. En Windows ese hilo inicializa COM (`pythoncom.CoInitialize()`) para SAPI; en macOS y Linux la voz local se delega en el anfitrión (D28). Esto evita que la síntesis de voz congele la interfaz gráfica o bloquee la captura de audio.

### D5 — Instancia Única
**Decisión:** En Windows, `win32event.CreateMutex` con identificador global; en macOS y Linux, un bloqueo `flock` en el directorio de datos (ambos tras `HostBackend.acquire_single_instance`). Si la aplicación ya está abierta, muestra un diálogo informativo y finaliza con `sys.exit(0)`, evitando colisiones de micrófono y archivos.

### D6 — Subprocesos con Rutas Completas y `shell=False`
**Decisión:** Todos los subprocesos de `src/darius_ai/system/windows_commands.py` utilizan `creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` y listas de argumentos validadas. Se prohíbe `shell=True` para eliminar riesgos de inyección de comandos.

### D7 — Memoria y Persistencia Local en Bóveda de Obsidian
**Decisión:** Las memorias, diarios y preferencias se guardan en la bóveda local de Obsidian en formato Markdown plano con frontmatter YAML (`src/darius_ai/core/obsidian_brain.py`), garantizando privacidad, portabilidad y propiedad total de los datos por parte del usuario.

### D8 — Calidad de Código Estricta con Ruff
**Decisión:** El pipeline de integración continua valida el 100% del código con `ruff check .` bajo límite de línea de 120 caracteres. No se permiten errores de linter en el repositorio.

### D9 — Disparador Acústico por Doble Aplauso con Piso de Ruido Adaptativo
**Decisión:** `AcousticDoubleClapDetector` analiza frames PCM de 50ms en streaming con `sounddevice` y `numpy`. Mantiene un piso de ruido adaptativo exponencial (`noise_floor = alpha * noise_floor + (1 - alpha) * rms`) con factor dinámico `multiplier * max(noise_floor, min_rms)`. Detecta 2 picos acústicos consecutivos dentro de una ventana temporal calibrada (120ms a 750ms) y ejecuta auto-sondeo de micrófonos (`probe_best_input_device`) si el dispositivo predeterminado está mudo (RMS < 0.001).

### D10 — Gestión Multi-Monitor Nativa Win32 y Rutinas de Espacio de Trabajo
**Decisión:** `WorkspaceManager` utiliza `EnumDisplayMonitors` y `GetMonitorInfoW` de Win32 para mapear coordenadas reales de múltiples pantallas. Permite colocar ventanas en monitores específicos mediante `SetWindowPos` y enfocar instancias existentes de IDEs (`Cursor.exe`, `Code.exe`) usando `AttachThreadInput` y `SetForegroundWindow` para evitar la creación de procesos duplicados. Automatiza rutinas de bienvenida ("Protocolo Darius"), modo desarrollo y modo trading.

### D11 — Caché de Audio en Disco con Hash SHA-256 (`TTSDiskCache`)
**Decisión:** Almacenar respuestas de voz sintetizadas en `audio_cache/` indexadas por hash SHA-256 truncado a 24 caracteres de la tupla normalizada `(text|voice|model|format)`. Frases recurrentes de estado y saludos ("Buenos días, Óscar", "Protocolo Darius activado", "Monitores listos") se reproducen al instante (0 ms de latencia) y con 0 consumo de cuota de API en ElevenLabs.

### D12 — Compilación Nativa C Standalone con Nuitka e Instalador Inno Setup
**Decisión:** Compilar la aplicación a binario nativo de Windows mediante **Nuitka** (`build_nuitka.py`) con plugins de CustomTkinter y SoundDevice, generando un ejecutable optimizado que elimina falsos positivos en antivirus (Windows Defender) y arranca en milisegundos. Para aislar los datos mutables del usuario, `config_loader.get_user_data_dir()` redirige la persistencia (`config.json`, logs, cachés) a `%APPDATA%\DariusAI` en modo congelado (`sys.frozen`), protegiendo la carpeta de instalación de bloqueos de permisos de UAC. El instalador con **Inno Setup** (`installer.iss`) instala en `{localappdata}\Programs\DariusAI` sin requerir elevación de administrador.

### D13 — Modal Gráfico Dual (LLM + TTS/ElevenLabs) con Prueba en Vivo
**Decisión:** Integrar toda la configuración de motores de síntesis vocal (SAPI5, Edge-TTS, ElevenLabs) directamente en la interfaz gráfica (`src/darius_ai/gui/byok_settings.py`), incluyendo clave de API enmascarada, selector de Voice ID, modelo neural, alternador de caché y botón de prueba auditiva en vivo (`🔊 PROBAR VOZ`). Los usuarios nunca necesitan manipular archivos `.env` ni editar JSON manualmente.

### D14 — Cliente REST Nativo Zero-Overhead para Motores de IA
**Decisión:** Conectar a Google Gemini, OpenAI, Groq, NVIDIA, OpenRouter y Ollama mediante llamadas HTTP/REST puras con `urllib.request` y `requests`, evitando SDKs monolíticos pesados (como `google-genai`) que autogeneran más de 160.000 líneas de modelos Pydantic y saturan el compilador C++ de Nuitka. Esto reduce el tiempo de compilación nativa a menos de 3 minutos y optimiza el consumo de RAM a <90 MB.

### D15 — Motor Autónomo Agentic Bridge y Fast-Path Router para Herramientas Locales
**Decisión:** Dotar a Darius AI de capacidad de acción autónoma mediante `src/darius_ai/core/agentic_bridge.py` y un protocolo de Tool Calling agnóstico del proveedor (`[ACTION: tool_name(args)]`).
1. **Fast-Path Router Local (0 ms):** Enrutamiento por expresiones regulares en `main.py` y `src/darius_ai/system/windows_commands.py` para comandos frecuentes de red (`ipconfig /flushdns`, renovación de IP), utilidades de desarrollador (`gh pr list`, `git status`) y diagnósticos de RAM (`Get-Process`).
2. **Autonomous Tool Loop Multi-Proveedor:** Los modelos LLM (Gemini, OpenAI, Groq, OpenRouter, Ollama) pueden invocar herramientas del sistema operativo o CLIs activos emitiendo la etiqueta estructurada de acción. Darius intercepta la llamada, ejecuta el binario local herméticamente con timeout de 8-10s y reinyecta la salida de consola al modelo para que sintetice una respuesta verbal ejecutiva.
3. **Protocolo de Confirmación para Acciones Destructivas:** Las operaciones de solo lectura y diagnóstico se ejecutan de inmediato sin fricción; las operaciones modificadoras o destructivas (merges de PRs, borrado de archivos, reseteos forzados) activan un diálogo de confirmación por voz antes de proceder.

### D16 — Automatización de GUI Antropomórfica ("Computer Use") y Web Scraper Zero-Dependency
**Decisión:** Implementar automatización del cursor del mouse, clics, hotkeys, digitación de teclado y extracción de páginas web mediante `src/darius_ai/gui/human_gui.py` usando exclusivamente la Win32 API (`ctypes.windll.user32`) y la librería estándar (`urllib.request`, `html.parser`), sin dependencias pesadas ni binarios de terceros (evitando `pyautogui`, `selenium`, `playwright`).

> **Nota multiplataforma:** esta decisión es de Windows. La prohibición de dependencias de terceros no se extiende a macOS y Linux: portar este módulo exigirá librerías de entrada sintética (p. ej. `pynput`) y tendrá límites propios (Wayland, permisos de Accesibilidad). Hasta entonces la automatización de GUI y el Failsafe de esquina solo existen en Windows.
1. **Trayectorias de Bézier Cúbicas y Física Fitts:** Los desplazamientos del cursor calculan puntos de control estocásticos ortogonales y aplican perfiles de aceleración/desaceleración senoidales (*Ease-in / Ease-out*), añadiendo micro-jitter de 1-2px para emular fielmente el movimiento neuromuscular humano.
2. **Digitación con Distribución Gaussiana y Soporte Unicode:** El tipeo utiliza pausas de variabilidad natural estocástica (WPM dinámico) e inyecta eventos `KEYEVENTF_UNICODE` (`0x0004`), garantizando la escritura universal de caracteres acentuados, eñes y caracteres especiales con total independencia del layout del teclado físico.
3. **Mecanismo de Failsafe de Emergencia:** Se evalúa de manera atómica antes de cada sub-paso de movimiento o pulsación de tecla el cursor en la esquina superior izquierda `(0, 0)` o la bandera de interrupción activada por comando de voz (*"Darius, detente"*), abortando inmediatamente cualquier automatización activa y previniendo bucles incontrolados.
4. **Scraper Web Resiliente Zero-Dependency:** Extracción de DOM y texto legible con sanitización de scripts, estilos, comentarios y entidades HTML mediante un parser SAX (`HTMLTextExtractor`) y fallback de expresiones regulares, operando de forma hermética con timeout de 10 segundos y User-Agent de navegador moderno.

### D17 — Rediseño Orgánico de GUI Split-Pane, Licencia GNU GPL-3.0 y Atribución
**Decisión:** Transformar la interfaz gráfica de Darius AI de una ventana vertical estilo móvil a una estación de trabajo de escritorio profesional Split-Pane (`880x620`), inspirada en estándares de diseño ergonómico y utilitario (Raycast, Linear, Claude Desktop, y principios de `uupm.cc` / UI UX Pro Max):
1. **Paleta Semántica 60-30-10 y Tipografía Jerárquica (`src/darius_ai/gui/gui_theme.py`):** Tokens de diseño Zinc/Slate (`#0B0F19`, `#0F1626`, `#131C2D`), tipografía limpia en Segoe UI y Consolas, y acentos de color intencionales (`#38BDF8`, `#10B981`, `#A855F7`, `#F59E0B`, `#F43F5E`) con contraste validado WCAG 2.2 AA.
2. **Arquitectura Split-Pane con Vistas Modulares:**
   - **Sidebar Izquierda Fija (230px):** Marca oficial, navegación por pestañas (`💬 Conversación`, `⚡ Workspaces`, `🧠 Obsidian Brain`, `🛠 Sistema & Audio`), selector de modos de voz PTT/NOMBRE/AUTO, badges de telemetría de sistemas y acceso directo a ajustes.
   - **Main Studio Derecho Responsivo:** Header superior con visualizador vectorial a 60 FPS integrado (`170x36`), indicador de estado en vivo, botones de control rápido, contenedor dinámico de vistas y dock inferior de comandos.
3. **Licencia Copyleft Fuerte (GNU GPL-3.0):** Implementación del archivo `LICENSE` bajo la GNU General Public License v3.0 con `Copyright (C) 2026 Oscarbol09`, protegiendo el código contra apropiación o comercialización cerrada de terceros sin costo alguno ($0).
4. **Atribución de Autoría Discreta:** Enlace permanente y no intrusivo en el pie de la barra lateral (`🛠 Desarrollado por @Oscarbol09 • GPLv3`) enlazado directamente al perfil de GitHub `https://github.com/oscarbol09/Darius-AI`.

### D18 — Motor de Efectos de Sonido Procedurales en Memoria (NumPy SFX)
**Decisión:** Generar tonos de interfaz y confirmaciones tácticas mediante síntesis de ondas directa (senoidal, cuadrada, triangular) con `numpy` y `sounddevice` (`src/darius_ai/audio/sound_effects.py`), eliminando la necesidad de empaquetar o descargar archivos de audio `.wav` o `.mp3` en disco (0 KB footprint). Provee latencia <5ms y fallback transparente a `winsound.Beep`.

### D19 — Motor de Dossiers e Inteligencia de Objetivos (Target Dossier Engine)
**Decisión:** Desarrollar un sintetizador agéntico de entidades (`src/darius_ai/core/target_dossier.py`) capaz de investigar personas, organizaciones, repositorios y tecnologías, estructurándolos en fichas con Frontmatter YAML en `Darius/Dossiers/` de Obsidian. Extrae roles, historial, enlaces sociales, *conversation hooks* y señales de alerta (*risk flags*), integrando opcionalmente la API de Exa para búsquedas neuronales semánticas rápidas.

### D20 — Centinela Perceptual de Presencia Humana (Webcam Sentinel)
**Decisión:** Implementar un hilo pasivo de visión en segundo plano (`src/darius_ai/core/webcam_sentinel.py`) con bajo muestreo (1-2 FPS, <1% CPU) que monitoriza la webcam para detectar automáticamente la llegada del usuario al escritorio (desencadenando rutinas de bienvenida), su ausencia prolongada o alertas de privacidad si hay más de una persona detrás de la pantalla (*shoulder surfer alert*).

### D21 — Rastreador de Telemetría Agéntica y HUD Ticker en GUI
**Decisión:** Incorporar observabilidad estructurada en tiempo real mediante `src/darius_ai/core/telemetry_tracker.py` y el componente de interfaz `TelemetryBarWidget` (`src/darius_ai/gui/telemetry_bar.py`) en el Command Dock inferior de CustomTkinter. Proporciona visibilidad en tiempo real de qué agente o herramienta está operando y su latencia en milisegundos, reduciendo la incertidumbre del usuario durante tareas asíncronas.

### D22 — Guardián Determinista contra Bucles y Oscilación (`LoopGuard`)
**Decisión:** Implementar `src/darius_ai/core/loop_guard.py` con hashing determinista SHA-256 de llamadas a herramientas (`tool_name` + argumentos canónicos), detección de oscilaciones ping-pong (período 2: $A \to B \to A \to B$ y período 3: $A \to B \to C \to A \to B \to C$), esquema *warn-before-block* y compresión de contexto en 4 fases para eliminar alucinaciones infinitas en planes agénticos.

### D23 — Almacén SQLite Human-in-the-Loop y Control por Tiers (`ApprovalStore`)
**Decisión:** Construir `src/darius_ai/core/approval_store.py` con base SQLite en modo WAL (`approvals.db`), clasificación de riesgo en 4 niveles (`TRIVIAL` auto-aprobado, `LOW` pregunta una vez y recuerda, `MEDIUM` configurable, `HIGH` siempre exige confirmación) y un parser NLP/vocal que reconoce aprobaciones en lenguaje natural (*"sí"*, *"aprobar"*, *"siempre permitir"*, *"rechazar"*) sin requerir llamadas costosas a LLMs.

### D24 — Enrutador Multidimensional de Complejidad y Presupuesto de Tokens (`ComplexityRouter`)
**Decisión:** Dotar a Darius AI de `src/darius_ai/core/complexity_router.py`, evaluando 5 señales ponderadas (longitud, sintaxis/código, indicadores de razonamiento, estructura y tono creativo) para clasificar consultas en 5 niveles de complejidad y asignar presupuestos dinámicos de tokens, duplicando el margen para modelos de razonamiento (DeepSeek-R1, OpenAI o-series) para evitar asfixia del CoT.

### D25 — Programador de Tareas y Automatización en Segundo Plano (`TaskScheduler`)
**Decisión:** Incorporar `src/darius_ai/core/task_scheduler.py` con almacenamiento SQLite persistente de tareas programadas (`ONCE`, `INTERVAL`, `CRON`), ejecutadas herméticamente mediante un hilo daemon ligero que sondea el estado del sistema sin consumo de CPU.

### D26 — Motor de Briefing Ejecutivo Matutino (`DailyDigestEngine`)
**Decisión:** Desarrollar `src/darius_ai/core/daily_digest.py`, que agrega telemetría del sistema operativo (RAM, CPU, disco), tareas pendientes y notas recientes de Obsidian, estado del repositorio Git y clima local, sintetizando una alocución vocal ejecutiva estrictamente menor a 200 palabras, sin marcadores markdown, persistida automáticamente en `Darius/Briefings/`.

### D27 — Registro Dinámico de Habilidades Procedimentales en Markdown (`SkillRegistry`)
**Decisión:** Implementar `src/darius_ai/core/skill_registry.py` para descubrir y cargar habilidades desde archivos Markdown con frontmatter YAML (compatibles con notas de Obsidian), permitiendo inyectar playbooks tácticos procedimentales en el catálogo del planificador agéntico sin alterar el código fuente.

### D28 — Capa de Anfitrión Multiplataforma (`src/darius_ai/host/`)
**Decisión:** Un `HostBackend` por sistema operativo (`windows.py`, `macos.py`, `linux.py`) con un método por acción (`set_volume`, `media_key`, `lock_screen`, `open_target`, `launch_app`, `installed_apps`, `speak`, `acquire_single_instance`…). Cada backend declara en `capabilities` lo que de verdad implementa; una acción no soportada devuelve `ActionResult(False, motivo)` en lugar de simular éxito. `get_host()` crea el backend del sistema una vez; los tests lo reemplazan con `set_host()`.
1. **Por qué una clase por sistema y no muchos `Protocol` pequeños:** se evaluaron ambos diseños. Un `Protocol` por capacidad multiplica los tipos y obliga a los llamadores a componerlos; una clase por SO mantiene juntas las herramientas de cada plataforma y deja el costo de añadir una acción en un solo lugar por sistema.
2. **Construcción de comandos verificable desde cualquier SO:** los backends de macOS y Linux reciben un `CommandRunner` y un `which` inyectables, de modo que la construcción de comandos (`osascript`, `wpctl`, `playerctl`…) se prueba en CI sin ejecutarlos. `run_command` nunca usa shell y devuelve códigos convencionales (127, 124, 126) en lugar de lanzar.
3. **Comandos de voz:** `os_commands` elige entre la tabla de Windows (`windows_commands`) y `portable_commands`, que reutiliza los alias de voz de la primera.
4. **Sin PyAudio:** la captura y reproducción usan `sounddevice` (`audio/portaudio_io.py`); si PortAudio falta se lanza `AudioUnavailableError` con instrucciones.
5. **Pendiente:** gestión de ventanas y monitores, automatización de GUI, atajo global de PTT (`keyboard` → `pynput`), OCR nativo y empaquetado firmado para macOS y Linux.

---


## 7. Modos de Activación de Voz y Eventos

- **Disparador Acústico (Doble Aplauso):**
  - Hilo de escucha en streaming continuo en segundo plano (`sounddevice.InputStream`).
  - Al detectar 2 aplausos sucesivos en la ventana de 120-750 ms, despierta al asistente y activa el modo de escucha STT automáticamente.
- **Modo PTT (Push-to-Talk):**
  - Mantiene presionada la tecla configurada (`LISTEN_KEY`, por defecto `right ctrl`).
  - Graba audio continuamente en memoria y lo envía a STT al soltar la tecla.
  - Cero falsos positivos; recomendado para entornos ruidosos.
- **Modo NOMBRE:**
  - Monitorea el audio en segundo plano y analiza el texto transcrito con `voice_filter.check_name_in_text()`.
  - Utiliza comparación fonética difusa (`SequenceMatcher`) con umbral configurable (`NAME_SIMILARITY_CUTOFF = 0.60`).
  - Al detectar el nombre ("Darius"), procesa el resto de la frase como comando.
- **Modo AUTO:**
  - Escucha continua que procesa de inmediato cualquier frase capturada.
  - Si coincide con un comando del sistema o de Obsidian, lo ejecuta localmente; de lo contrario, lo envía al motor de IA activo.
