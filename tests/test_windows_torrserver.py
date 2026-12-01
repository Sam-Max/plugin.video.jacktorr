import hashlib
import logging
import socket
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from test_builtin_settings import kodi

PAYLOADS = {"windows_x64": b"amd64 exe", "windows_x86": b"386 exe"}
CREATE_NO_WINDOW = 0x08000000


def _windows(tmp_path, monkeypatch, key="windows_x64", bundled=True, job=True):
    from lib import torrserver_linux as linux
    from lib import torrserver_windows as windows

    addon = tmp_path / "addon"
    if bundled:
        for name, payload in PAYLOADS.items():
            exe = addon / "resources/bin" / name / "TorrServer.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(payload)
    monkeypatch.setattr(kodi, "ADDON_PATH", str(addon))
    # The Windows backend shares the Linux install steps (bundled, verified
    # cache, pinned download), so the manifest is read through that module.
    monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {
        name: {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
               "url": "https://example.invalid/" + name, "bundle_name": "TorrServer.exe"}
        for name, payload in PAYLOADS.items()}})
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("unexpected network request"))
    monkeypatch.setattr(kodi, "notification", lambda message: pytest.fail(message))
    monkeypatch.setattr(linux.os, "chmod", lambda *a, **k: pytest.fail("chmod on Windows"))
    jobs = []
    if job:
        monkeypatch.setattr(windows, "_kill_on_close_job",
                            lambda process: jobs.append(("create", process)) or "job-handle")
        monkeypatch.setattr(windows, "_close_handle", lambda handle: jobs.append(("close", handle)))
    data = tmp_path / "data" / "torrserver"
    server = windows.WindowsTorrServer(5665, str(data), str(data.parent / "server.log"),
                                       platform_key=key)
    monkeypatch.setattr(server, "_port_occupied", lambda: False)
    monkeypatch.setattr(server, "_echo_ok", lambda: True)
    spawn = MagicMock()
    spawn.return_value.poll.return_value = None
    monkeypatch.setattr(subprocess, "Popen", spawn)
    return server, spawn, jobs, windows


def _flags(server, ip="127.0.0.1"):
    return ["--ip", ip, "--port", "5665", "--path", server.data_dir, "--logpath", server.log_path]


@pytest.mark.parametrize("key", ["windows_x64", "windows_x86"])
def test_launches_exe_directly_without_console_and_kills_it_with_kodi(
    tmp_path, monkeypatch, key
):
    server, spawn, jobs, _ = _windows(tmp_path, monkeypatch, key)
    monkeypatch.setenv("TS_PORT", "1")

    assert server.start()
    assert server.started_by_us
    argv = spawn.call_args.args[0]
    exe = Path(argv[0])
    assert exe == Path(server.data_dir) / "TorrServer.exe"
    assert exe.read_bytes() == PAYLOADS[key]
    assert argv[1:] == _flags(server)
    options = spawn.call_args.kwargs
    assert options["creationflags"] == CREATE_NO_WINDOW
    assert options["cwd"] == server.data_dir
    assert (options["stdin"], options["stdout"], options["stderr"]) == (subprocess.DEVNULL,) * 3
    assert "TS_PORT" not in options["env"]
    assert jobs == [("create", spawn.return_value)]

    server.stop()
    child = spawn.return_value
    child.terminate.assert_called_once_with()
    child.wait.assert_called_once_with(timeout=5)
    assert jobs[1:] == [("close", "job-handle")]
    assert not server.started_by_us
    server.stop()
    assert len(jobs) == 2


def test_lan_listens_on_all_interfaces(tmp_path, monkeypatch):
    from lib import torrserver_windows as windows

    _server, spawn, _, _ = _windows(tmp_path, monkeypatch)
    lan = windows.WindowsTorrServer(5665, str(tmp_path / "lan"), str(tmp_path / "lan.log"),
                                    listen_ip="0.0.0.0", platform_key="windows_x86")
    monkeypatch.setattr(lan, "_port_occupied", lambda: False)
    monkeypatch.setattr(lan, "_echo_ok", lambda: True)

    assert lan.start()
    assert spawn.call_args.args[0][1:] == _flags(lan, "0.0.0.0")
    lan.stop()


def test_stop_kills_a_child_that_ignores_terminate_and_closes_the_job(tmp_path, monkeypatch):
    server, spawn, jobs, _ = _windows(tmp_path, monkeypatch)
    child = spawn.return_value
    calls = []
    child.terminate.side_effect = lambda: calls.append("terminate")
    child.kill.side_effect = lambda: calls.append("kill")

    def wait(timeout):
        calls.append(("wait", timeout))
        if timeout == 5:
            raise subprocess.TimeoutExpired("TorrServer.exe", timeout)

    child.wait.side_effect = wait
    assert server.start()
    server.stop()

    assert calls == ["terminate", ("wait", 5), "kill", ("wait", 2)]
    assert jobs[-1] == ("close", "job-handle")
    assert not server.started_by_us


