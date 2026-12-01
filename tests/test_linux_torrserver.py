import hashlib
import logging
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import requests

import pytest

from test_builtin_settings import kodi, settings


@pytest.fixture
def backend(tmp_path, monkeypatch):
    from lib import torrserver_linux as linux

    addon = tmp_path / "addon"
    binary = addon / "resources/bin/linux_x64/TorrServer"
    binary.parent.mkdir(parents=True)
    payload = b"verified executable"
    binary.write_bytes(payload)
    monkeypatch.setattr(kodi, "ADDON_PATH", str(addon))
    monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {"linux_x64": {
        "sha256": hashlib.sha256(payload).hexdigest(),
        "url": "https://example.invalid/releases/v1/TorrServer-linux-amd64",
        "size": len(payload),
    }}})
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("unexpected network request"))
    python3 = tmp_path / "python3"
    python3.write_bytes(b"")
    monkeypatch.setattr(linux, "PYTHON3", str(python3))
    data = tmp_path / "data" / "torrserver"
    server = linux.LinuxTorrServer(5665, str(data), str(data.parent / "server.log"))
    monkeypatch.setattr(server, "_port_occupied", lambda: False)
    monkeypatch.setattr(server, "_echo_ok", lambda: True)
    return server, binary, linux


def test_linux_follows_the_single_builtin_toggle(monkeypatch):
    monkeypatch.setattr(settings, "get_platform_arch", lambda: "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    flags = {"builtin_torrserver_linux": True}  # hidden pilot toggle: ignored
    monkeypatch.setattr(settings, "get_boolean_setting", lambda key: flags.get(key, False))
    monkeypatch.setattr(settings, "get_setting", lambda key: {"service_host": "remote", "service_login": "user"}.get(key, ""))
    assert not settings.builtin_torrserver_active()
    assert (settings.get_service_host(), settings.get_username()) == ("remote", "user")
    flags["builtin_torrserver"] = True
    assert settings.builtin_torrserver_active()
    assert (settings.get_service_host(), settings.get_username(), settings.ssl_enabled()) == ("127.0.0.1", "", False)
    monkeypatch.setattr(settings.platform, "machine", lambda: "riscv64")
    assert not settings.builtin_torrserver_active()


def test_launch_verified_copy_on_loopback_and_stop_owned_child(backend, monkeypatch):
    server, _, linux = backend
    seen = []

    class Child:
        def poll(self):
            return None

        def terminate(self):
            seen.append("terminate")

        def wait(self, timeout):
            seen.append("wait")
            return 0

    def spawn(args, **kwargs):
        seen.append(args)
        assert Path(args[4]).read_bytes() == b"verified executable"
        assert args[5:] == ["--ip", "127.0.0.1", "--port", "5665", "--path", server.data_dir,
                           "--logpath", server.log_path]
        assert "TS_IP" not in kwargs["env"]
        return Child()

    monkeypatch.setenv("TS_IP", "0.0.0.0")
    monkeypatch.setattr(linux.subprocess, "Popen", spawn)
    assert server.start()
    assert server.started_by_us
    server.stop()
    server.stop()
    assert seen[1:] == ["terminate", "wait"]
    assert not server.started_by_us


def test_reuses_a_running_local_server_and_never_stops_it(backend, monkeypatch):
    # On by default, the built-in mode can meet a TorrServer the user already
    # runs locally on the same port: use it, like the Android launcher does.
    server, _, linux = backend
    monkeypatch.setattr(server, "_port_occupied", lambda: True)
    monkeypatch.setattr(kodi, "notification", lambda message: pytest.fail(message))
    monkeypatch.setattr(linux.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))

    assert server.start()
    assert not server.started_by_us
    server.stop()


def test_lan_listens_on_all_interfaces(backend, monkeypatch):
    server, _, linux = backend
    lan = linux.LinuxTorrServer(5665, server.data_dir, server.log_path, listen_ip="0.0.0.0")
    monkeypatch.setattr(lan, "_port_occupied", lambda: False)
    monkeypatch.setattr(lan, "_echo_ok", lambda: True)
    spawn = MagicMock()
    spawn.return_value.poll.return_value = None
    monkeypatch.setattr(linux.subprocess, "Popen", spawn)

    assert lan.start()
    argv = spawn.call_args.args[0]
    assert argv[argv.index("--ip") + 1] == "0.0.0.0"
    assert lan.listen_ip == "0.0.0.0"
    assert server.listen_ip == "127.0.0.1"  # loopback stays the default


