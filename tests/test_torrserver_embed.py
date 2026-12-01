import hashlib
import json
import os
import sys
import types
from unittest import mock
from unittest.mock import MagicMock

import pytest


class _Addon:
    def getAddonInfo(self, key):
        return {"name": "JackTorr", "id": "plugin.video.jacktorr", "path": ".",
                "icon": "", "profile": ""}[key]

    def getLocalizedString(self, string_id):
        return str(string_id)

    def getSetting(self, _setting):
        return "0"

    def setSetting(self, _setting, _value):
        return None

    def openSettings(self):
        return None


def _stub(name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules.setdefault(name, module)


_stub("xbmc", Monitor=type("Monitor", (), {}), executebuiltin=lambda _c: None,
      LOGFATAL=50, LOGERROR=40, LOGWARNING=30, LOGINFO=20, LOGDEBUG=10, LOGNONE=0)
_stub("xbmcgui", Dialog=lambda: MagicMock())
_stub("xbmcaddon", Addon=_Addon)
_stub("xbmcvfs", translatePath=lambda path: path)

from lib import kodi  # noqa: E402
from lib import torrserver_embed as te  # noqa: E402


class FakeResponse:
    def __init__(self, status=200, body=b""):
        self.status_code = status
        self.body = body

    def iter_content(self, chunk_size=1):
        yield self.body


class FakeHttp:
    """Fake requests: /echo answers per `echo`, other URLs serve `files`."""

    def __init__(self, echo=False, files=None):
        self.echo = echo
        self.files = files or {}
        self.downloads = []

    def get(self, url, **kwargs):
        if url.endswith("/echo"):
            if self.echo is True or (callable(self.echo) and self.echo()):
                return FakeResponse(200)
            raise OSError("connection refused")
        self.downloads.append(url)
        if url in self.files:
            return FakeResponse(200, self.files[url])
        return FakeResponse(404)


class Lib:
    """Fake ctypes library; TSStart makes the fake server answer /echo."""

    def __init__(self, http=None, start_result=b"", ready=True, legacy=False):
        self.http = http
        self.start_result = start_result
        self.ready = ready
        self.calls = []
        # Lambdas accept the argtypes/restype attributes ctypes users set.
        self.TSStart = lambda *a: self._start(*a)
        if not legacy:
            self.TSStartAddr = lambda *a: self._start_addr(*a)
        self.TSStop = lambda: self._stop()
        self.TSIsRunning = lambda: 1

    def _start(self, *args):
        self.calls.append(("start",) + args)
        if self.http is not None and self.ready and not self.start_result:
            self.http.echo = True
        return self.start_result

    def _start_addr(self, *args):
        self.calls.append(("start_addr",) + args)
        if self.http is not None and self.ready and not self.start_result:
            self.http.echo = True
        return self.start_result

    def _stop(self):
        self.calls.append(("stop",))
        return b""


def sha(data):
    return hashlib.sha256(data).hexdigest()


BLOB = b"fake-shared-object"
KEY = "android_arm"
URL = "https://example.test/rel/lib-arm.so"


def manifest(digest=None):
    return {
        "version": "t",
        "base_url": "https://example.test/rel/",
        "files": {KEY: {"name": "lib-arm.so", "sha256": sha(BLOB) if digest is None else digest}},
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    addon = tmp_path / "addon"
    addon.mkdir()
    xbmcbin = tmp_path / "files" / "apk" / "assets"
    xbmcbin.mkdir(parents=True)
    notes = []
    cdll_calls = []
    holder = {}

    def fake_cdll(path):
        cdll_calls.append(path)
        return holder["lib"]

    monkeypatch.setattr(kodi, "ADDON_PATH", str(addon))
    monkeypatch.setattr(kodi, "translatePath", lambda p: str(xbmcbin) + "/")
    monkeypatch.setattr(kodi, "notification", lambda msg, *a, **k: notes.append(msg))
    monkeypatch.setattr(te.ctypes, "CDLL", fake_cdll)
    monkeypatch.setattr(te, "_LOADED", {})
    monkeypatch.setattr(te.time, "sleep", lambda _s: None)

    class Env:
        pass

    e = Env()
    e.addon, e.notes, e.cdll_calls, e.holder = addon, notes, cdll_calls, holder
    e.internal = tmp_path / "files" / "jacktorr" / "libtorrserver.so"
    e.data = tmp_path / "profile" / "torrserver"
    e.log = str(tmp_path / "profile" / "torrserver.log")
    e.tmp = tmp_path
    e.http = FakeHttp(files={URL: BLOB})
    e.holder["lib"] = Lib(e.http)

    def make(mf=None, http=None, **kwargs):
        return te.EmbeddedTorrServer(
            8090, str(e.data), e.log, platform_key=KEY,
            manifest=mf or manifest(), http=http or e.http, **kwargs)

    e.make = make
    return e


def bundle(env, data=BLOB):
    d = env.addon / "resources" / "bin" / KEY
    d.mkdir(parents=True)
    (d / "libtorrserver.so").write_bytes(data)


def test_internal_lib_dir_example(monkeypatch):
    monkeypatch.setattr(
        kodi, "translatePath",
        lambda p: "/data/user/0/org.xbmc.kodi/files/apk/assets/")
    assert te.internal_lib_dir() == "/data/user/0/org.xbmc.kodi/files/jacktorr"


def test_load_manifest_reads_shipped_file():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "torrserver_embed.json")
    m = te.load_manifest(path)
    assert m["version"].startswith("MatriX.")
    assert m["base_url"] == (
        "https://github.com/Sam-Max/torrserver-embed/releases/download/%s/" % m["version"])
    assert set(m["files"]) == {"android_arm", "android_arm64", "linux_x64",
                               "linux_arm64", "linux_armv7", "windows_x64", "windows_x86"}
    assert m["files"]["android_arm"]["name"] == "libtorrserver-android-arm.so"
    for entry in m["files"].values():
        assert len(entry["sha256"]) == 64
        int(entry["sha256"], 16)  # pinned, lowercase hex SHA256


def test_shipped_manifest_pins_official_linux_executables():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "torrserver_embed.json")
    files = te.load_manifest(path)["files"]
    official = "https://github.com/YouROK/TorrServer/releases/download/MatriX.152/"
    assert files["linux_x64"] == {
        "name": "TorrServer-linux-amd64", "bundle_name": "TorrServer",
        "url": official + "TorrServer-linux-amd64", "size": 63836320,
        "sha256": "0bb8209079ce8a4babe0ff07f3b92cea01bfe93c8741ecdc1b62d6e250e457bb"}
    assert files["linux_arm64"] == {
        "name": "TorrServer-linux-arm64", "bundle_name": "TorrServer",
        "url": official + "TorrServer-linux-arm64", "size": 61341856,
        "sha256": "4c4de4e0a3f3ecf7ad1efe233cf0287043e35381f1caa8a225dfa89a46c4b7d9"}
    assert files["linux_armv7"] == {
        "name": "TorrServer-linux-arm7", "bundle_name": "TorrServer",
        "url": official + "TorrServer-linux-arm7", "size": 62652576,
        "sha256": "f3260c6dd7cc11eb76bc8cbc36b6a89f76d4962d739332eeb1279a361de93165"}


