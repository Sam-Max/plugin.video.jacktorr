"""Early start of the built-in TorrServer (S11): stdlib-only, before requests."""
import os
import subprocess
import sys
import textwrap
from unittest import mock
from unittest.mock import MagicMock

import pytest

from tests.test_torrserver_embed import (  # noqa: F401  (env is a fixture)
    BLOB, KEY, Lib, bundle, env, kodi, manifest, te)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_STUBS = textwrap.dedent("""
    import sys, types
    from unittest.mock import MagicMock
    sys.path.insert(0, %r)
    class Addon:
        def getAddonInfo(self, key):
            return {"name": "JackTorr", "id": "plugin.video.jacktorr", "path": ".",
                    "icon": "", "profile": sys.argv[1]}[key]
        def getLocalizedString(self, i): return str(i)
        def getSetting(self, s): return "0"
        def setSetting(self, s, v): pass
        def openSettings(self): pass
    def stub(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
    stub("xbmc", Monitor=type("Monitor", (), {}), executebuiltin=lambda c: None,
         LOGFATAL=50, LOGERROR=40, LOGWARNING=30, LOGINFO=20, LOGDEBUG=10, LOGNONE=0)
    stub("xbmcgui", Dialog=lambda: MagicMock())
    stub("xbmcaddon", Addon=Addon)
    stub("xbmcvfs", translatePath=lambda p: p)
""" % ROOT)


def _run_script(body, tmp_path):
    script = _STUBS + textwrap.dedent(body)
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True, text=True, cwd=str(tmp_path))
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_launcher_import_does_not_load_http_stacks(tmp_path):
    out = _run_script("""
        import lib.torrserver_embed
        print(sorted(m for m in ("requests", "urllib.request", "http.client")
                     if m in sys.modules))
    """, tmp_path)
    assert out.strip() == "[]"


def test_root_service_starts_early_before_importing_lib_service(tmp_path):
    out = _run_script("""
        import runpy
        import lib.torrserver_embed as te
        seen = {}
        def early_start():
            seen["lib.service"] = "lib.service" in sys.modules
            seen["requests"] = "requests" in sys.modules
            fake = types.ModuleType("lib.service")
            fake.run = lambda early=None: seen.update(run_early=early)
            sys.modules["lib.service"] = fake
            return "EARLY"
        te.early_start = early_start
        runpy.run_path(%r, run_name="__main__")
        print(seen)
    """ % os.path.join(ROOT, "service.py"), tmp_path)
    assert eval(out) == {
        "lib.service": False, "requests": False, "run_early": "EARLY"}


@pytest.fixture
def early(env, monkeypatch):
    state = {"active": True, "lan": False, "calls": []}
    monkeypatch.setattr(te, "builtin_torrserver_active", lambda: state["active"])
    monkeypatch.setattr(te, "builtin_torrserver_lan_enabled", lambda: state["lan"])
    monkeypatch.setattr(te, "get_port", lambda: 8090)
    monkeypatch.setattr(
        te, "migrate_builtin_torrserver", lambda: state["calls"].append("migrate"))
    monkeypatch.setattr(kodi, "set_logger", lambda: None)
    monkeypatch.setattr(kodi, "ADDON_DATA", str(env.data.parent))
    monkeypatch.setattr(te, "load_manifest", lambda path=None: manifest())
    monkeypatch.setattr(te, "get_platform_arch", lambda: KEY)
    monkeypatch.setattr(
        te, "socket_echo_ok", lambda port, timeout=1.0: env.http.echo is True)
    monkeypatch.setattr(te.xbmc, "Monitor", lambda: types_monitor, raising=False)
    # Any use of requests (download or HTTP probe) would hit this mock.
    requests = MagicMock()
    monkeypatch.setitem(sys.modules, "requests", requests)
    env.requests = requests
    env.state = state
    return env


class _Mon:
    abortRequested = staticmethod(lambda: False)


types_monitor = _Mon()


