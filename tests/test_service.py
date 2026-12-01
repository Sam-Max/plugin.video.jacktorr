import json
import logging
import sys
import threading
import types
from unittest.mock import MagicMock

import pytest
from requests.exceptions import ConnectionError


class _Addon:
    def getAddonInfo(self, key):
        return {
            "name": "JackTorr",
            "id": "plugin.video.jacktorr",
            "path": ".",
            "icon": "",
            "profile": "",
        }[key]

    def getLocalizedString(self, string_id):
        return str(string_id)

    def getSetting(self, setting):
        return {"service_host": "localhost", "service_port": "8090"}.get(
            setting, "0"
        )

    def setSetting(self, _setting, _value):
        return None

    def openSettings(self):
        return None


xbmc = types.ModuleType("xbmc")
xbmc.Monitor = type("Monitor", (), {"__init__": lambda self: None})
xbmc.executebuiltin = lambda _command: None
xbmc.LOGFATAL = 50
xbmc.LOGERROR = 40
xbmc.LOGWARNING = 30
xbmc.LOGINFO = 20
xbmc.LOGDEBUG = 10
xbmc.LOGNONE = 0

xbmcgui = types.ModuleType("xbmcgui")
xbmcgui.Dialog = lambda: MagicMock()

xbmcaddon = types.ModuleType("xbmcaddon")
xbmcaddon.Addon = _Addon

xbmcvfs = types.ModuleType("xbmcvfs")
xbmcvfs.translatePath = lambda path: path

sys.modules.setdefault("xbmc", xbmc)
sys.modules.setdefault("xbmcgui", xbmcgui)
sys.modules.setdefault("xbmcaddon", xbmcaddon)
sys.modules.setdefault("xbmcvfs", xbmcvfs)

from lib import service


def _monitor():
    monitor = service.DaemonMonitor.__new__(service.DaemonMonitor)
    monitor._settings_set_uri = "settings"
    return monitor


def _sync_monitor(daemon_settings, kodi_settings):
    monitor = _monitor()
    monitor._refresh_connection = MagicMock()
    monitor._get_daemon_settings = MagicMock(return_value=daemon_settings)
    monitor._get_kodi_settings = MagicMock(return_value=kodi_settings)
    monitor._request = MagicMock(return_value=MagicMock(status_code=200))
    return monitor


def test_update_daemon_settings_skips_remote_write_when_sync_disabled(monkeypatch):
    monitor = _monitor()
    monitor._refresh_connection = MagicMock()
    monitor._get_daemon_settings = MagicMock()

    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: False)

    assert monitor._update_daemon_settings() is True
    monitor._refresh_connection.assert_called_once_with()
    monitor._get_daemon_settings.assert_not_called()


def test_get_daemon_settings_handles_unavailable_torrserver(caplog):
    monitor = _monitor()
    monitor._base_url = "http://192.168.50.26:5665"
    monitor._request = MagicMock(side_effect=ConnectionError("Connection refused"))

    with caplog.at_level(logging.ERROR):
        assert monitor._get_daemon_settings() is None

    assert "TorrServer is unavailable at http://192.168.50.26:5665" in caplog.text


def test_settings_callback_retries_after_unavailable_daemon(monkeypatch):
    monitor = _monitor()
    monitor._lock = threading.Lock()
    monitor._enabled = None
    monitor._update_daemon_settings = MagicMock(return_value=False)
    monkeypatch.setattr(service, "service_enabled", lambda: True)

    monitor.onSettingsChanged()
    monitor.onSettingsChanged()

    assert monitor._update_daemon_settings.call_count == 2


def test_update_daemon_settings_writes_when_sync_enabled_and_settings_differ(monkeypatch):
    monitor = _monitor()
    monitor._refresh_connection = MagicMock()
    monitor._get_daemon_settings = MagicMock(return_value={"CacheSize": 1})
    monitor._get_kodi_settings = MagicMock(return_value={"CacheSize": 2})
    monitor._request = MagicMock(return_value=MagicMock(status_code=200))

    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)

    assert monitor._update_daemon_settings() is True
    monitor._refresh_connection.assert_called_once_with()
    monitor._request.assert_called_once_with(
        "post",
        "settings",
        data=json.dumps({"action": "set", "sets": {"CacheSize": 2}}),
    )


def test_update_daemon_settings_does_not_write_when_enabled_settings_match(monkeypatch):
    monitor = _monitor()
    monitor._refresh_connection = MagicMock()
    settings = {"CacheSize": 2}
    monitor._get_daemon_settings = MagicMock(return_value=settings)
    monitor._get_kodi_settings = MagicMock(return_value=settings)
    monitor._request = MagicMock()

    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)

    assert monitor._update_daemon_settings() is True
    monitor._refresh_connection.assert_called_once_with()
    monitor._request.assert_not_called()