def test_shipped_manifest_pins_official_windows_executables():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "torrserver_embed.json")
    files = te.load_manifest(path)["files"]
    official = "https://github.com/YouROK/TorrServer/releases/download/MatriX.152/"
    assert files["windows_x64"] == {
        "name": "TorrServer-windows-amd64.exe", "bundle_name": "TorrServer.exe",
        "url": official + "TorrServer-windows-amd64.exe", "size": 64239616,
        "sha256": "aaedd084184a25356f2c2b8aaaff411a3106f63919c8ff3203dd4b52a12b3d74"}
    assert files["windows_x86"] == {
        "name": "TorrServer-windows-386.exe", "bundle_name": "TorrServer.exe",
        "url": official + "TorrServer-windows-386.exe", "size": 62411264,
        "sha256": "c8b32410eed366c6e32d2c850c1e5c3e9c0ecc898845ac1d5036d262f91cea59"}


def test_load_manifest_default_path(env):
    (env.addon / "resources").mkdir()
    (env.addon / "resources" / "torrserver_embed.json").write_text(json.dumps({"version": "x"}))
    assert te.load_manifest() == {"version": "x"}


def test_reuses_running_server(env):
    env.http.echo = True
    bundle(env)
    s = env.make()
    assert s.start() is True
    assert s.started_by_us is False
    assert env.cdll_calls == []
    assert not env.internal.exists()
    s.stop()
    assert ("stop",) not in env.holder["lib"].calls


