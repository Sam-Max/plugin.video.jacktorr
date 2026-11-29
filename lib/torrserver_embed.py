"""Launcher for the embedded TorrServer shared library (Android).

Pure launcher: knows nothing about Kodi settings. The caller supplies the
port and paths.
"""
import ctypes
import hashlib
import json
import logging
import os
import shutil
import tempfile
import time

import requests

from lib import kodi
from lib.os_platform import get_platform_arch

LIB_NAME = "libtorrserver.so"

# Go c-shared libraries cannot be unloaded: keep one handle per path.
_LOADED = {}


def load_manifest(path=None):
    if path is None:
        path = os.path.join(kodi.ADDON_PATH, "resources", "torrserver_embed.json")
    with open(path, "r") as f:
        return json.load(f)


def internal_lib_dir():
    xbmcbin = kodi.translatePath("special://xbmcbin/")
    base = os.path.dirname(os.path.dirname(xbmcbin.rstrip("/\\")))
    return os.path.join(base, "jacktorr")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_library(path):
    lib = _LOADED.get(path)
    if lib is None:
        lib = ctypes.CDLL(path)
        lib.TSStart.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p]
        lib.TSStart.restype = ctypes.c_char_p
        if hasattr(lib, "TSStartAddr"):
            lib.TSStartAddr.argtypes = [
                ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
            lib.TSStartAddr.restype = ctypes.c_char_p
        lib.TSStop.argtypes = []
        lib.TSStop.restype = ctypes.c_char_p
        lib.TSIsRunning.argtypes = []
        lib.TSIsRunning.restype = ctypes.c_int
        _LOADED[path] = lib
    return lib


def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


class EmbeddedTorrServer(object):
    def __init__(self, port, data_dir, log_path, platform_key=None,
                 manifest=None, http=None, abort_requested=None,
                 download_deadline=300, listen_ip="127.0.0.1"):
        self.port = int(port)
        self.data_dir = data_dir
        self.log_path = log_path
        self.platform_key = platform_key or get_platform_arch()
        self.manifest = manifest
        self.http = http or requests
        self._abort_requested = abort_requested or (lambda: False)
        self.download_deadline = download_deadline
        self.listen_ip = listen_ip
        self.started_by_us = False
        self._lib = None

    # -- helpers -----------------------------------------------------------
    @property
    def _echo_url(self):
        return "http://127.0.0.1:%d/echo" % self.port

    def _echo_ok(self):
        try:
            return self.http.get(self._echo_url, timeout=2).status_code == 200
        except Exception:
            return False

    def _fail(self, reason):
        logging.error("Embedded TorrServer: %s", reason)
        kodi.notification("Built-in TorrServer: %s" % reason)
        return False

    def _download(self):
        """Download and verify the library. Returns a temp path or None."""
        try:
            manifest = self.manifest or load_manifest()
            entry = manifest["files"][self.platform_key]
            name, expected = entry["name"], (entry.get("sha256") or "").lower()
            url = manifest["base_url"] + name
        except Exception as e:
            self._fail("no manifest entry for %s (%s)" % (self.platform_key, e))
            return None
        if not expected:
            self._fail("no pinned SHA256 for %s, refusing download" % self.platform_key)
            return None

        tmp_dir = os.path.dirname(os.path.abspath(self.data_dir.rstrip("/\\")))
        tmp_path = None
        try:
            if not os.path.isdir(tmp_dir):
                os.makedirs(tmp_dir)
            fd, tmp_path = tempfile.mkstemp(prefix="libtorrserver.", suffix=".tmp", dir=tmp_dir)
            with os.fdopen(fd, "wb") as out:
                response = self.http.get(url, stream=True, timeout=30)
                if response.status_code != 200:
                    raise IOError("HTTP %s" % response.status_code)
                deadline = time.time() + self.download_deadline
                for chunk in response.iter_content(chunk_size=1024 * 256):
                    if self._abort_requested():
                        raise IOError("aborted")
                    if time.time() > deadline:
                        raise IOError(
                            "download exceeded %ss" % self.download_deadline)
                    out.write(chunk)
            actual = _sha256(tmp_path)
            if actual != expected:
                raise ValueError("SHA256 mismatch (expected %s, got %s)" % (expected, actual))
            return tmp_path
        except Exception as e:
            if tmp_path and os.path.exists(tmp_path):
                os.remove(tmp_path)
            if self._abort_requested():
                logging.info("Embedded TorrServer: download aborted")
            else:
                self._fail("download failed: %s" % e)
            return None

    def _install(self, source, move=False):
        dest_dir = internal_lib_dir()
        dest = os.path.join(dest_dir, LIB_NAME)
        try:
            if os.path.exists(dest) and _sha256(dest) == _sha256(source):
                logging.debug("Embedded TorrServer: library up to date at %s", dest)
                return dest
            os.makedirs(dest_dir, exist_ok=True)
            tmp = dest + ".tmp"
            shutil.copyfile(source, tmp)
            os.chmod(tmp, 0o755)
            os.replace(tmp, dest)
            return dest
        except Exception as e:
            self._fail("cannot install library: %s" % e)
            return None

    def _cached_installed(self):
        """Internal copy when it matches the pinned SHA256, else None."""
        try:
            entry = (self.manifest or load_manifest())["files"][self.platform_key]
            expected = (entry.get("sha256") or "").lower()
            dest = os.path.join(internal_lib_dir(), LIB_NAME)
            if expected and os.path.isfile(dest) and _sha256(dest) == expected:
                logging.debug("Embedded TorrServer: using verified copy %s", dest)
                return dest
        except Exception:
            pass
        return None

    # -- public API --------------------------------------------------------
    def start(self, timeout=30):
        if self._echo_ok():
            logging.info("Embedded TorrServer: reusing server on port %d", self.port)
            self.started_by_us = False
            return True

        bundled = os.path.join(kodi.ADDON_PATH, "resources", "bin", self.platform_key, LIB_NAME)
        downloaded = None
        cached = self._cached_installed()
        if os.path.isfile(bundled):
            source = bundled
        elif cached:
            source = cached
        else:
            downloaded = self._download()
            if downloaded is None:
                return False
            source = downloaded
        try:
            installed = self._install(source)
        finally:
            if downloaded and os.path.exists(downloaded):
                os.remove(downloaded)
        if installed is None:
            return False

        try:
            lib = _load_library(installed)
            if not os.path.isdir(self.data_dir):
                os.makedirs(self.data_dir)
            data_dir, log_path = self.data_dir.encode(), self.log_path.encode()
            if hasattr(lib, "TSStartAddr"):
                error = _text(lib.TSStartAddr(
                    self.port, data_dir, log_path, self.listen_ip.encode()))
            elif self.listen_ip == "127.0.0.1":
                # Older library: TSStart already binds to loopback.
                error = _text(lib.TSStart(self.port, data_dir, log_path))
            else:
                return self._fail(
                    "library too old to listen on %s" % self.listen_ip)
        except Exception as e:
            return self._fail("cannot start library: %s" % e)
        if error:
            return self._fail("TSStart failed: %s" % error)
        self._lib = lib
        # The library server is ours from here on, even if it never becomes
        # ready, so stop() can still shut it down.
        self.started_by_us = True

        deadline = time.time() + timeout
        while True:
            if self._abort_requested():
                logging.info("Embedded TorrServer: start aborted")
                return False
            if self._echo_ok():
                logging.info("Embedded TorrServer started on port %d", self.port)
                return True
            if time.time() >= deadline:
                break
            time.sleep(0.25)
        return self._fail("server did not become ready within %ss" % timeout)

    def stop(self):
        if not self.started_by_us or self._lib is None:
            return
        try:
            error = _text(self._lib.TSStop())
            if error:
                logging.error("Embedded TorrServer: TSStop failed: %s", error)
        except Exception:
            logging.exception("Embedded TorrServer: TSStop raised")
        self.started_by_us = False

    def is_running(self):
        if self._lib is not None:
            try:
                return bool(self._lib.TSIsRunning())
            except Exception:
                return False
        return self._echo_ok()
