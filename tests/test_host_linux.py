"""Linux backend: command construction, tool fallbacks and .desktop discovery."""

import os
import sys

import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import Capability, MediaKey
from src.darius_ai.host.linux import LinuxBackend
from src.darius_ai.host.runner import NOT_FOUND, CommandResult
from tests.host_fakes import FakeRunner, which_with


def make(*tools, results=None, **kwargs):
    runner = FakeRunner(results)
    return LinuxBackend(runner=runner, which=which_with(*tools), **kwargs), runner


class TestVolume:
    def test_prefers_pipewire(self):
        host, run = make("wpctl", "pactl", "amixer")
        assert host.set_volume(40).ok
        assert run.calls == [["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "40%"]]

    def test_falls_back_to_pulseaudio_then_alsa(self):
        host, run = make("pactl", "amixer")
        host.set_volume(40)
        assert run.calls[-1] == ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "40%"]
        host, run = make("amixer")
        host.set_volume(40)
        assert run.calls[-1] == ["amixer", "-q", "sset", "Master", "40%"]

    def test_percent_is_clamped(self):
        host, run = make("wpctl")
        host.set_volume(250)
        host.set_volume(-5)
        assert [c[-1] for c in run.calls] == ["100%", "0%"]

    def test_relative_change_never_exceeds_full_volume_on_pipewire(self):
        host, run = make("wpctl")
        host.change_volume(5)
        host.change_volume(-10)
        assert run.calls[0] == ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"]
        assert run.calls[1][-1] == "10%-"

    def test_toggle_mute(self):
        host, run = make("pactl")
        assert host.toggle_mute().ok
        assert run.calls == [["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]]

    def test_reports_how_to_fix_when_no_audio_tool_exists(self):
        host, run = make()
        result = host.set_volume(10)
        assert result.ok is False
        assert "wireplumber" in result.message or "pulseaudio" in result.message
        assert run.calls == []


class TestMedia:
    @pytest.mark.parametrize(
        ("key", "verb"),
        [
            (MediaKey.PLAY_PAUSE, "play-pause"),
            (MediaKey.NEXT, "next"),
            (MediaKey.PREVIOUS, "previous"),
            (MediaKey.STOP, "stop"),
        ],
    )
    def test_media_keys_go_through_playerctl(self, key, verb):
        host, run = make("playerctl")
        assert host.media_key(key).ok
        assert run.calls == [["playerctl", verb]]

    def test_missing_playerctl_is_reported(self):
        host, _ = make()
        result = host.media_key(MediaKey.NEXT)
        assert not result.ok
        assert "playerctl" in result.message


class TestSessionAndPower:
    def test_lock_uses_the_first_locker_that_succeeds(self):
        host, run = make(
            "loginctl",
            "xdg-screensaver",
            results={"loginctl": CommandResult(1, stderr="no session")},
        )
        assert host.lock_screen().ok
        assert run.calls == [["loginctl", "lock-session"], ["xdg-screensaver", "lock"]]

    def test_lock_fails_cleanly_without_any_locker(self):
        host, _ = make()
        assert not host.lock_screen().ok

    def test_power_actions_use_systemctl(self):
        host, run = make("systemctl")
        host.sleep()
        host.shutdown()
        host.restart()
        assert run.calls == [["systemctl", "suspend"], ["systemctl", "poweroff"], ["systemctl", "reboot"]]

    def test_log_out_targets_the_current_session(self, monkeypatch):
        monkeypatch.setenv("XDG_SESSION_ID", "7")
        host, run = make("loginctl")
        assert host.log_out().ok
        assert run.calls == [["loginctl", "terminate-session", "7"]]


class TestOpenAndLaunch:
    def test_open_target_detaches_xdg_open(self):
        host, run = make("xdg-open")
        assert host.open_target("https://example.com").ok
        assert run.detached == [["xdg-open", "https://example.com"]]

    def test_open_target_falls_back_to_gio(self):
        host, run = make("gio")
        host.open_target("/home/user/a.pdf")
        assert run.detached == [["gio", "open", "/home/user/a.pdf"]]

    def test_launch_app_splits_the_stored_command_without_a_shell(self):
        host, run = make()
        assert host.launch_app("firefox --new-window 'a b'").ok
        assert run.detached == [["firefox", "--new-window", "a b"]]

    def test_launch_app_rejects_an_empty_command(self):
        host, run = make()
        assert not host.launch_app("   ").ok
        assert run.detached == []


class TestInstalledApps:
    def _write(self, directory, name, body):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(body, encoding="utf-8")

    def test_reads_desktop_entries_and_cleans_field_codes(self, tmp_path):
        apps = tmp_path / "applications"
        self._write(
            apps,
            "firefox.desktop",
            "[Desktop Entry]\nType=Application\nName=Firefox Web Browser\n"
            "Name[es]=Navegador\nExec=/usr/bin/firefox %u\n",
        )
        host, _ = make(apps_dirs=[apps])
        found = host.installed_apps()
        assert found["firefox web browser"] == "/usr/bin/firefox"
        assert found["firefox"] == "/usr/bin/firefox"  # binary name is also a key

    def test_skips_hidden_and_non_application_entries(self, tmp_path):
        apps = tmp_path / "applications"
        self._write(apps, "a.desktop", "[Desktop Entry]\nType=Application\nName=Hidden\nExec=hid\nNoDisplay=true\n")
        self._write(apps, "b.desktop", "[Desktop Entry]\nType=Link\nName=Link\nURL=x\n")
        self._write(apps, "c.desktop", "[Desktop Entry]\nType=Application\nName=Visible\nExec=vis\n")
        host, _ = make(apps_dirs=[apps])
        assert set(host.installed_apps()) == {"visible", "vis"}

    def test_earlier_directories_win_on_name_clash(self, tmp_path):
        user, system = tmp_path / "user", tmp_path / "system"
        self._write(user, "x.desktop", "[Desktop Entry]\nType=Application\nName=Editor\nExec=user-editor\n")
        self._write(system, "x.desktop", "[Desktop Entry]\nType=Application\nName=Editor\nExec=system-editor\n")
        host, _ = make(apps_dirs=[user, system])
        assert host.installed_apps()["editor"] == "user-editor"

    def test_tolerates_unreadable_or_malformed_files(self, tmp_path):
        apps = tmp_path / "applications"
        self._write(apps, "bad.desktop", "\x00\x01 not a desktop file")
        self._write(apps, "ok.desktop", "[Desktop Entry]\nType=Application\nName=Ok\nExec=ok\n")
        host, _ = make(apps_dirs=[apps])
        assert "ok" in host.installed_apps()

    def test_percent_escape_in_exec_is_preserved(self, tmp_path):
        apps = tmp_path / "applications"
        self._write(apps, "p.desktop", "[Desktop Entry]\nType=Application\nName=Pct\nExec=tool --fmt=100%%\n")
        host, _ = make(apps_dirs=[apps])
        assert host.installed_apps()["pct"] == "tool --fmt=100%"


class TestSpeech:
    def test_speaks_with_speech_dispatcher_and_waits(self):
        host, run = make("spd-say")
        assert host.speak("hola señor").ok
        assert run.calls == [["spd-say", "-w", "hola señor"]]

    def test_maps_words_per_minute_to_the_dispatcher_scale(self):
        host, run = make("spd-say")
        host.speak("hola", rate_wpm=262)
        assert run.calls[0][:3] == ["spd-say", "-w", "-r"]
        assert 0 < int(run.calls[0][3]) <= 100

    def test_falls_back_to_espeak_ng_with_wpm(self):
        host, run = make("espeak-ng")
        host.speak("hola", rate_wpm=200)
        assert run.calls == [["espeak-ng", "-s", "200", "hola"]]

    def test_text_starting_with_a_dash_is_not_parsed_as_an_option(self):
        host, run = make("espeak-ng")
        host.speak("-v hacked")
        assert run.calls[0][-1].startswith(" ")

    def test_no_engine_installed(self):
        host, _ = make()
        assert not host.speak("hola").ok


@pytest.mark.skipif(sys.platform == "win32", reason="exercises real fcntl locks, which Windows lacks")
class TestSingleInstance:
    def test_second_holder_is_refused_until_the_first_releases(self, tmp_path):
        first, _ = make(lock_dir=tmp_path)
        second, _ = make(lock_dir=tmp_path)
        assert first.acquire_single_instance("darius") is True
        assert second.acquire_single_instance("darius") is False
        first.release_single_instance()
        assert second.acquire_single_instance("darius") is True
        second.release_single_instance()

    def test_different_names_do_not_collide(self, tmp_path):
        a, _ = make(lock_dir=tmp_path)
        b, _ = make(lock_dir=tmp_path)
        assert a.acquire_single_instance("one") and b.acquire_single_instance("two")
        a.release_single_instance()
        b.release_single_instance()

    def test_lock_file_is_created_inside_the_lock_dir(self, tmp_path):
        host, _ = make(lock_dir=tmp_path / "nested" / "dir")
        assert host.acquire_single_instance("darius")
        assert (tmp_path / "nested" / "dir" / "darius.lock").exists()
        host.release_single_instance()


class TestCapabilities:
    def test_declares_only_what_the_installed_tools_can_do(self):
        full, _ = make("wpctl", "playerctl", "loginctl", "systemctl", "xdg-open", "spd-say")
        assert {
            Capability.VOLUME,
            Capability.MEDIA_KEYS,
            Capability.LOCK_SCREEN,
            Capability.POWER,
            Capability.OPEN_TARGET,
            Capability.LOCAL_SPEECH,
        } <= full.capabilities
        bare, _ = make()
        assert Capability.VOLUME not in bare.capabilities
        assert Capability.INSTALLED_APPS in bare.capabilities  # file scan needs no tool

    def test_missing_binary_result_is_treated_as_failure(self):
        host, _ = make("playerctl", results={"playerctl": CommandResult(NOT_FOUND, stderr="gone")})
        assert not host.media_key(MediaKey.STOP).ok


@pytest.mark.skipif(os.name != "posix", reason="registry mapping imports the POSIX backend")
def test_registry_maps_linux_platform_strings():
    assert isinstance(registry.create_backend("linux"), LinuxBackend)
    assert isinstance(registry.create_backend("linux2"), LinuxBackend)