def test_bundled_preferred_over_download(env):
    bundle(env)
    s = env.make()
    assert s.start() is True
    assert env.http.downloads == []
    assert env.internal.read_bytes() == BLOB
    assert s.started_by_us is True
    assert env.cdll_calls == [str(env.internal)]


def test_download_verified_installed_and_started(env):
    s = env.make()
    assert s.start() is True
    assert env.http.downloads == [URL]
    assert env.internal.read_bytes() == BLOB
    assert os.access(str(env.internal), os.X_OK)
    assert env.holder["lib"].calls[0] == (
        "start_addr", 8090, str(env.data).encode(), env.log.encode(), b"127.0.0.1")
    assert env.data.is_dir()
    assert env.notes == []
    assert [p.name for p in env.tmp.glob("profile/*.tmp")] == []
    assert [p.name for p in env.tmp.glob("*.tmp")] == []


def test_sha_mismatch_refused(env):
    env.http.files[URL] = b"tampered"
    s = env.make()
    assert s.start() is False
    assert len(env.notes) == 1
    assert not env.internal.exists()
    assert env.cdll_calls == []
    assert list(env.tmp.glob("**/*.tmp")) == []


def test_download_failure_refused(env):
    env.http.files = {}
    assert env.make().start() is False
    assert len(env.notes) == 1
    assert env.cdll_calls == []
    assert list(env.tmp.glob("**/*.tmp")) == []


@pytest.mark.parametrize("mf", [
    manifest(""),
    {"version": "t", "base_url": "https://example.test/rel/", "files": {}},
])
def test_empty_hash_or_missing_entry_refused(env, mf):
    s = env.make(mf=mf)
    assert s.start() is False
    assert env.http.downloads == []
    assert len(env.notes) == 1
    assert env.cdll_calls == []
    assert not env.internal.exists()


def test_copy_skipped_when_hash_equal(env):
    bundle(env)
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(BLOB)
    os.utime(str(env.internal), (1, 1))
    assert env.make().start() is True
    assert os.stat(str(env.internal)).st_mtime == 1


def test_copy_replaced_when_hash_differs(env):
    bundle(env)
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(b"old")
    assert env.make().start() is True
    assert env.internal.read_bytes() == BLOB


def test_library_loaded_once_across_instances(env):
    bundle(env)
    assert env.make().start() is True
    env.http.echo = False
    assert env.make().start() is True
    assert len(env.cdll_calls) == 1


def test_tsstart_error_fails_with_notification(env):
    bundle(env)
    env.holder["lib"] = Lib(env.http, start_result=b"boom")
    s = env.make()
    assert s.start() is False
    assert s.started_by_us is False
    assert len(env.notes) == 1


