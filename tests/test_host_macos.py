"""macOS backend: AppleScript, pmset, open and say command construction."""

import sys

import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import Capability, MediaKey
from src.darius_ai.host.macos import MacBackend
from src.darius_ai.host.runner import CommandResult
from tests.host_fakes import FakeRunner, which_with

ALL_TOOLS = ("osascript", "pmset", "open", "say")


def make(*tools, results=None, **kwargs):
    runner = FakeRunner(results)
    return MacBackend(runner=runner, which=which_with(*(tools or ALL_TOOLS)), **kwargs), runner


def script_of(call):
    """Join every -e fragment of an osascript call."""
    assert call[0] == "osascript"
    return "\n".join(call[i + 1] for i, part in enumerate(call) if part == "-e")


class TestVolume:
    def test_set_volume(self):
        host, run = make()
        assert host.set_volume(40).ok
        assert run.calls == [["osascript", "-e", "set volume output volume 40"]]

    def test_set_volume_is_clamped(self):
        host, run = make()
        host.set_volume(900)
        host.set_volume(-3)
        assert [c[-1] for c in run.calls] == ["set volume output volume 100", "set volume output volume 0"]

    def test_relative_change_is_computed_and_clamped_inside_the_script(self):
        host, run = make()
        host.change_volume(-10)
        script = script_of(run.calls[0])
        assert "(-10)" in script
        assert "if v > 100 then set v to 100" in script
        assert "if v < 0 then set v to 0" in script
        assert script.rstrip().endswith("set volume output volume v")

    def test_toggle_mute_flips_the_current_state(self):
        host, run = make()
        host.toggle_mute()
        script = script_of(run.calls[0])
        assert "output muted of (get volume settings)" in script
        assert "not" in script

    def test_failure_message_comes_from_osascript(self):
        host, _ = make(results={"osascript": CommandResult(1, stderr="execution error")})
        result = host.set_volume(10)
        assert not result.ok
        assert "execution error" in result.message


class TestMedia:
    def test_play_pause_targets_spotify_then_music(self):
        host, run = make()
        assert host.media_key(MediaKey.PLAY_PAUSE).ok
        script = script_of(run.calls[0])
        assert 'application "Spotify" is running' in script
        assert 'tell application "Spotify" to playpause' in script
        assert 'tell application "Music" to playpause' in script

    def test_stop_uses_each_players_own_verb(self):
        host, run = make()
        host.media_key(MediaKey.STOP)
        script = script_of(run.calls[0])
        assert 'tell application "Spotify" to pause' in script
        assert 'tell application "Music" to stop' in script

    @pytest.mark.parametrize(
        ("key", "verb"),
        [(MediaKey.NEXT, "next track"), (MediaKey.PREVIOUS, "previous track")],
    )
    def test_track_navigation(self, key, verb):
        host, run = make()
        host.media_key(key)
        assert f'tell application "Spotify" to {verb}' in script_of(run.calls[0])

    def test_script_reports_when_no_player_is_running(self):
        host, run = make()
        host.media_key(MediaKey.NEXT)
        assert "no running media player" in script_of(run.calls[0])


class TestSessionAndPower:
    def test_lock_sleeps_the_display(self):
        host, run = make()
        assert host.lock_screen().ok
        assert run.calls == [["pmset", "displaysleepnow"]]

    def test_sleep(self):
        host, run = make()
        host.sleep()
        assert run.calls == [["pmset", "sleepnow"]]

    @pytest.mark.parametrize(
        ("method", "event"),
        [("shutdown", "shut down"), ("restart", "restart"), ("log_out", "log out")],
    )
    def test_power_events_go_through_system_events(self, method, event):
        host, run = make()
        assert getattr(host, method)().ok
        assert run.calls == [["osascript", "-e", f'tell application "System Events" to {event}']]


class TestOpenAndLaunch:
    def test_open_target(self):
        host, run = make()
        assert host.open_target("https://example.com").ok
        assert run.calls == [["open", "https://example.com"]]

    def test_launch_app_uses_the_bundle_path(self):
        host, run = make()
        assert host.launch_app("/Applications/Safari.app").ok
        assert run.calls == [["open", "-a", "/Applications/Safari.app"]]

    def test_launch_failure_surfaces_the_reason(self):
        host, _ = make(results={"open": CommandResult(1, stderr="Unable to find application")})
        result = host.launch_app("/Applications/Nope.app")
        assert not result.ok
        assert "Unable to find" in result.message


class TestInstalledApps:
    def test_lists_app_bundles_by_lowercase_name(self, tmp_path):
        apps = tmp_path / "Applications"
        (apps / "Safari.app").mkdir(parents=True)
        (apps / "Visual Studio Code.app").mkdir()
        (apps / "readme.txt").write_text("x")
        (apps / "Folder").mkdir()
        host, _ = make(apps_dirs=[apps])
        found = host.installed_apps()
        assert found == {
            "safari": str(apps / "Safari.app"),
            "visual studio code": str(apps / "Visual Studio Code.app"),
        }

    def test_first_directory_wins_and_missing_directories_are_ignored(self, tmp_path):
        system, user = tmp_path / "system", tmp_path / "user"
        (system / "Notes.app").mkdir(parents=True)
        (user / "Notes.app").mkdir(parents=True)
        host, _ = make(apps_dirs=[tmp_path / "absent", system, user])
        assert host.installed_apps()["notes"] == str(system / "Notes.app")


class TestSpeech:
    def test_say_with_rate(self):
        host, run = make()
        assert host.speak("hola señor", rate_wpm=200).ok
        assert run.calls == [["say", "-r", "200", "hola señor"]]

    def test_say_without_rate(self):
        host, run = make()
        host.speak("hola")
        assert run.calls == [["say", "hola"]]

    def test_leading_dash_is_not_parsed_as_an_option(self):
        host, run = make()
        host.speak("-v Alex")
        assert run.calls[0][-1].startswith(" ")


class TestCapabilities:
    def test_a_stock_mac_supports_everything(self):
        host, _ = make()
        assert set(Capability) <= host.capabilities

    def test_missing_tools_remove_their_capabilities(self):
        host, _ = make("open")
        assert Capability.VOLUME not in host.capabilities
        assert Capability.OPEN_TARGET in host.capabilities
        assert Capability.INSTALLED_APPS in host.capabilities

    def test_action_without_its_tool_fails_with_a_message(self):
        host, run = make("open")
        result = host.set_volume(10)
        assert not result.ok
        assert "osascript" in result.message
        assert run.calls == []


@pytest.mark.skipif(sys.platform == "win32", reason="exercises real fcntl locks, which Windows lacks")
def test_single_instance_lock_is_shared_with_the_posix_base(tmp_path):
    first, _ = make(lock_dir=tmp_path)
    second, _ = make(lock_dir=tmp_path)
    assert first.acquire_single_instance("darius")
    assert not second.acquire_single_instance("darius")
    first.release_single_instance()


def test_registry_maps_darwin():
    assert isinstance(registry.create_backend("darwin"), MacBackend)