def test_update_daemon_settings_preserves_unmanaged_server_fields(monkeypatch):
    daemon_settings = {
        "EnableRutorSearch": False,
        "EnableTorznabSearch": False,
        "TorznabUrls": [{"Name": "indexer", "Url": "http://secret"}],
        "Indexers": {"token": "abc"},
        "Nested": {"A": 1, "B": {"C": True}},
        "KeepFalse": False,
        "KeepZero": 0,
        "KeepEmpty": "",
    }
    kodi_settings = {"EnableRutorSearch": True, "EnableTorznabSearch": True}
    monitor = _sync_monitor(daemon_settings, kodi_settings)
    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)

    assert monitor._update_daemon_settings() is True

    monitor._request.assert_called_once()
    payload = json.loads(monitor._request.call_args.kwargs["data"])
    assert payload["action"] == "set"
    assert payload["sets"]["EnableRutorSearch"] is True
    assert payload["sets"]["EnableTorznabSearch"] is True
    assert payload["sets"]["TorznabUrls"] == [
        {"Name": "indexer", "Url": "http://secret"}
    ]
    assert payload["sets"]["Indexers"] == {"token": "abc"}
    assert payload["sets"]["Nested"] == {"A": 1, "B": {"C": True}}
    assert payload["sets"]["KeepFalse"] is False
    assert payload["sets"]["KeepZero"] == 0
    assert payload["sets"]["KeepEmpty"] == ""


def test_update_daemon_settings_skips_write_when_only_remote_fields_differ(monkeypatch):
    kodi_settings = {"EnableRutorSearch": True}
    daemon_settings = {
        "EnableRutorSearch": True,
        "EnableTorznabSearch": False,
        "TorznabUrls": ["http://indexer"],
    }
    monitor = _sync_monitor(daemon_settings, kodi_settings)
    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)

    assert monitor._update_daemon_settings() is True
    monitor._request.assert_not_called()


def test_get_daemon_settings_rejects_invalid_json_and_non_object_payloads(caplog):
    monitor = _monitor()
    monitor._base_url = "http://127.0.0.1:5665"
    responses = [
        MagicMock(status_code=200, json=MagicMock(side_effect=ValueError("bad json"))),
        MagicMock(status_code=200, json=MagicMock(return_value=["not", "a", "dict"])),
        MagicMock(status_code=200, json=MagicMock(return_value="secret-token")),
    ]
    for response in responses:
        monitor._request = MagicMock(return_value=response)
        with caplog.at_level(logging.ERROR):
            assert monitor._get_daemon_settings() is None

    assert "invalid JSON" in caplog.text or "payload" in caplog.text
    assert "secret-token" not in caplog.text


def test_update_daemon_settings_never_posts_invalid_remote_config(monkeypatch, caplog):
    monitor = _monitor()
    monitor._refresh_connection = MagicMock()
    monitor._request = MagicMock(
        return_value=MagicMock(
            status_code=200,
            json=MagicMock(side_effect=ValueError("invalid json")),
        )
    )
    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)

    with caplog.at_level(logging.ERROR):
        assert monitor._update_daemon_settings() is False

    assert monitor._request.call_count == 1
    payload = json.loads(monitor._request.call_args.kwargs["data"])
    assert payload["action"] == "get"


def test_settings_spec_never_exports_local_search_toggles_to_server():
    ids = [s["id"] for s in service.kodi.get_all_settings_spec()]

    assert "show_rutor_search" in ids
    assert "show_torznab_search" in ids
    assert "s:show_rutor_search" not in ids
    assert "s:show_torznab_search" not in ids
    assert "s:EnableTorznabSearch" in ids


class _FakeHTTPResult:
    def __init__(self, status_code, payload=None, raw=None):
        self.status_code = status_code
        self._payload = payload
        self._raw = raw
        self.text = raw if raw is not None else json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError(self._raw)
        return self._payload


class _FakeTorrServer:
    """In-memory HTTP transport modelling TorrServer's full-replacement
    settings API: GET-style post(action=get) returns the stored dict,
    post(action=set) replaces it entirely. Records every request."""

    def __init__(self, initial=None):
        self.config = dict(initial or {})
        self.requests = []

    def __call__(self, method, url, **kwargs):
        self.requests.append((method, url, json.loads(kwargs["data"])))
        action = json.loads(kwargs["data"])["action"]
        if action == "get":
            return _FakeHTTPResult(200, payload=dict(self.config))
        self.config = json.loads(kwargs["data"])["sets"]
        return _FakeHTTPResult(200, payload={})