def test_readiness_timeout(env):
    bundle(env)
    env.holder["lib"] = Lib(env.http, ready=False)
    clock = iter(range(0, 1000, 10))
    with mock.patch.object(te.time, "time", lambda: next(clock)):
        s = env.make()
        assert s.start(timeout=5) is False
    assert len(env.notes) == 1
    # TSStart succeeded, so the library server is ours even though it never
    # became ready: stop() must still shut it down.
    s.stop()
    assert env.holder["lib"].calls[-1] == ("stop",)


def test_stop_calls_tsstop_only_when_started_by_us(env):
    bundle(env)
    s = env.make()
    assert s.start() is True
    assert s.is_running() is True
    s.stop()
    assert env.holder["lib"].calls.count(("stop",)) == 1
    s.stop()
    assert env.holder["lib"].calls.count(("stop",)) == 1


def test_stop_never_raises(env):
    bundle(env)
    s = env.make()
    s.start()
    env.holder["lib"].TSStop = lambda: 1 / 0
    s.stop()


def test_is_running_probes_echo_when_not_loaded(env):
    s = env.make()
    assert s.is_running() is False
    env.http.echo = True
    assert s.is_running() is True


# ---- S8: abort, deadline, cached internal copy ---------------------------


def test_abort_during_readiness_returns_false_quietly_and_stop_works(env):
    bundle(env)
    env.holder["lib"] = Lib(env.http, ready=False)
    s = te.EmbeddedTorrServer(
        8090, str(env.data), env.log, platform_key=KEY, manifest=manifest(),
        http=env.http, abort_requested=lambda: True)
    assert s.start() is False
    assert env.notes == []
    assert s.started_by_us is True
    s.stop()
    assert env.holder["lib"].calls[-1] == ("stop",)


def test_abort_during_download_removes_temp_and_never_loads(env):
    class Chunks(FakeResponse):
        def iter_content(self, chunk_size=1):
            yield b"a"
            yield b"b"

    class Http(FakeHttp):
        def get(self, url, **kwargs):
            if url.endswith("/echo"):
                raise OSError("refused")
            self.downloads.append(url)
            return Chunks(200)

    aborted = iter([False, True, True, True])
    s = te.EmbeddedTorrServer(
        8090, str(env.data), env.log, platform_key=KEY, manifest=manifest(),
        http=Http(), abort_requested=lambda: next(aborted, True))
    assert s.start() is False
    assert env.cdll_calls == []
    assert list(env.tmp.glob("**/*.tmp")) == []
    assert not env.internal.exists()
    assert len(env.notes) <= 1


def test_download_deadline_exceeded_fails_with_one_notification(env):
    class Slow(FakeResponse):
        def iter_content(self, chunk_size=1):
            yield b"a"
            yield b"b"

    class Http(FakeHttp):
        def get(self, url, **kwargs):
            if url.endswith("/echo"):
                raise OSError("refused")
            return Slow(200)

    clock = iter(range(0, 10000, 100))
    with mock.patch.object(te.time, "time", lambda: next(clock)):
        s = te.EmbeddedTorrServer(
            8090, str(env.data), env.log, platform_key=KEY, manifest=manifest(),
            http=Http(), download_deadline=150)
        assert s.start() is False
    assert len(env.notes) == 1
    assert env.cdll_calls == []
    assert list(env.tmp.glob("**/*.tmp")) == []


def test_cached_internal_copy_matching_pin_skips_download(env):
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(BLOB)
    assert env.make().start() is True
    assert env.http.downloads == []
    assert env.cdll_calls == [str(env.internal)]
    assert env.notes == []


def test_cached_tampered_copy_is_redownloaded_and_replaced_before_load(env, monkeypatch):
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(b"tampered")
    seen = []
    orig = te.ctypes.CDLL

    def cdll(path):
        seen.append(open(path, "rb").read())
        return orig(path)

    monkeypatch.setattr(te.ctypes, "CDLL", cdll)
    assert env.make().start() is True
    assert env.http.downloads == [URL]
    assert seen == [BLOB]
    assert env.internal.read_bytes() == BLOB