def test_job_object_failure_is_logged_once_and_the_server_still_runs(
    tmp_path, monkeypatch, caplog
):
    server, spawn, _, windows = _windows(tmp_path, monkeypatch, job=False)
    monkeypatch.setattr(windows, "_job_failure_logged", False)
    calls = []

    def fail(process):
        calls.append(process)
        raise OSError("CreateJobObjectW failed")

    monkeypatch.setattr(windows, "_kill_on_close_job", fail)
    monkeypatch.setattr(windows, "_close_handle", lambda handle: pytest.fail("closed %r" % handle))

    with caplog.at_level(logging.INFO):
        for _ in range(2):
            assert server.start()
            assert server.started_by_us
            server.stop()
            assert not server.started_by_us

    assert calls == [spawn.return_value] * 2
    assert spawn.return_value.terminate.call_count == 2
    notes = [r for r in caplog.records if "Job Object" in r.getMessage()]
    assert len(notes) == 1
    assert notes[0].levelno == logging.WARNING
    assert "CreateJobObjectW failed" in notes[0].getMessage()


def test_job_object_code_never_touches_windll_off_windows(tmp_path, monkeypatch, caplog):
    # The real helper runs here (Linux CI): it must fail cleanly, not crash.
    server, _, _, windows = _windows(tmp_path, monkeypatch, job=False)
    monkeypatch.setattr(windows, "_job_failure_logged", False)
    monkeypatch.setattr(windows.os, "name", "posix")

    with caplog.at_level(logging.INFO):
        assert server.start()
    server.stop()
    assert len([r for r in caplog.records if "Job Object" in r.getMessage()]) == 1


class _Probe:
    def __init__(self, sockets, busy):
        self.options = []
        self.busy = busy
        sockets.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def setsockopt(self, level, option, value):
        self.options.append((level, option, value))

    def bind(self, address):
        assert address == ("127.0.0.1", 5665)
        if self.busy:
            raise OSError("in use")


@pytest.mark.parametrize("busy", [False, True])
def test_port_probe_uses_exclusive_address_use_on_windows(tmp_path, monkeypatch, busy):
    from lib import torrserver_windows as windows

    sockets = []
    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", -5, raising=False)
    monkeypatch.setattr(socket, "socket", lambda *a: _Probe(sockets, busy))
    server = windows.WindowsTorrServer(5665, str(tmp_path), str(tmp_path / "log"),
                                       platform_key="windows_x64")

    assert server._port_occupied() is busy
    assert sockets[0].options == [(socket.SOL_SOCKET, -5, 1)]


def test_reuses_a_running_local_server_and_never_stops_it(tmp_path, monkeypatch):
    server, spawn, jobs, _ = _windows(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_port_occupied", lambda: True)

    assert server.start()
    assert not server.started_by_us
    server.stop()
    spawn.assert_not_called()
    assert jobs == []


@pytest.mark.parametrize("bundled", [True, False])
def test_verified_cached_exe_is_reused_without_rewriting(tmp_path, monkeypatch, bundled):
    from lib import torrserver_linux as linux

    server, spawn, _, _ = _windows(tmp_path, monkeypatch, "windows_x86", bundled=bundled)
    cached = Path(server.data_dir) / "TorrServer.exe"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(PAYLOADS["windows_x86"])  # in use by a running server
    monkeypatch.setattr(linux.os, "replace", lambda *a: pytest.fail("replaced a locked exe"))
    monkeypatch.setattr(linux.tempfile, "mkstemp", lambda *a, **k: pytest.fail("rewrote it"))

    assert server.start()
    assert spawn.call_args.args[0][0] == str(cached)
    assert cached.read_bytes() == PAYLOADS["windows_x86"]
    assert list(cached.parent.iterdir()) == [cached]
    server.stop()


def test_generic_zip_downloads_pinned_exe(tmp_path, monkeypatch):
    server, spawn, _, _ = _windows(tmp_path, monkeypatch, "windows_x64", bundled=False)
    response = MagicMock()
    response.iter_content.return_value = [PAYLOADS["windows_x64"]]
    http = MagicMock()
    http.return_value.__enter__.return_value = response
    monkeypatch.setattr(requests, "get", http)

    assert server.start()
    http.assert_called_once_with("https://example.invalid/windows_x64",
                                 stream=True, timeout=(5, 5))
    exe = Path(spawn.call_args.args[0][0])
    assert exe.name == "TorrServer.exe"
    assert exe.read_bytes() == PAYLOADS["windows_x64"]
    server.stop()


def test_locked_mismatched_exe_is_not_replaced_or_started(tmp_path, monkeypatch, caplog):
    from lib import torrserver_linux as linux

    server, spawn, jobs, _ = _windows(tmp_path, monkeypatch, "windows_x64")
    cached = Path(server.data_dir) / "TorrServer.exe"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(PAYLOADS["windows_x86"])  # other platform, still running

    def locked(src, dst):
        raise PermissionError(32, "The process cannot access the file", dst)

    monkeypatch.setattr(linux.os, "replace", locked)
    notes = []
    monkeypatch.setattr(kodi, "notification", notes.append)

    with caplog.at_level(logging.ERROR):
        assert not server.start()
    assert not server.started_by_us
    spawn.assert_not_called()
    assert jobs == []
    assert cached.read_bytes() == PAYLOADS["windows_x86"]
    assert list(cached.parent.iterdir()) == [cached]
    assert len(notes) == 1 and "Windows TorrServer" in notes[0]
    assert any("Windows TorrServer" in r.getMessage() for r in caplog.records)