def _public_monitor(monkeypatch, server, addon_settings=None):
    """Build a DaemonMonitor driven only through the public onSettingsChanged
    callback with a mocked HTTP transport and stubbed local addon settings."""
    monitor = _monitor()
    monitor._lock = threading.Lock()
    monitor._enabled = None
    monitor._request = server
    # Derive the s:* export spec from the real settings.xml, as __init__ does.
    monitor._settings_spec = [
        s
        for s in service.kodi.get_all_settings_spec()
        if s["id"].startswith("s:")
    ]
    addon_settings = dict(addon_settings or {})
    # Seed every s:* setting with its real settings.xml default so the spec
    # export reads like a real Kodi settings store.
    for spec in monitor._settings_spec:
        addon_settings.setdefault(spec["id"], spec.get("default", ""))
    addon_settings.setdefault("service_host", "localhost")
    addon_settings.setdefault("service_port", "8090")
    addon_settings.setdefault("service_login", "")
    addon_settings.setdefault("service_password", "")

    def fake_get_setting(setting):
        return addon_settings.get(setting, "")

    def fake_translatePath(path):
        return path

    # lib.kodi binds get_setting = ADDON.getSetting at import time, so patch
    # the module-level alias (the real read path used by the s:* spec export).
    monkeypatch.setattr(service.kodi, "get_setting", fake_get_setting)
    monkeypatch.setattr(service.kodi, "translatePath", fake_translatePath)
    monkeypatch.setattr(service, "service_enabled", lambda: True)
    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: True)
    return monitor


def _assert_preserved_unmanaged_fields(payload):
    assert payload["TorznabUrls"] == [
        {"Name": "dummy", "Url": "http://indexer.invalid", "Host": "h",
         "Key": "DUMMY-INDEXER-KEY"}
    ]
    assert payload["Indexers"] == {"token": "DUMMY-INDEXER-KEY"}
    assert payload["Nested"] == {"A": 1, "B": {"C": True}}
    assert payload["KeepFalse"] is False
    assert payload["KeepZero"] == 0
    assert payload["KeepEmpty"] == ""
    assert "UnknownFutureField" in payload


_REMOTE_CONFIG = {
    "EnableRutorSearch": False,
    "EnableTorznabSearch": False,
    "TorznabUrls": [
        {"Name": "dummy", "Url": "http://indexer.invalid", "Host": "h",
         "Key": "DUMMY-INDEXER-KEY"}
    ],
    "Indexers": {"token": "DUMMY-INDEXER-KEY"},
    "Nested": {"A": 1, "B": {"C": True}},
    "KeepFalse": False,
    "KeepZero": 0,
    "KeepEmpty": "",
    "UnknownFutureField": "keep",
}


def _managed_export_defaults():
    """Compute the managed s:* export values the same way the addon does,
    from the real settings.xml spec defaults (independent of production code)."""
    export = {}
    for spec in service.kodi.get_all_settings_spec():
        if not spec["id"].startswith("s:"):
            continue
        key = spec["id"].split(":", 1)[1]
        default = spec.get("default", "")
        kind = spec["type"]
        if kind in ("number", "enum") or (
            kind == "slider" and spec.get("option") == "int"
        ):
            export[key] = int(default) if default else 0
        elif kind == "bool":
            export[key] = default.lower() == "true"
        else:
            export[key] = default
    export["CacheSize"] = service.megabytes_to_bytes(export["CacheSize"])
    return export


def test_public_on_settings_changed_overlays_managed_settings_only(monkeypatch):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    monitor = _public_monitor(
        monkeypatch,
        server,
        addon_settings={"s:EnableRutorSearch": "true", "s:CacheSize": "25"},
    )

    monitor.onSettingsChanged()

    sets = [r[2]["sets"] for r in server.requests if r[2].get("action") == "set"]
    assert len(sets) == 1
    payload = sets[0]
    assert payload["EnableRutorSearch"] is True
    assert payload["CacheSize"] == 25 * 1024 * 1024
    assert payload["TorrentsSavePath"] == "/opt/ts/torrents"
    _assert_preserved_unmanaged_fields(payload)


def _builtin_monitor(
    monkeypatch, tmp_path, started_by_us, stored=None, active=True, extra=None
):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    settings = {"s:UseDisk": "true"}
    settings.update(extra or {})
    if stored is not None:
        settings["s:TorrentsSavePath"] = str(stored)
    monitor = _public_monitor(monkeypatch, server, addon_settings=settings)
    monkeypatch.setattr(service, "builtin_torrserver_active", lambda: active)
    monkeypatch.setattr(service.kodi, "ADDON_DATA", str(tmp_path))
    # The lifecycle is not under test: pretend the embedded server is known.
    monitor._sync_embedded_server = lambda: None
    if active:
        monitor._embedded = types.SimpleNamespace(started_by_us=started_by_us)
    return monitor, server


def _pushed_sets(server):
    return [r[2]["sets"] for r in server.requests if r[2].get("action") == "set"]


def test_builtin_server_keeps_torrents_in_addon_profile(monkeypatch, tmp_path):
    # The stored path (default /opt/ts/torrents) targets an external server.
    # Pushed to the built-in server, every chunk write failed and downloads
    # crawled at KB/s.
    monitor, server = _builtin_monitor(monkeypatch, tmp_path, True)

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    expected = tmp_path / "torrserver" / "torrents"
    assert [s["TorrentsSavePath"] for s in sets] == [str(expected)]
    assert sets[0]["UseDisk"] is True
    assert expected.is_dir()
    _assert_preserved_unmanaged_fields(sets[0])


