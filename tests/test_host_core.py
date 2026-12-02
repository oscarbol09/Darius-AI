"""Contract of the host layer: command runner, default backend and registry."""

import sys
import time

import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import ActionResult, Capability, HostBackend, MediaKey, UnsupportedBackend
from src.darius_ai.host.runner import NOT_FOUND, TIMED_OUT, run_command


class TestRunCommand:
    def test_captures_stdout_and_exit_code(self):
        result = run_command([sys.executable, "-c", "print('hola')"])
        assert result.ok
        assert result.stdout.strip() == "hola"

    def test_nonzero_exit_is_not_ok(self):
        result = run_command([sys.executable, "-c", "import sys; sys.exit(3)"])
        assert not result.ok
        assert result.returncode == 3

    def test_missing_binary_reports_not_found_instead_of_raising(self):
        result = run_command(["darius-definitely-not-installed-binary"])
        assert result.returncode == NOT_FOUND
        assert "not found" in result.stderr

    def test_timeout_reports_timed_out_instead_of_raising(self):
        result = run_command([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.3)
        assert result.returncode == TIMED_OUT

    def test_detach_returns_before_the_process_finishes(self):
        started = time.monotonic()
        result = run_command([sys.executable, "-c", "import time; time.sleep(1.5)"], detach=True)
        assert result.ok
        assert time.monotonic() - started < 1.0

    def test_arguments_are_never_interpreted_by_a_shell(self):
        result = run_command([sys.executable, "-c", "import sys; print(sys.argv[1])", "a; echo injected"])
        assert result.stdout.strip() == "a; echo injected"


class TestDefaultBackend:
    def test_every_action_is_unsupported_until_a_backend_implements_it(self):
        backend = UnsupportedBackend("plan9")
        for call in (
            lambda: backend.set_volume(50),
            lambda: backend.change_volume(5),
            lambda: backend.toggle_mute(),
            lambda: backend.media_key(MediaKey.PLAY_PAUSE),
            lambda: backend.lock_screen(),
            lambda: backend.sleep(),
            lambda: backend.shutdown(),
            lambda: backend.restart(),
            lambda: backend.log_out(),
            lambda: backend.open_target("https://example.com"),
            lambda: backend.launch_app("whatever"),
            lambda: backend.speak("hola"),
        ):
            result = call()
            assert isinstance(result, ActionResult)
            assert result.ok is False
            assert "plan9" in result.message

    def test_unsupported_message_names_the_missing_action(self):
        assert "lock_screen" in UnsupportedBackend("plan9").lock_screen().message

    def test_capabilities_are_empty_by_default(self):
        backend = UnsupportedBackend("plan9")
        assert backend.capabilities == frozenset()
        assert backend.supports(Capability.VOLUME) is False

    def test_installed_apps_is_empty_and_single_instance_always_granted(self):
        backend = UnsupportedBackend("plan9")
        assert backend.installed_apps() == {}
        assert backend.acquire_single_instance("darius") is True

    def test_backend_is_abstractly_extensible(self):
        class Tiny(HostBackend):
            name = "tiny"
            capabilities = frozenset({Capability.VOLUME})

            def set_volume(self, percent):
                return ActionResult(True, f"volume {percent}")

        tiny = Tiny()
        assert tiny.supports(Capability.VOLUME)
        assert tiny.set_volume(40).message == "volume 40"
        assert tiny.lock_screen().ok is False


class TestRegistry:
    def test_unknown_platform_falls_back_to_unsupported_backend(self):
        backend = registry.create_backend("plan9")
        assert isinstance(backend, UnsupportedBackend)
        assert backend.name == "plan9"

    def test_get_host_is_cached_until_reset(self, monkeypatch):
        monkeypatch.setattr(registry, "create_backend", lambda name: UnsupportedBackend(name))
        registry.reset_host()
        try:
            first = registry.get_host()
            assert registry.get_host() is first
            registry.reset_host()
            assert registry.get_host() is not first
        finally:
            registry.reset_host()

    def test_set_host_overrides_the_detected_backend(self):
        fake = UnsupportedBackend("fake")
        registry.set_host(fake)
        try:
            assert registry.get_host() is fake
        finally:
            registry.reset_host()


@pytest.mark.parametrize("key", list(MediaKey))
def test_media_keys_have_stable_string_values(key):
    assert key.value in {"play_pause", "next", "previous", "stop"}
