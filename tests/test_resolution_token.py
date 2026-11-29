from unittest.mock import MagicMock

import sys

import pytest

from tests import test_navigation_episode_selection  # noqa: F401  (installs Kodi stubs)
from lib import navigation

PREFIX = "plugin.video.jacktorr.resolution_status."


@pytest.fixture
def env(monkeypatch):
    window = MagicMock()
    window_cls = MagicMock(return_value=window)
    monkeypatch.setattr(sys.modules["xbmcgui"], "Window", window_cls)
    resolved = MagicMock()
    monkeypatch.setattr(navigation, "setResolvedUrl", resolved)
    monkeypatch.setattr(navigation.plugin, "args", {"resolution_token": ["tok"]}, raising=False)
    return window_cls, window, resolved


def _run(exc=None):
    def func():
        if exc is not None:
            raise exc

    return navigation.check_playable(func)()


def test_play_error_with_token_marks_failed_once(env):
    window_cls, window, resolved = env
    _run(navigation.PlayError("boom"))
    window_cls.assert_called_once_with(10000)
    window.setProperty.assert_called_once_with(PREFIX + "tok", "failed")
    resolved.assert_called_once()
    assert resolved.call_args[0][1] is False


def test_canceled_error_with_token_marks_failed(env, monkeypatch):
    _, window, resolved = env
    monkeypatch.setattr(navigation, "handle_player_stop", MagicMock())
    _run(navigation.CanceledError("c", "hash", "name"))
    window.setProperty.assert_called_once_with(PREFIX + "tok", "failed")
    resolved.assert_called_once()


def test_property_set_before_handle(env):
    _, window, _ = env
    order = []
    window.setProperty.side_effect = lambda *a: order.append("prop")

    class E(navigation.PlayError):
        def handle(self):
            order.append("handle")

    _run(E("x"))
    assert order == ["prop", "handle"]


def test_generic_exception_marks_once_and_reraises(env):
    _, window, resolved = env
    err = ValueError("bad")
    with pytest.raises(ValueError) as info:
        _run(err)
    assert info.value is err
    window.setProperty.assert_called_once_with(PREFIX + "tok", "failed")
    resolved.assert_called_once()


def test_nested_wrappers_mark_once(env):
    _, window, resolved = env
    inner = navigation.check_playable(lambda: (_ for _ in ()).throw(ValueError("x")))
    with pytest.raises(ValueError):
        navigation.check_playable(inner)()
    window.setProperty.assert_called_once()
    resolved.assert_called_once()


@pytest.mark.parametrize("args", [{}, {"resolution_token": []}, {"resolution_token": [""]}])
def test_no_token_no_property(env, monkeypatch, args):
    _, window, resolved = env
    monkeypatch.setattr(navigation.plugin, "args", args, raising=False)
    _run(navigation.PlayError("boom"))
    window.setProperty.assert_not_called()
    resolved.assert_called_once()


def test_success_no_property(env):
    window_cls, window, resolved = env
    _run()
    window.setProperty.assert_not_called()
    resolved.assert_not_called()


def test_helper_failure_does_not_mask_original_error(env):
    window_cls, _, resolved = env
    window_cls.side_effect = RuntimeError("window gone")
    err = ValueError("original")
    with pytest.raises(ValueError) as info:
        _run(err)
    assert info.value is err