def test_own_builtin_server_keeps_existing_writable_stored_dir(monkeypatch, tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir()
    monitor, server = _builtin_monitor(
        monkeypatch, tmp_path / "data", True, stored=custom
    )

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["TorrentsSavePath"] for s in sets] == [str(custom)]
    assert not (tmp_path / "data" / "torrserver" / "torrents").exists()
    _assert_preserved_unmanaged_fields(sets[0])


def test_reused_foreign_builtin_server_gets_stored_path(monkeypatch, tmp_path):
    monitor, server = _builtin_monitor(monkeypatch, tmp_path, False)

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["TorrentsSavePath"] for s in sets] == ["/opt/ts/torrents"]
    assert not (tmp_path / "torrserver").exists()
    _assert_preserved_unmanaged_fields(sets[0])


def test_builtin_off_pushes_stored_path(monkeypatch, tmp_path):
    monitor, server = _builtin_monitor(monkeypatch, tmp_path, False, active=False)

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["TorrentsSavePath"] for s in sets] == ["/opt/ts/torrents"]
    assert not (tmp_path / "torrserver").exists()
    _assert_preserved_unmanaged_fields(sets[0])


def _rutor_monitor(monkeypatch, tmp_path, platform, started_by_us, rutor="true", active=True):
    monitor, server = _builtin_monitor(
        monkeypatch, tmp_path, started_by_us, active=active,
        extra={"s:EnableRutorSearch": rutor},
    )
    monkeypatch.setattr(service, "builtin_platform", lambda: platform)
    return monitor, server


@pytest.mark.parametrize(
    "platform,started_by_us,rutor,expected",
    [
        ("android_arm", True, "true", False),
        ("android_arm64", True, "true", True),
        ("linux_x64", True, "true", True),
        ("android_arm", False, "true", True),
        ("android_arm", True, "false", False),
    ],
)
def test_rutor_push_on_builtin_server(
    monkeypatch, tmp_path, platform, started_by_us, rutor, expected
):
    monitor, server = _rutor_monitor(
        monkeypatch, tmp_path, platform, started_by_us, rutor
    )

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["EnableRutorSearch"] for s in sets] == [expected]
    _assert_preserved_unmanaged_fields(sets[0])


def test_rutor_push_unchanged_when_builtin_off(monkeypatch, tmp_path):
    monitor, server = _rutor_monitor(
        monkeypatch, tmp_path, "android_arm", False, active=False
    )

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["EnableRutorSearch"] for s in sets] == [True]
    _assert_preserved_unmanaged_fields(sets[0])


def test_rutor_override_logs_one_reason(monkeypatch, tmp_path, caplog):
    monitor, _ = _rutor_monitor(monkeypatch, tmp_path, "android_arm", True)

    with caplog.at_level(logging.INFO):
        monitor.onSettingsChanged()

    messages = [r.getMessage() for r in caplog.records if "Rutor" in r.getMessage()]
    assert len(messages) == 1
    assert "32-bit" in messages[0]


