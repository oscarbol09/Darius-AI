"""
test_media_controller.py — Pruebas unitarias para el controlador multimedia de Darius AI
================================================================================================
Cubre la limpieza de expresiones de voz para reproducción musical.
"""

from unittest.mock import patch

import pytest

from src.darius_ai.system.media_controller import (
    MediaController,
    clean_media_query,
    clean_youtube_query,
    get_media_controller,
)


class TestCleanMediaQuery:
    @pytest.mark.parametrize(
        ("raw_input", "expected"),
        [
            ("reproduce música de Daft Punk", "Daft Punk"),
            ("pon la canción Bohemian Rhapsody", "Bohemian Rhapsody"),
            ("escuchar a Queen", "Queen"),
            ("reproducir el tema Hotel California", "Hotel California"),
            ("pon música de Pink Floyd en spotify", "Pink Floyd"),
            ("pon canciones de The Beatles en youtube", "The Beatles"),
            ("play music by Hans Zimmer", "Hans Zimmer"),
            ("toca algo de Michael Jackson", "Michael Jackson"),
            ("pon 'Billie Jean'", "Billie Jean"),
            ("reproduce", ""),
            ("", ""),
        ],
    )
    def test_clean_media_query_variations(self, raw_input, expected):
        result = clean_media_query(raw_input)
        assert result.strip() == expected.strip()

    def test_clean_media_query_method_on_controller(self):
        controller = MediaController()
        assert controller.clean_media_query("pon música de AC/DC") == "AC/DC"


class TestSingleton:
    def test_get_media_controller_singleton(self):
        c1 = get_media_controller()
        c2 = get_media_controller()
        assert c1 is c2
        assert isinstance(c1, MediaController)


class TestCleanYoutubeQuery:
    @pytest.mark.parametrize(
        ("raw_input", "expected"),
        [
            ("busca en youtube bohemian rhapsody", "bohemian rhapsody"),
            ("reproduce en youtube Imagine Dragons", "Imagine Dragons"),
            ("pon Bohemian Rhapsody en youtube", "Bohemian Rhapsody"),
            ("search on youtube interstellar theme", "interstellar theme"),
            ("ver video de trailer matrix en youtube", "trailer matrix"),
            ("youtube lofi hip hop", "lofi hip hop"),
            ("pon música de Daft Punk", "Daft Punk"),
            ("youtube", ""),
            ("", ""),
        ],
    )
    def test_clean_youtube_query_variations(self, raw_input, expected):
        res = clean_youtube_query(raw_input)
        assert res.strip() == expected.strip()

    def test_clean_youtube_query_controller_method(self):
        controller = MediaController()
        res = controller.clean_youtube_query("reproduce en youtube Queen")
        assert res == "Queen"


class TestSearchAndPlayYouTube:
    @pytest.fixture
    def controller(self):
        return MediaController()

    @patch("webbrowser.open")
    @patch.object(MediaController, "play_pause")
    def test_search_and_play_youtube_success_autoplay(self, mock_play_pause, mock_web_open, controller):
        mock_web_open.return_value = True
        mock_play_pause.return_value = (True, "Play/Pause sent")

        success, msg = controller.search_and_play_youtube("reproduce en youtube Bohemian Rhapsody", auto_play=True)
        assert success is True
        assert "Bohemian Rhapsody" in msg
        assert "youtube.com/results?search_query=Bohemian+Rhapsody" in msg
        mock_web_open.assert_called_once_with("https://www.youtube.com/results?search_query=Bohemian+Rhapsody")
        mock_play_pause.assert_called_once()

    @patch("webbrowser.open")
    @patch.object(MediaController, "play_pause")
    def test_search_and_play_youtube_no_autoplay(self, mock_play_pause, mock_web_open, controller):
        mock_web_open.return_value = True

        success, msg = controller.search_and_play_youtube("busca en youtube Daft Punk", auto_play=False)
        assert success is True
        assert "Daft Punk" in msg
        mock_web_open.assert_called_once()
        mock_play_pause.assert_not_called()

    def test_search_and_play_youtube_empty_query(self, controller):
        success, msg = controller.search_and_play_youtube("   ")
        assert success is False
        assert "vacía o inválida" in msg

    def test_search_and_play_youtube_only_noise(self, controller):
        success, msg = controller.search_and_play_youtube("busca en youtube")
        assert success is False
        assert "vacía o inválida" in msg

    @patch("src.darius_ai.system.media_controller.is_safe_url")
    def test_search_and_play_youtube_antissrf_blocked(self, mock_is_safe, controller):
        mock_is_safe.return_value = (False, "Blocked metadata IP")
        success, msg = controller.search_and_play_youtube("test query")
        assert success is False
        assert "Anti-SSRF" in msg

    @patch("webbrowser.open", side_effect=Exception("Browser launch failed"))
    def test_search_and_play_youtube_browser_exception(self, mock_web_open, controller):
        success, msg = controller.search_and_play_youtube("lofi hip hop")
        assert success is False
        assert "Error al abrir YouTube" in msg
