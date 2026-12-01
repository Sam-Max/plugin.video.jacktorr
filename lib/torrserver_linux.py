"""Launch the pinned TorrServer executable on Linux (x86-64, arm64, armv7)."""
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import time

from lib import kodi
from lib.torrserver_embed import _sha256, load_manifest, socket_echo_ok

BINARY = "TorrServer"
PLATFORM_KEY = "linux_x64"
# System Python is intentional: sys.executable in Kodi is not Python.
PYTHON3 = "/usr/bin/python3"
LOOPBACK = "127.0.0.1"
DOWNLOAD_DEADLINE = 120
_direct_launch_logged = False


class LinuxTorrServer:
    def __init__(self, port, data_dir, log_path, abort_requested=None,
                 listen_ip=LOOPBACK, platform_key=PLATFORM_KEY):
        self.platform_key = platform_key
        # 0.0.0.0 with "Allow access from other devices (LAN)"; JackTorr
        # itself always talks to 127.0.0.1.
        self.listen_ip = listen_ip
        self.port = int(port)
        self.data_dir = data_dir
        self.log_path = log_path
        self._abort_requested = abort_requested or (lambda: False)
        self._process = None

    @property
    def started_by_us(self):
        return self._process is not None

    def _port_occupied(self):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((LOOPBACK, self.port))
            except OSError:
                return True
        return False

    def _echo_ok(self):
        return socket_echo_ok(self.port, timeout=0.5)

    def _download(self, entry, out):
        import requests

        size = entry["size"]
        received = 0
        deadline = time.monotonic() + DOWNLOAD_DEADLINE
        with requests.get(entry["url"], stream=True, timeout=(5, 5)) as response:
            response.raise_for_status()
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if self._abort_requested():
                    raise InterruptedError("Linux TorrServer download aborted")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Linux TorrServer download timed out")
                received += len(chunk)
                if received > size:
                    raise ValueError("Linux TorrServer download exceeds the pinned size")
                out.write(chunk)
        if received != size:
            raise ValueError("Linux TorrServer download does not match the pinned size")

    def _install(self):
        entry = load_manifest()["files"][self.platform_key]
        name = entry.get("bundle_name", BINARY)
        source = os.path.join(kodi.ADDON_PATH, "resources", "bin", self.platform_key, name)
        expected = entry["sha256"]
        if not expected:
            raise ValueError("no pinned SHA-256 for Linux TorrServer")
        # One cached copy for every key: it is only reused when it matches
        # this key's pinned SHA-256, so a platform switch never runs the
        # other platform's binary.
        target = os.path.join(self.data_dir, name)
        bundled = os.path.isfile(source)
        if not bundled and os.path.isfile(target) and _sha256(target) == expected:
            return target
        os.makedirs(self.data_dir, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".torrserver-", dir=self.data_dir)
        try:
            with os.fdopen(fd, "wb") as out:
                if bundled:
                    with open(source, "rb") as payload:
                        shutil.copyfileobj(payload, out)
                else:
                    self._download(entry, out)
            if self._abort_requested():
                raise InterruptedError("Linux TorrServer install aborted")
            if _sha256(temp) != expected:
                raise ValueError("Linux TorrServer failed SHA-256 verification")
            os.chmod(temp, 0o700)
            os.replace(temp, target)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return target

    def _argv(self, binary):
        global _direct_launch_logged
        argv = [binary, "--ip", self.listen_ip, "--port", str(self.port),
                "--path", self.data_dir, "--logpath", self.log_path]
        if os.path.isfile(PYTHON3):
            launcher = os.path.join(kodi.ADDON_PATH, "lib", "torrserver_linux_exec.py")
            return [PYTHON3, "-I", launcher, str(os.getpid())] + argv
        # LibreELEC/CoreELEC ship no system Python: run TorrServer directly.
        # It is still our child and stop() ends it, but it is not tied to
        # Kodi's death.
        if not _direct_launch_logged:
            _direct_launch_logged = True
            logging.info("Built-in Linux TorrServer: %s not found; launching "
                         "TorrServer directly, without the parent-death helper", PYTHON3)
        return argv

    def start(self, timeout=15):
        if self.started_by_us:
            return False
        failure = None
        try:
            if not 1 <= self.port <= 65535:
                raise ValueError("invalid TorrServer port")
            if self._abort_requested():
                return False
            if self._port_occupied():
                if self._echo_ok():
                    # Someone else's TorrServer: use it, never stop it.
                    logging.info("Built-in Linux TorrServer: reusing server on port %d", self.port)
                    return True
                raise OSError("port %d is already in use" % self.port)
            binary = self._install()
            if self._abort_requested():
                return False
            argv = self._argv(binary)
            env = {key: value for key, value in os.environ.items() if not key.startswith("TS_")}
            self._process = subprocess.Popen(
                argv, cwd=self.data_dir, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + timeout
            while not self._abort_requested():
                code = self._process.poll()
                if code is not None:
                    raise RuntimeError("Linux TorrServer exited during startup (%d)" % code)
                if self._echo_ok() and self._process.poll() is None:
                    logging.info("Built-in Linux TorrServer started on port %d", self.port)
                    return True
                if time.monotonic() >= deadline:
                    raise TimeoutError("Linux TorrServer readiness timed out")
                time.sleep(0.1)
        except Exception as exc:
            failure = exc
            logging.error("Built-in Linux TorrServer: %s", exc)
        self.stop()
        if failure is not None and not self._abort_requested():
            kodi.notification("Built-in Linux TorrServer: %s" % failure)
        return False

    def stop(self):
        process = self._process
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        except OSError:
            logging.exception("Unable to stop the Linux TorrServer child")
        except subprocess.TimeoutExpired:
            logging.error("Linux TorrServer did not exit after SIGKILL")
        else:
            self._process = None