def test_early_start_runs_bundled_library_and_owns_the_server(early):
    bundle(early)

    server = te.early_start()

    assert server.started_by_us is True
    assert (server.port, server.listen_ip) == (8090, "127.0.0.1")
    assert server.data_dir == str(early.data)
    assert server.log_path == str(early.data.parent / "torrserver.log")
    assert early.state["calls"] == ["migrate"]
    assert early.holder["lib"].calls == [
        ("start_addr", 8090, str(early.data).encode(),
         early.log.encode(), b"127.0.0.1")]
    assert early.requests.mock_calls == []
    assert early.notes == []


def test_early_start_listens_on_all_interfaces_with_lan(early):
    bundle(early)
    early.state["lan"] = True

    server = te.early_start()

    assert server.listen_ip == "0.0.0.0"
    assert early.holder["lib"].calls[0][-1] == b"0.0.0.0"


def test_early_start_reuses_a_foreign_server(early):
    bundle(early)
    early.http.echo = True

    server = te.early_start()

    assert server.started_by_us is False
    assert server.port == 8090
    assert early.cdll_calls == []
    assert early.notes == []


def test_early_start_returns_none_without_download_or_notification(early):
    # No bundled library and no cached copy: leave it to the normal path.
    assert te.early_start() is None
    assert early.cdll_calls == []
    assert early.notes == []
    assert early.http.downloads == []
    assert early.requests.mock_calls == []


def test_early_start_uses_verified_cached_copy(early):
    bundle(early)
    assert te.early_start().started_by_us is True
    early.holder["lib"] = Lib(early.http)
    early.http.echo = False
    for path in (early.addon / "resources" / "bin" / KEY / "libtorrserver.so",):
        path.unlink()

    server = te.early_start()

    assert server.started_by_us is True
    assert early.notes == []
    assert early.requests.mock_calls == []


def test_early_start_does_nothing_when_builtin_inactive(early):
    bundle(early)
    early.state["active"] = False

    assert te.early_start() is None
    assert early.state["calls"] == ["migrate"]
    assert early.cdll_calls == []


def test_early_start_migrates_before_deciding(early):
    order = []
    early.state["calls"] = order
    early.state["active"] = False
    real = te.builtin_torrserver_active
    te.builtin_torrserver_active = lambda: order.append("active") or False
    try:
        te.early_start()
    finally:
        te.builtin_torrserver_active = real
    assert order == ["migrate", "active"]


def test_early_start_tsstart_error_returns_none_and_only_logs(early, caplog):
    bundle(early)
    early.holder["lib"] = Lib(early.http, start_result=b"boom")

    assert te.early_start() is None
    assert early.notes == []
    assert "boom" in caplog.text


def test_early_start_never_raises(early):
    bundle(early)
    early.holder["lib"] = None  # CDLL returns None -> AttributeError inside

    assert te.early_start() is None
    assert early.notes == []


def test_early_start_keeps_server_that_missed_readiness(early):
    bundle(early)
    early.holder["lib"] = Lib(early.http, ready=False)
    clock = iter(range(0, 10000, 10))
    with mock.patch.object(te.time, "time", lambda: next(clock)):
        server = te.early_start()

    assert server is not None and server.started_by_us is True
    assert early.notes == []
    server.stop()
    assert early.holder["lib"].calls[-1] == ("stop",)


def test_socket_echo_probe_speaks_raw_http(monkeypatch):
    import socket
    import threading
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    seen = {}

    def serve(reply):
        conn, _ = listener.accept()
        seen["request"] = conn.recv(1024)
        conn.sendall(reply)
        conn.close()

    thread = threading.Thread(target=serve, args=(b"HTTP/1.0 200 OK\r\n\r\nMatriX",))
    thread.start()
    assert te.socket_echo_ok(port) is True
    thread.join()
    assert seen["request"].startswith(b"GET /echo HTTP/1.")

    thread = threading.Thread(target=serve, args=(b"HTTP/1.0 404 Not Found\r\n\r\n",))
    thread.start()
    assert te.socket_echo_ok(port) is False
    thread.join()
    listener.close()
    assert te.socket_echo_ok(port) is False


def test_launcher_quiet_mode_suppresses_notification(env):
    s = env.make(quiet=True)
    assert s.start(allow_download=False) is False
    assert env.notes == []
    assert env.http.downloads == []