@pytest.mark.parametrize("failure", ["tampered", "occupied"])
def test_rejects_bad_asset_or_occupied_port_without_spawning(backend, monkeypatch, failure):
    server, binary, linux = backend
    monkeypatch.setattr(kodi, "notification", lambda _message: None)
    monkeypatch.setattr(linux.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    if failure == "tampered":
        monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {"linux_x64": {"sha256": "a" * 64}}})
    else:  # occupied by something that is not TorrServer
        monkeypatch.setattr(server, "_port_occupied", lambda: True)
        monkeypatch.setattr(server, "_echo_ok", lambda: False)
    assert not server.start()
    assert not server.started_by_us
    server.stop()


def _network(monkeypatch, chunks):
    response = MagicMock()
    response.iter_content.return_value = chunks
    http = MagicMock()
    http.return_value.__enter__.return_value = response
    monkeypatch.setattr(requests, "get", http)
    return http, response


def test_generic_zip_downloads_pinned_binary_and_reuses_it_offline(backend, monkeypatch):
    server, bundled, linux = backend
    payload = bundled.read_bytes()
    bundled.unlink()
    http, response = _network(monkeypatch, [payload[:4], payload[4:]])
    child = MagicMock()
    child.poll.return_value = None
    spawn = MagicMock(return_value=child)
    monkeypatch.setattr(linux.subprocess, "Popen", spawn)

    monkeypatch.setattr(kodi, "notification", lambda message: pytest.fail(message))
    assert server.start()
    server.stop()
    assert server.start()
    server.stop()
    assert spawn.call_count == 2
    installed = Path(spawn.call_args.args[0][4])
    assert installed.read_bytes() == payload
    assert installed.stat().st_mode & 0o777 == 0o700
    http.assert_called_once_with("https://example.invalid/releases/v1/TorrServer-linux-amd64",
                                 stream=True, timeout=(5, 5))
    response.raise_for_status.assert_called_once_with()
    assert list(installed.parent.iterdir()) == [installed]


@pytest.mark.parametrize("failure", ["bad_hash", "oversize", "aborted"])
def test_failed_download_does_not_replace_or_run_cached_file(backend, monkeypatch, failure):
    server, bundled, linux = backend
    payload = bundled.read_bytes()
    bundled.unlink()
    target = Path(server.data_dir) / "TorrServer"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"older version")
    notes = []
    monkeypatch.setattr(kodi, "notification", notes.append)
    abort = False
    monkeypatch.setattr(server, "_abort_requested", lambda: abort)

    def chunks():
        nonlocal abort
        if failure == "aborted":
            abort = True
        yield {"bad_hash": b"!" * len(payload), "oversize": payload + b"!",
               "aborted": payload}[failure]

    http, _ = _network(monkeypatch, chunks())
    monkeypatch.setattr(linux.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    assert not server.start()
    assert not server.started_by_us
    http.assert_called_once()
    assert target.read_bytes() == b"older version"
    assert list(target.parent.iterdir()) == [target]
    assert len(notes) == (0 if failure == "aborted" else 1)


def test_timeout_terminates_and_reaps_process(backend, monkeypatch):
    server, _, linux = backend
    calls = []

    class Child:
        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")

        def wait(self, timeout):
            if len(calls) == 1:
                raise subprocess.TimeoutExpired("TorrServer", timeout)
            calls.append("wait")

        def kill(self):
            calls.append("kill")

    monkeypatch.setattr(kodi, "notification", lambda _message: None)
    monkeypatch.setattr(server, "_echo_ok", lambda: False)
    monkeypatch.setattr(linux.subprocess, "Popen", lambda *a, **k: Child())
    assert not server.start(timeout=0)
    assert calls == ["terminate", "kill", "wait"]
    assert not server.started_by_us


# ---- Linux ARM ----------------------------------------------------------

PAYLOADS = {"linux_x64": b"x64 executable", "linux_arm64": b"arm64 executable",
            "linux_armv7": b"armv7 executable"}


def _keyed(tmp_path, monkeypatch, key, bundled=True, python3=True):
    from lib import torrserver_linux as linux

    addon = tmp_path / "addon"
    for name, payload in PAYLOADS.items():
        if bundled:
            binary = addon / "resources/bin" / name / "TorrServer"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(payload)
    monkeypatch.setattr(kodi, "ADDON_PATH", str(addon))
    monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {
        name: {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload),
               "url": "https://example.invalid/" + name, "bundle_name": "TorrServer"}
        for name, payload in PAYLOADS.items()}})
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("unexpected network request"))
    monkeypatch.setattr(kodi, "notification", lambda message: pytest.fail(message))
    interpreter = tmp_path / ("python3" if python3 else "missing-python3")
    if python3:
        interpreter.write_bytes(b"")
    monkeypatch.setattr(linux, "PYTHON3", str(interpreter))
    data = tmp_path / "data" / "torrserver"
    server = linux.LinuxTorrServer(5665, str(data), str(data.parent / "server.log"),
                                   platform_key=key)
    monkeypatch.setattr(server, "_port_occupied", lambda: False)
    monkeypatch.setattr(server, "_echo_ok", lambda: True)
    spawn = MagicMock()
    spawn.return_value.poll.return_value = None
    monkeypatch.setattr(linux.subprocess, "Popen", spawn)
    return server, spawn, interpreter


