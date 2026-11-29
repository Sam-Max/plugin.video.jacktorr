import hashlib
import subprocess
from pathlib import Path

import pytest

from test_builtin_settings import kodi, settings


@pytest.fixture
def backend(tmp_path, monkeypatch):
    from lib import torrserver_linux as linux

    addon = tmp_path / "addon"
    binary = addon / "resources/bin/linux_x64/TorrServer"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"verified executable")
    monkeypatch.setattr(kodi, "ADDON_PATH", str(addon))
    monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {"linux_x64": {
        "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    }}})
    data = tmp_path / "data" / "torrserver"
    server = linux.LinuxTorrServer(5665, str(data), str(data.parent / "server.log"))
    monkeypatch.setattr(server, "_port_occupied", lambda: False)
    monkeypatch.setattr(server, "_echo_ok", lambda: True)
    return server, binary, linux


def test_linux_is_explicit_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "get_platform_arch", lambda: "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    flags = {"builtin_torrserver": True}
    monkeypatch.setattr(settings, "get_boolean_setting", lambda key: flags.get(key, False))
    monkeypatch.setattr(settings, "get_setting", lambda key: {"service_host": "remote", "service_login": "user"}.get(key, ""))
    assert not settings.builtin_torrserver_active()
    assert (settings.get_service_host(), settings.get_username()) == ("remote", "user")
    flags["builtin_torrserver_linux"] = True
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


@pytest.mark.parametrize("failure", ["tampered", "occupied"])
def test_rejects_bad_asset_or_occupied_port_without_spawning(backend, monkeypatch, failure):
    server, binary, linux = backend
    monkeypatch.setattr(kodi, "notification", lambda _message: None)
    monkeypatch.setattr(linux.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    if failure == "tampered":
        monkeypatch.setattr(linux, "load_manifest", lambda: {"files": {"linux_x64": {"sha256": "a" * 64}}})
    else:
        monkeypatch.setattr(server, "_port_occupied", lambda: True)
    assert not server.start()
    assert not server.started_by_us
    server.stop()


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