def test_cached_copy_refused_when_pinned_hash_empty(env):
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(BLOB)
    s = env.make(mf=manifest(""))
    assert s.start() is False
    assert env.http.downloads == []
    assert env.cdll_calls == []
    assert len(env.notes) == 1


def test_listen_ip_is_passed_through_to_tsstartaddr(env):
    bundle(env)
    s = env.make(listen_ip="0.0.0.0")
    assert s.start() is True
    assert env.holder["lib"].calls[0] == (
        "start_addr", 8090, str(env.data).encode(), env.log.encode(), b"0.0.0.0")
    assert env.notes == []


def test_old_library_loopback_falls_back_to_tsstart(env):
    bundle(env)
    env.holder["lib"] = Lib(env.http, legacy=True)
    s = env.make()
    assert s.start() is True
    assert env.holder["lib"].calls[0] == (
        "start", 8090, str(env.data).encode(), env.log.encode())
    assert s.started_by_us is True
    assert env.notes == []


def test_old_library_refuses_lan_listen_ip(env):
    bundle(env)
    env.holder["lib"] = Lib(env.http, legacy=True)
    s = env.make(listen_ip="0.0.0.0")
    assert s.start() is False
    assert env.holder["lib"].calls == []
    assert s.started_by_us is False
    assert len(env.notes) == 1
    assert env.http.echo is False


# -- S10: hash only when the library changes ---------------------------------
@pytest.fixture
def hashes(monkeypatch):
    calls = []
    orig = te._sha256

    def counting(path):
        calls.append(path)
        return orig(path)

    monkeypatch.setattr(te, "_sha256", counting)
    return calls


def _stamp(env):
    return json.loads(open(str(env.internal) + ".stamp").read())


def _restart(env):
    env.http.echo = False
    env.holder["lib"] = Lib(env.http)
    te._LOADED.clear()
    env.cdll_calls[:] = []


def test_second_boot_with_bundled_library_hashes_nothing(env, hashes):
    bundle(env)
    assert env.make().start() is True
    stamp = _stamp(env)
    assert stamp["sha256"] == sha(BLOB)
    assert stamp["size"] == len(BLOB)
    assert stamp["mtime_ns"] == os.stat(str(env.internal)).st_mtime_ns
    bundled = str(env.addon / "resources" / "bin" / KEY / "libtorrserver.so")
    assert stamp["source"] == {
        "path": bundled, "size": len(BLOB),
        "mtime_ns": os.stat(bundled).st_mtime_ns}
    _restart(env)
    del hashes[:]
    assert env.make().start() is True
    assert hashes == []
    assert env.cdll_calls == [str(env.internal)]
    assert env.notes == []


def test_changed_bundled_library_is_rehashed_and_reinstalled(env, hashes, monkeypatch):
    bundle(env)
    assert env.make().start() is True
    new = b"new-shared-object-bytes"
    path = env.addon / "resources" / "bin" / KEY / "libtorrserver.so"
    path.write_bytes(new)
    os.utime(str(path), (12345, 12345))
    _restart(env)
    del hashes[:]
    seen = []
    orig = te.ctypes.CDLL
    monkeypatch.setattr(te.ctypes, "CDLL", lambda p: (seen.append(open(p, "rb").read()), orig(p))[1])
    assert env.make().start() is True
    assert hashes
    assert seen == [new]
    assert env.internal.read_bytes() == new
    stamp = _stamp(env)
    assert stamp["sha256"] == sha(new)
    assert stamp["source"]["mtime_ns"] == 12345 * 10 ** 9


def test_tampered_installed_copy_is_rehashed_and_replaced(env, hashes, monkeypatch):
    bundle(env)
    assert env.make().start() is True
    env.internal.write_bytes(b"tampered!!")  # size differs from the stamp
    _restart(env)
    del hashes[:]
    seen = []
    orig = te.ctypes.CDLL
    monkeypatch.setattr(te.ctypes, "CDLL", lambda p: (seen.append(open(p, "rb").read()), orig(p))[1])
    assert env.make().start() is True
    assert hashes
    assert seen == [BLOB]
    assert _stamp(env)["sha256"] == sha(BLOB)