def _flags(server):
    return ["--ip", "127.0.0.1", "--port", "5665", "--path", server.data_dir,
            "--logpath", server.log_path]


@pytest.mark.parametrize("key", ["linux_arm64", "linux_armv7", "linux_x64"])
def test_launches_the_bundled_binary_of_its_platform_key(tmp_path, monkeypatch, key):
    server, spawn, python3 = _keyed(tmp_path, monkeypatch, key)

    assert server.start()
    argv = spawn.call_args.args[0]
    assert argv[:2] == [str(python3), "-I"]
    assert argv[2].endswith("torrserver_linux_exec.py")
    assert Path(argv[4]).read_bytes() == PAYLOADS[key]
    assert argv[5:] == _flags(server)
    server.stop()
    spawn.return_value.terminate.assert_called_once_with()


def test_switching_platform_never_runs_the_other_cached_binary(tmp_path, monkeypatch):
    server, spawn, _ = _keyed(tmp_path, monkeypatch, "linux_arm64", bundled=False)
    cached = Path(server.data_dir) / "TorrServer"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(PAYLOADS["linux_x64"])  # left by a previous linux_x64 run
    http, _ = _network(monkeypatch, [PAYLOADS["linux_arm64"]])

    assert server.start()
    http.assert_called_once_with("https://example.invalid/linux_arm64",
                                 stream=True, timeout=(5, 5))
    assert Path(spawn.call_args.args[0][4]).read_bytes() == PAYLOADS["linux_arm64"]
    server.stop()


@pytest.mark.parametrize("key", ["linux_arm64", "linux_armv7"])
def test_without_system_python_launches_binary_directly_and_logs_once(
    tmp_path, monkeypatch, caplog, key
):
    server, spawn, _ = _keyed(tmp_path, monkeypatch, key, python3=False)
    from lib import torrserver_linux as linux
    monkeypatch.setattr(linux, "_direct_launch_logged", False)

    with caplog.at_level(logging.INFO):
        for _ in range(2):
            assert server.start()
            assert server.started_by_us
            server.stop()
            assert not server.started_by_us

    assert spawn.call_count == 2
    argv = spawn.call_args.args[0]
    assert Path(argv[0]).read_bytes() == PAYLOADS[key]
    assert argv[1:] == _flags(server)
    assert spawn.return_value.terminate.call_count == 2
    notes = [r for r in caplog.records if "python3" in r.getMessage()]
    assert len(notes) == 1
    assert notes[0].levelno == logging.INFO
    assert "directly" in notes[0].getMessage()


@pytest.mark.parametrize("busy", [False, True])
def test_port_probe_keeps_so_reuseaddr_on_linux(tmp_path, monkeypatch, busy):
    import socket
    from lib import torrserver_linux as linux

    options = []

    class Probe:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def setsockopt(self, *args):
            options.append(args)

        def bind(self, address):
            assert address == ("127.0.0.1", 5665)
            if busy:
                raise OSError("in use")

    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", -5, raising=False)
    monkeypatch.setattr(socket, "socket", lambda *a: Probe())
    server = linux.LinuxTorrServer(5665, str(tmp_path), str(tmp_path / "log"),
                                   platform_key="linux_arm64")

    assert server._port_occupied() is busy
    assert options == [(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)]