def test_profile_folder_failure_falls_back_to_stored_path(monkeypatch, tmp_path):
    monitor, server = _builtin_monitor(monkeypatch, tmp_path, True)

    def boom(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(service.os, "makedirs", boom)

    monitor.onSettingsChanged()

    sets = _pushed_sets(server)
    assert [s["TorrentsSavePath"] for s in sets] == ["/opt/ts/torrents"]
    _assert_preserved_unmanaged_fields(sets[0])


def test_public_on_settings_changed_skips_write_when_overlay_is_noop(monkeypatch):
    remote = dict(_REMOTE_CONFIG)
    # Every managed s:* field must already match the addon's exported values.
    remote.update(_managed_export_defaults())
    remote["EnableRutorSearch"] = True
    server = _FakeTorrServer(initial=remote)
    monitor = _public_monitor(
        monkeypatch,
        server,
        addon_settings={"s:EnableRutorSearch": "true", "s:CacheSize": "25"},
    )

    monitor.onSettingsChanged()

    assert not [r for r in server.requests if r[2].get("action") == "set"]


def test_public_on_settings_changed_repeated_calls_issue_single_write(monkeypatch):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    monitor = _public_monitor(
        monkeypatch,
        server,
        addon_settings={"s:EnableRutorSearch": "true"},
    )

    monitor.onSettingsChanged()
    monitor.onSettingsChanged()

    sets = [r for r in server.requests if r[2].get("action") == "set"]
    assert len(sets) == 1


def test_public_callback_makes_no_requests_when_sync_gate_is_off(monkeypatch):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    monitor = _public_monitor(monkeypatch, server)
    monkeypatch.setattr(service, "apply_settings_to_torrserver", lambda: False)

    monitor.onSettingsChanged()

    assert server.requests == []


def test_public_callback_makes_no_requests_when_service_is_disabled(monkeypatch):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    monitor = _public_monitor(monkeypatch, server)
    monkeypatch.setattr(service, "service_enabled", lambda: False)

    monitor.onSettingsChanged()

    assert server.requests == []


@pytest.mark.parametrize("payload", [None, ["not", "a", "dict"], "secret-token"])
def test_public_callback_never_writes_rejected_remote_config(monkeypatch, payload):
    server = _FakeTorrServer(initial=_REMOTE_CONFIG)
    monitor = _public_monitor(
        monkeypatch,
        server,
        addon_settings={"s:EnableRutorSearch": "true"},
    )
    if payload is None:
        server_result = _FakeHTTPResult(200, raw="not-json {{")
        response = server_result
    else:
        response = _FakeHTTPResult(200, payload=payload)

    def broken_get(method, url, **kwargs):
        if json.loads(kwargs["data"]).get("action") == "get":
            return response
        return server(method, url, **kwargs)

    monitor._request = broken_get

    assert monitor.onSettingsChanged() is None

    assert not [r for r in server.requests if r[2].get("action") == "set"]
    assert server.config == _REMOTE_CONFIG
    ids = [s["id"] for s in service.kodi.get_all_settings_spec()]

    assert "show_rutor_search" in ids
    assert "show_torznab_search" in ids
    assert "s:show_rutor_search" not in ids
    assert "s:show_torznab_search" not in ids
    assert "s:EnableTorznabSearch" in ids


def test_start_syncs_then_waits_for_abort():
    monitor = _monitor()
    monitor._lock = threading.Lock()
    monitor.onSettingsChanged = MagicMock()
    monitor.waitForAbort = MagicMock()

    monitor.start()

    monitor.onSettingsChanged.assert_called_once_with()
    monitor.waitForAbort.assert_called_once_with()


def test_refresh_connection_reloads_settings(monkeypatch):
    monitor = _monitor()

    monkeypatch.setattr(service, "get_service_host", lambda: "new-host")
    monkeypatch.setattr(service, "get_port", lambda: "9000")
    monkeypatch.setattr(service, "get_username", lambda: "new-user")
    monkeypatch.setattr(service, "get_password", lambda: "new-password")
    monkeypatch.setattr(service, "ssl_enabled", lambda: True)

    monitor._refresh_connection()

    assert monitor._host == "new-host"
    assert monitor._port == "9000"
    assert monitor._username == "new-user"
    assert monitor._password == "new-password"
    assert monitor._base_url == "https://new-host:9000"
    assert monitor._auth.username == "new-user"
    assert monitor._auth.password == "new-password"


def test_update_daemon_settings_refreshes_connection_before_gate(monkeypatch):
    monitor = _monitor()
    calls = []
    monitor._refresh_connection = MagicMock(side_effect=lambda: calls.append("refresh"))
    monitor._get_daemon_settings = MagicMock()

    def sync_gate():
        calls.append("gate")
        return False

    monkeypatch.setattr(service, "apply_settings_to_torrserver", sync_gate)

    assert monitor._update_daemon_settings() is True
    assert calls == ["refresh", "gate"]
    monitor._get_daemon_settings.assert_not_called()


class _FakeEmbedded:
    instances = []
    start_result = True

    def __init__(self, port, data_dir, log_path, **kwargs):
        self.port = port
        self.listen_ip = kwargs.get("listen_ip")
        self.data_dir = data_dir
        self.log_path = log_path
        self.calls = []
        _FakeEmbedded.instances.append(self)

    started_by_us_on_failure = False

    def start(self, timeout=30):
        self.calls.append("start")
        self.started_by_us = (
            _FakeEmbedded.start_result or _FakeEmbedded.started_by_us_on_failure
        )
        return _FakeEmbedded.start_result

    def stop(self):
        self.calls.append("stop")


def _embedded_monitor(monkeypatch, active=True, enabled=True, supported=True, port=8090):
    _FakeEmbedded.instances = []
    _FakeEmbedded.start_result = True
    _FakeEmbedded.started_by_us_on_failure = False
    state = {
        "active": active, "enabled": enabled, "supported": supported,
        "port": port, "lan": False,
    }
    monkeypatch.setattr(service, "builtin_torrserver_lan_enabled", lambda: state["lan"])
    monkeypatch.setattr(service, "EmbeddedTorrServer", _FakeEmbedded)
    monkeypatch.setattr(service, "builtin_platform", lambda: "android_arm")
    monkeypatch.setattr(service, "builtin_torrserver_active", lambda: state["active"])
    monkeypatch.setattr(service, "builtin_torrserver_enabled", lambda: state["enabled"])
    monkeypatch.setattr(
        service, "builtin_torrserver_supported", lambda: state["supported"]
    )
    monkeypatch.setattr(service, "get_port", lambda: state["port"])
    monkeypatch.setattr(service, "service_enabled", lambda: True)
    monitor = _monitor()
    monitor._lock = threading.Lock()
    monitor._enabled = None
    monitor.abortRequested = lambda: False
    monitor._update_daemon_settings = MagicMock(return_value=True)
    return monitor, state


@pytest.mark.parametrize("lan, listen_ip", [(False, "127.0.0.1"), (True, "0.0.0.0")])
def test_monitor_uses_linux_backend_and_honours_lan(monkeypatch, lan, listen_ip):
    from lib import torrserver_linux

    monitor, state = _embedded_monitor(monkeypatch)
    state["lan"] = lan
    owned = MagicMock(listen_ip=listen_ip)
    constructor = MagicMock(return_value=owned)
    monkeypatch.setattr(service, "builtin_platform", lambda: "linux_x64")
    monkeypatch.setattr(torrserver_linux, "LinuxTorrServer", constructor)
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()
    constructor.assert_called_once()
    assert constructor.call_args.kwargs["listen_ip"] == listen_ip
    owned.start.assert_called_once()
    assert _FakeEmbedded.instances == []
    state["active"] = False
    monitor.onSettingsChanged()
    owned.stop.assert_called_once()


@pytest.mark.parametrize("platform_key", ["linux_x64", "linux_arm64", "linux_armv7"])
def test_every_linux_key_uses_the_linux_backend(monkeypatch, platform_key):
    from lib import torrserver_linux

    monitor, _state = _embedded_monitor(monkeypatch)
    constructor = MagicMock(return_value=MagicMock(listen_ip="127.0.0.1"))
    monkeypatch.setattr(service, "builtin_platform", lambda: platform_key)
    monkeypatch.setattr(torrserver_linux, "LinuxTorrServer", constructor)

    monitor.onSettingsChanged()

    constructor.assert_called_once()
    assert constructor.call_args.kwargs["platform_key"] == platform_key
    constructor.return_value.start.assert_called_once_with()
    assert _FakeEmbedded.instances == []


@pytest.mark.parametrize("platform_key", ["android_arm", "android_arm64"])
def test_android_keys_still_use_the_embedded_library(monkeypatch, platform_key):
    from lib import torrserver_linux

    monitor, _state = _embedded_monitor(monkeypatch)
    monkeypatch.setattr(service, "builtin_platform", lambda: platform_key)
    monkeypatch.setattr(torrserver_linux, "LinuxTorrServer",
                        MagicMock(side_effect=AssertionError("Linux backend")))

    monitor.onSettingsChanged()

    assert len(_FakeEmbedded.instances) == 1
    assert _FakeEmbedded.instances[0].calls == ["start"]


@pytest.mark.parametrize("platform_key", ["windows_x64", "windows_x86"])
def test_windows_keys_use_the_windows_backend(monkeypatch, platform_key):
    from lib import torrserver_linux, torrserver_windows

    monitor, _state = _embedded_monitor(monkeypatch)
    constructor = MagicMock(return_value=MagicMock(listen_ip="127.0.0.1"))
    monkeypatch.setattr(service, "builtin_platform", lambda: platform_key)
    monkeypatch.setattr(torrserver_windows, "WindowsTorrServer", constructor)
    monkeypatch.setattr(torrserver_linux, "LinuxTorrServer",
                        MagicMock(side_effect=AssertionError("Linux backend")))

    monitor.onSettingsChanged()
    monitor.onSettingsChanged()

    constructor.assert_called_once()
    assert constructor.call_args.kwargs["platform_key"] == platform_key
    assert constructor.call_args.kwargs["listen_ip"] == "127.0.0.1"
    constructor.return_value.start.assert_called_once_with()
    assert monitor._embedded is constructor.return_value
    assert _FakeEmbedded.instances == []


@pytest.mark.parametrize("platform_key", ["windows_arm64", "darwin_x64", "linux_arm", "bogus", None])
def test_keys_without_a_backend_never_reach_the_android_launcher(
    monkeypatch, caplog, platform_key
):
    from lib import torrserver_linux, torrserver_windows

    monkeypatch.setattr(torrserver_windows, "WindowsTorrServer",
                        MagicMock(side_effect=AssertionError("Windows backend")))

    monitor, _state = _embedded_monitor(monkeypatch)
    monkeypatch.setattr(service, "builtin_platform", lambda: platform_key)
    linux = MagicMock(side_effect=AssertionError("Linux backend"))
    monkeypatch.setattr(torrserver_linux, "LinuxTorrServer", linux)

    with caplog.at_level(logging.INFO):
        monitor.onSettingsChanged()
        monitor.onSettingsChanged()

    assert _FakeEmbedded.instances == []
    linux.assert_not_called()
    assert monitor._embedded is None
    records = [r for r in caplog.records if "no built-in backend" in r.getMessage()]
    assert len(records) == 1
    assert monitor._update_daemon_settings.call_count == 2


def test_run_migrates_before_first_run_dialog(monkeypatch):
    calls = []
    monkeypatch.setattr(service.kodi, "set_logger", lambda: calls.append("logger"))
    monkeypatch.setattr(
        service, "migrate_builtin_torrserver", lambda: calls.append("migrate")
    )
    monkeypatch.setattr(service, "handle_first_run", lambda: calls.append("first_run"))
    monkeypatch.setattr(
        service,
        "DaemonMonitor",
        lambda: types.SimpleNamespace(start=lambda: calls.append("start")),
    )

    service.run()

    assert calls == ["logger", "migrate", "first_run", "start"]


def test_start_runs_embedded_server_and_stops_after_abort(monkeypatch):
    monitor, _state = _embedded_monitor(monkeypatch)
    order = []
    monitor._update_daemon_settings = MagicMock(
        side_effect=lambda: order.append("sync") or True
    )

    def wait():
        order.append("wait")
        assert _FakeEmbedded.instances[0].calls == ["start"]

    monitor.waitForAbort = wait

    monitor.start()

    server = _FakeEmbedded.instances[0]
    assert server.port == 8090
    assert server.data_dir == service.os.path.join(service.kodi.ADDON_DATA, "torrserver")
    assert server.log_path == service.os.path.join(
        service.kodi.ADDON_DATA, "torrserver.log")
    assert server.calls == ["start", "stop"]
    assert order == ["sync", "wait"]


def test_start_attempts_a_failing_embedded_server_once(monkeypatch):
    # A failed start at boot (e.g. refused download) must not be retried
    # immediately: one attempt, one notification, one download.
    monitor, _state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False
    monitor.waitForAbort = MagicMock()

    monitor.start()

    assert len(_FakeEmbedded.instances) == 1
    monitor._update_daemon_settings.assert_called_once_with()


def test_readiness_timeout_keeps_started_server_for_stop(monkeypatch):
    # TSStart succeeded but /echo never answered: the server is ours and must
    # still be stopped on abort, and must not be started a second time.
    monitor, _state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False
    _FakeEmbedded.started_by_us_on_failure = True
    monitor.waitForAbort = MagicMock(side_effect=monitor.onSettingsChanged)

    monitor.start()

    assert len(_FakeEmbedded.instances) == 1
    assert _FakeEmbedded.instances[0].calls == ["start", "stop"]


def test_start_does_not_run_embedded_server_when_inactive(monkeypatch):
    monitor, _state = _embedded_monitor(monkeypatch, active=False, enabled=False)
    monitor.waitForAbort = MagicMock()

    monitor.start()

    assert _FakeEmbedded.instances == []
    monitor._update_daemon_settings.assert_called_once_with()
    monitor.waitForAbort.assert_called_once_with()


def test_unsupported_platform_logs_info_once(monkeypatch, caplog):
    monitor, _state = _embedded_monitor(
        monkeypatch, active=False, enabled=True, supported=False
    )

    with caplog.at_level(logging.INFO):
        monitor.onSettingsChanged()
        monitor.onSettingsChanged()

    records = [r for r in caplog.records if "Android arm/arm64" in r.getMessage()]
    assert len(records) == 1
    assert "Linux x86-64/arm64/armv7" in records[0].getMessage()
    assert "Windows x64/x86" in records[0].getMessage()
    assert records[0].levelno == logging.INFO
    assert _FakeEmbedded.instances == []
    assert monitor._update_daemon_settings.call_count == 2


def test_runtime_toggle_starts_and_stops_embedded_server(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch, active=False, enabled=False)

    monitor.onSettingsChanged()
    assert _FakeEmbedded.instances == []

    state.update(active=True, enabled=True)
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()
    assert len(_FakeEmbedded.instances) == 1
    assert _FakeEmbedded.instances[0].calls == ["start"]

    state.update(active=False, enabled=False)
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()
    assert _FakeEmbedded.instances[0].calls == ["start", "stop"]
    assert monitor._update_daemon_settings.call_count == 5


def test_port_change_restarts_embedded_server_on_new_port(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch, port=8090)
    monitor.onSettingsChanged()

    state["port"] = 9000
    monitor.onSettingsChanged()

    first, second = _FakeEmbedded.instances
    assert first.calls == ["start", "stop"]
    assert second.port == 9000
    assert second.calls == ["start"]


def test_embedded_server_listens_on_loopback_by_default(monkeypatch):
    monitor, _state = _embedded_monitor(monkeypatch)
    monitor.onSettingsChanged()

    assert [s.listen_ip for s in _FakeEmbedded.instances] == ["127.0.0.1"]


def test_embedded_server_listens_on_all_interfaces_when_lan_enabled(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch)
    state["lan"] = True
    monitor.onSettingsChanged()

    assert [s.listen_ip for s in _FakeEmbedded.instances] == ["0.0.0.0"]


def test_lan_toggle_restarts_embedded_server_with_new_listen_ip(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch)
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()

    state["lan"] = True
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()
    first, second = _FakeEmbedded.instances
    assert first.calls == ["start", "stop"]
    assert (second.listen_ip, second.port, second.calls) == ("0.0.0.0", 8090, ["start"])

    state["lan"] = False
    monitor.onSettingsChanged()
    second, third = _FakeEmbedded.instances[1:]
    assert second.calls == ["start", "stop"]
    assert (third.listen_ip, third.calls) == ("127.0.0.1", ["start"])


def test_lan_toggle_clears_failed_start_latch(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()
    assert len(_FakeEmbedded.instances) == 1

    state["lan"] = True
    monitor.onSettingsChanged()
    assert [s.listen_ip for s in _FakeEmbedded.instances] == ["127.0.0.1", "0.0.0.0"]


def test_embedded_start_failure_does_not_raise_and_sync_continues(monkeypatch):
    monitor, _state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False
    monitor.waitForAbort = MagicMock()

    monitor.start()
    monitor.onSettingsChanged()

    monitor.waitForAbort.assert_called_once_with()
    assert monitor._update_daemon_settings.call_count == 2


def test_failed_embedded_start_is_not_retried_on_unrelated_settings_changes(
    monkeypatch,
):
    monitor, _state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False

    for _ in range(4):
        monitor.onSettingsChanged()

    assert len(_FakeEmbedded.instances) == 1
    assert monitor._update_daemon_settings.call_count == 4


def test_failed_embedded_start_is_retried_after_port_change(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch, port=8090)
    _FakeEmbedded.start_result = False
    monitor.onSettingsChanged()

    state["port"] = 9000
    monitor.onSettingsChanged()
    monitor.onSettingsChanged()

    assert [s.port for s in _FakeEmbedded.instances] == [8090, 9000]


def test_failed_embedded_start_is_retried_after_toggle_off_and_on(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch)
    _FakeEmbedded.start_result = False
    monitor.onSettingsChanged()

    state.update(active=False, enabled=False)
    monitor.onSettingsChanged()
    state.update(active=True, enabled=True)
    monitor.onSettingsChanged()

    assert len(_FakeEmbedded.instances) == 2


def test_embedded_server_receives_abort_requested(monkeypatch):
    monitor, _state = _embedded_monitor(monkeypatch)
    captured = {}
    original = _FakeEmbedded.__init__

    def init(self, port, data_dir, log_path, **kwargs):
        captured.update(kwargs)
        original(self, port, data_dir, log_path, **kwargs)

    monkeypatch.setattr(_FakeEmbedded, "__init__", init)
    monitor.abortRequested = lambda: False

    monitor.onSettingsChanged()

    assert captured["abort_requested"] == monitor.abortRequested


def test_run_without_arguments_still_works(monkeypatch):
    calls = []
    monkeypatch.setattr(service.kodi, "set_logger", lambda: None)
    monkeypatch.setattr(service, "migrate_builtin_torrserver", lambda: None)
    monkeypatch.setattr(service, "handle_first_run", lambda: None)
    monkeypatch.setattr(
        service, "DaemonMonitor",
        lambda: types.SimpleNamespace(start=lambda: calls.append("start")))

    service.run()

    assert calls == ["start"]


def test_run_hands_the_early_server_to_the_monitor(monkeypatch):
    adopted = []
    early = object()
    monkeypatch.setattr(service.kodi, "set_logger", lambda: None)
    monkeypatch.setattr(service, "migrate_builtin_torrserver", lambda: None)
    monkeypatch.setattr(service, "handle_first_run", lambda: None)
    monkeypatch.setattr(
        service, "DaemonMonitor",
        lambda: types.SimpleNamespace(
            adopt_embedded=adopted.append, start=lambda: adopted.append("start")))

    service.run(early=early)

    assert adopted == [early, "start"]


def _adopted(monkeypatch):
    monitor, state = _embedded_monitor(monkeypatch)
    early = _FakeEmbedded(8090, "d", "l", listen_ip="127.0.0.1")
    early.started_by_us = True
    _FakeEmbedded.instances = []
    monitor.adopt_embedded(early)
    return monitor, state, early


def test_adopted_early_server_is_not_started_twice_and_stops_on_abort(monkeypatch):
    monitor, _state, early = _adopted(monkeypatch)
    monitor.waitForAbort = MagicMock()

    monitor.start()

    assert _FakeEmbedded.instances == []
    assert early.calls == ["stop"]


def test_adopted_early_server_restarts_on_port_change(monkeypatch):
    monitor, state, early = _adopted(monkeypatch)
    state["port"] = 9000

    monitor.onSettingsChanged()

    assert early.calls == ["stop"]
    assert [s.port for s in _FakeEmbedded.instances] == [9000]


def test_adopted_early_server_restarts_on_lan_change(monkeypatch):
    monitor, state, early = _adopted(monkeypatch)
    state["lan"] = True

    monitor.onSettingsChanged()

    assert early.calls == ["stop"]
    assert [s.listen_ip for s in _FakeEmbedded.instances] == ["0.0.0.0"]


def test_adopted_early_server_stops_when_builtin_is_toggled_off(monkeypatch):
    monitor, state, early = _adopted(monkeypatch)
    state["active"] = False

    monitor.onSettingsChanged()

    assert early.calls == ["stop"]
    assert _FakeEmbedded.instances == []