def test_same_size_tamper_with_new_mtime_is_rehashed(env, hashes):
    bundle(env)
    assert env.make().start() is True
    env.internal.write_bytes(b"x" * len(BLOB))
    os.utime(str(env.internal), ns=(1, 1))
    _restart(env)
    del hashes[:]
    assert env.make().start() is True
    assert hashes
    assert env.internal.read_bytes() == BLOB


def test_corrupt_stamp_falls_back_to_hashing_and_is_rewritten(env, hashes):
    bundle(env)
    assert env.make().start() is True
    open(str(env.internal) + ".stamp", "w").write("{not json")
    _restart(env)
    del hashes[:]
    assert env.make().start() is True
    assert hashes
    assert _stamp(env)["sha256"] == sha(BLOB)
    assert env.notes == []


def test_cached_copy_with_matching_stamp_hashes_nothing(env, hashes):
    assert env.make().start() is True  # download installs + stamps
    assert env.http.downloads == [URL]
    _restart(env)
    del hashes[:]
    env.http.downloads[:] = []
    assert env.make().start() is True
    assert hashes == []
    assert env.http.downloads == []
    assert env.cdll_calls == [str(env.internal)]


def test_cached_copy_tampered_after_stamp_is_redownloaded(env, hashes, monkeypatch):
    assert env.make().start() is True
    env.internal.write_bytes(b"evil" * 3)
    _restart(env)
    del hashes[:]
    env.http.downloads[:] = []
    seen = []
    orig = te.ctypes.CDLL
    monkeypatch.setattr(te.ctypes, "CDLL", lambda p: (seen.append(open(p, "rb").read()), orig(p))[1])
    assert env.make().start() is True
    assert hashes
    assert env.http.downloads == [URL]
    assert seen == [BLOB]


def test_bundled_library_skips_cached_installed_check(env, hashes, monkeypatch):
    bundle(env)
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(BLOB)

    def boom(self):
        raise AssertionError("_cached_installed must not run with a bundled library")

    monkeypatch.setattr(te.EmbeddedTorrServer, "_cached_installed", boom)
    assert env.make().start() is True
    # Bundled hashed once; installed copy hashed once (no stamp yet); no third hash.
    assert len(hashes) == 2
    assert str(env.internal) in hashes


def test_copy_that_differs_from_verified_hash_is_never_stamped_or_loaded(env, monkeypatch):
    # The hash is taken before copying: a copy that does not match it (a
    # truncated copy or a swapped source) must be rejected, not stamped.
    bundle(env)

    def bad_copy(src, dst):
        with open(dst, "wb") as f:
            f.write(b"tampered during copy")

    monkeypatch.setattr(te.shutil, "copyfile", bad_copy)
    assert env.make().start() is False
    assert len(env.notes) == 1
    assert not env.internal.exists()
    assert not os.path.exists(str(env.internal) + ".stamp")
    assert not os.path.exists(str(env.internal) + ".tmp")
    assert env.cdll_calls == []


def test_swap_while_hashing_does_not_stamp_the_new_file(env, monkeypatch):
    # The stat recorded in the stamp must describe the bytes that were
    # hashed, so a file replaced mid-hash is not vouched for.
    env.internal.parent.mkdir(parents=True)
    env.internal.write_bytes(BLOB)
    orig = te._sha256

    def swapping(path):
        digest = orig(path)
        with open(path, "wb") as f:
            f.write(b"replaced while hashing, different size")
        return digest

    monkeypatch.setattr(te, "_sha256", swapping)
    assert te._installed_sha(str(env.internal)) == sha(BLOB)
    stamp = te._read_stamp(str(env.internal))
    assert not te._stamp_matches_dest(stamp, str(env.internal))
