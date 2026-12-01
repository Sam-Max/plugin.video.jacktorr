import re
import sys
import types
from pathlib import Path
from xml.etree import ElementTree

import pytest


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


def _install_stubs():
    xbmc = types.ModuleType("xbmc")
    xbmc.Monitor = type("Monitor", (), {"__init__": lambda self: None})
    xbmc.executebuiltin = lambda _command: None
    xbmc.LOGINFO = 20
    xbmc.LOGERROR = 40
    xbmc.LOGWARNING = 30
    xbmc.LOGDEBUG = 10
    xbmc.LOGFATAL = 50
    xbmc.LOGNONE = 0
    xbmcgui = types.ModuleType("xbmcgui")
    xbmcaddon = types.ModuleType("xbmcaddon")
    xbmcaddon.Addon = _Addon
    xbmcvfs = types.ModuleType("xbmcvfs")
    xbmcvfs.translatePath = lambda path: path
    for name, module in (
        ("xbmc", xbmc),
        ("xbmcgui", xbmcgui),
        ("xbmcaddon", xbmcaddon),
        ("xbmcvfs", xbmcvfs),
    ):
        sys.modules.setdefault(name, module)


_install_stubs()

from lib import kodi, settings  # noqa: E402

ROOT = Path(__file__).parents[1]
SETTINGS_XML = ROOT / "resources" / "settings.xml"
LANGUAGE_DIR = ROOT / "resources" / "language"


@pytest.fixture
def store(monkeypatch):
    values = {}

    def get(key):
        return values.get(key, "")

    def set_(key, value):
        values[key] = value

    monkeypatch.setattr(kodi, "get_setting", get)
    monkeypatch.setattr(kodi, "set_setting", set_)
    monkeypatch.setattr(settings, "get_setting", get)
    return values


def _platform(monkeypatch, name):
    monkeypatch.setattr(settings, "get_platform_arch", lambda sep="_": name)


def _connection_category():
    root = ElementTree.parse(SETTINGS_XML).getroot()
    return next(c for c in root.findall("category") if c.get("label") == "30086")


# ---- settings.xml -------------------------------------------------------


def test_builtin_setting_is_first_and_defaults_to_true():
    first = _connection_category().findall("setting")[0]

    assert first.get("id") == "builtin_torrserver"
    assert first.get("type") == "bool"
    assert first.get("default") == "true"


def test_connection_fields_are_disabled_while_builtin_is_true():
    settings_ = _connection_category().findall("setting")
    ids = [s.get("id") for s in settings_]
    disabled = {"service_host", "ssl_connection", "service_login", "service_password"}

    for index, setting in enumerate(settings_):
        if setting.get("id") in disabled:
            offset = ids.index("builtin_torrserver") - index
            assert setting.get("enable") == "eq(%d,false)" % offset
    for kept in ("service_enabled", "service_port"):
        assert settings_[ids.index(kept)].get("enable") is None


def test_lan_setting_follows_builtin_and_defaults_to_false():
    settings_ = _connection_category().findall("setting")
    ids = [s.get("id") for s in settings_]
    lan = settings_[ids.index("builtin_torrserver") + 2]

    assert lan.get("id") == "builtin_torrserver_lan"
    assert lan.get("type") == "bool"
    assert lan.get("default") == "false"
    assert lan.get("enable") == "eq(-2,true)"


def test_one_builtin_toggle_and_platform_selector():
    settings_ = _connection_category().findall("setting")
    ids = [s.get("id") for s in settings_]
    selector = settings_[ids.index("builtin_torrserver") + 1]

    assert [i for i in ids if i.startswith("builtin_torrserver")] == [
        "builtin_torrserver", "builtin_torrserver_platform", "builtin_torrserver_lan"]
    assert selector.get("id") == "builtin_torrserver_platform"
    assert selector.get("type") == "select"
    assert selector.get("values") == (
        "Auto|android_arm|android_arm64|linux_x64|linux_arm64|linux_armv7"
        "|windows_x64|windows_x86")
    assert selector.get("default") == "Auto"
    assert selector.get("enable") == "eq(-1,true)"
    # The pilot's Linux toggle survives only hidden, for its one-time migration.
    root = ElementTree.parse(SETTINGS_XML).getroot()
    hidden = {s.get("id"): s for s in root.iter("setting")}
    assert hidden["builtin_torrserver_linux"].get("visible") == "false"
    assert hidden["builtin_torrserver_linux_migrated"].get("visible") == "false"


def test_builtin_labels_exist_in_every_language_file():
    labels = {
        s.get("id"): s.get("label") for s in _connection_category().findall("setting")
    }
    files = sorted(LANGUAGE_DIR.glob("*/strings.po"))
    en = (LANGUAGE_DIR / "resource.language.en_gb" / "strings.po").read_text(encoding="utf-8")

    for po in files:
        text = po.read_text(encoding="utf-8")
        for key in ("builtin_torrserver", "builtin_torrserver_platform"):
            assert 'msgctxt "#%s"' % labels[key] in text, (po, key)
        assert 'msgid "Use built-in TorrServer (Linux x86-64, experimental)"' not in text
    assert 'msgctxt "#%s"\nmsgid "Use built-in TorrServer"\n' % labels["builtin_torrserver"] in en
    assert 'msgctxt "#%s"\nmsgid "Built-in TorrServer platform"\n' % labels[
        "builtin_torrserver_platform"] in en


def test_lan_label_exists_in_every_language_file():
    label = next(
        s for s in _connection_category().findall("setting")
        if s.get("id") == "builtin_torrserver_lan"
    ).get("label")
    files = sorted(LANGUAGE_DIR.glob("*/strings.po"))

    assert len(files) == 6
    for po in files:
        assert 'msgctxt "#%s"' % label in po.read_text(encoding="utf-8"), po
    en = (LANGUAGE_DIR / "resource.language.en_gb" / "strings.po").read_text(
        encoding="utf-8"
    )
    assert re.search(
        r'msgctxt "#%s"\nmsgid "Allow access from other devices \(LAN\)"' % label, en
    )


@pytest.mark.parametrize("raw, expected", [("true", True), ("false", False), ("", False)])
def test_lan_enabled_reads_the_setting(monkeypatch, raw, expected):
    monkeypatch.setattr(kodi, "get_setting", lambda key: raw if key == "builtin_torrserver_lan" else "")
    assert settings.builtin_torrserver_lan_enabled() is expected


def test_migration_flag_is_hidden_and_defaults_false():
    root = ElementTree.parse(SETTINGS_XML).getroot()
    hidden = next(c for c in root.findall("category") if c.get("label") == "30089")
    flag = next(
        s for s in hidden.findall("setting") if s.get("id") == "builtin_torrserver_migrated"
    )

    assert flag.get("visible") == "false"
    assert flag.get("default") == "false"
    assert any(s.get("id") == "migrated" for s in hidden.findall("setting"))


def test_builtin_label_exists_in_every_language_file():
    label = next(
        s for s in _connection_category().findall("setting")
        if s.get("id") == "builtin_torrserver"
    ).get("label")
    files = sorted(LANGUAGE_DIR.glob("*/strings.po"))

    assert len(files) == 6
    for po in files:
        assert 'msgctxt "#%s"' % label in po.read_text(encoding="utf-8"), po
    en = (LANGUAGE_DIR / "resource.language.en_gb" / "strings.po").read_text(
        encoding="utf-8"
    )
    assert re.search(
        r'msgctxt "#%s"\nmsgid "Use built-in TorrServer"\n' % label, en
    )


# ---- platform / active --------------------------------------------------


@pytest.mark.parametrize(
    "platform_arch, supported",
    [
        ("android_arm", True),
        ("android_arm64", True),
        ("android_x86", False),
        ("linux_x64", True),
        ("darwin_x64", False),
        ("darwin_arm64", False),
    ],
)
def test_supported_platforms(monkeypatch, store, platform_arch, supported):
    _platform(monkeypatch, platform_arch)
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")

    assert settings.builtin_torrserver_supported() is supported


@pytest.mark.parametrize("enabled", ["true", "false"])
@pytest.mark.parametrize("platform_arch", ["android_arm", "android_arm64", "linux_x64"])
def test_active_requires_enabled_and_supported(monkeypatch, store, enabled, platform_arch):
    store["builtin_torrserver"] = enabled
    _platform(monkeypatch, platform_arch)
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")

    assert settings.builtin_torrserver_enabled() is (enabled == "true")
    assert settings.builtin_torrserver_active() is (enabled == "true")


@pytest.mark.parametrize(
    "choice, detected, machine, expected",
    [
        ("Auto", "android_arm64", "aarch64", "android_arm64"),
        ("", "linux_x64", "x86_64", "linux_x64"),  # older settings without the selector
        ("Auto", "linux_x64", "riscv64", None),  # 64-bit, but not x86-64
        ("Auto", "darwin_x64", "x86_64", None),
        ("android_arm", "android_arm64", "aarch64", "android_arm"),  # 32-bit Kodi on arm64
        ("linux_x64", "linux_x64", "riscv64", "linux_x64"),  # explicit choice wins
        ("bogus", "android_arm", "armv7l", "android_arm"),  # unknown value -> Auto
    ],
)
def test_platform_selector_overrides_detection(
    monkeypatch, store, choice, detected, machine, expected
):
    store.update({"builtin_torrserver": "true", "builtin_torrserver_platform": choice})
    _platform(monkeypatch, detected)
    monkeypatch.setattr(settings.platform, "machine", lambda: machine)

    assert settings.builtin_platform() == expected
    assert settings.builtin_torrserver_active() is (expected is not None)


def test_linux_uses_the_single_toggle(monkeypatch, store):
    _platform(monkeypatch, "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    store.update({"builtin_torrserver": "false", "builtin_torrserver_linux": "true"})
    assert settings.builtin_torrserver_active() is False  # hidden pilot toggle is ignored
    store["builtin_torrserver"] = "true"
    assert settings.builtin_torrserver_active() is True


# ---- getters ------------------------------------------------------------


@pytest.fixture
def stored_connection(store):
    store.update(
        {
            "service_host": "10.0.0.5",
            "ssl_connection": "true",
            "service_login": "user",
            "service_password": "secret",
            "service_port": "8090",
        }
    )
    return store


def test_getters_are_overridden_when_builtin_is_active(monkeypatch, stored_connection):
    stored_connection["builtin_torrserver"] = "true"
    _platform(monkeypatch, "android_arm64")

    assert settings.get_service_host() == "127.0.0.1"
    assert settings.ssl_enabled() is False
    assert settings.get_username() == ""
    assert settings.get_password() == ""
    assert settings.get_port() == 8090


@pytest.mark.parametrize(
    "enabled, platform_arch",
    [("false", "android_arm"), ("true", "darwin_x64"), ("false", "linux_x64")],
)
def test_getters_are_unchanged_when_builtin_is_inactive(
    monkeypatch, stored_connection, enabled, platform_arch
):
    stored_connection["builtin_torrserver"] = enabled
    _platform(monkeypatch, platform_arch)

    assert settings.get_service_host() == "10.0.0.5"
    assert settings.ssl_enabled() is True
    assert settings.get_username() == "user"
    assert settings.get_password() == "secret"
    assert settings.get_port() == 8090


# ---- migration ----------------------------------------------------------


def test_migration_disables_builtin_for_remote_host(monkeypatch, store):
    _platform(monkeypatch, "android_arm")
    store.update({"builtin_torrserver": "true", "service_host": "192.168.50.26"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
    assert store["builtin_torrserver_migrated"] == "true"


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "LocalHost", "::1", "", "  127.0.0.1  "]
)
def test_migration_keeps_builtin_for_local_hosts(monkeypatch, store, host):
    _platform(monkeypatch, "android_arm")
    store.update({"builtin_torrserver": "true", "service_host": host})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"
    assert store["builtin_torrserver_migrated"] == "true"


def test_migration_reads_raw_host_not_overridden_getter(monkeypatch, store):
    # The getter would report 127.0.0.1 here; the raw stored host is remote.
    _platform(monkeypatch, "android_arm64")
    store.update({"builtin_torrserver": "true", "service_host": "tserver.lan"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"


def test_migration_runs_only_once(monkeypatch, store):
    _platform(monkeypatch, "android_arm")
    store.update({"builtin_torrserver": "true", "service_host": "192.168.50.26"})
    settings.migrate_builtin_torrserver()
    store["builtin_torrserver"] = "true"  # user re-enables it afterwards

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"


@pytest.mark.parametrize(
    "platform_arch, extra",
    [
        ("android_arm", {"service_login": "user"}),
        ("android_arm", {"service_password": "secret"}),
        ("android_arm64", {"ssl_connection": "true"}),
        ("linux_x64", {"service_host": "192.168.50.26"}),
        ("linux_x64", {"service_login": "user"}),
        ("darwin_x64", {}),
    ],
)
def test_migration_disables_builtin_for_each_condition_alone(
    monkeypatch, store, platform_arch, extra
):
    _platform(monkeypatch, platform_arch)
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})
    store.update(extra)

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
    assert store["builtin_torrserver_migrated"] == "true"


def test_migration_keeps_builtin_when_local_supported_without_credentials_or_ssl(
    monkeypatch, store
):
    _platform(monkeypatch, "android_arm64")
    store.update(
        {
            "builtin_torrserver": "true",
            "service_host": "localhost",
            "service_login": "",
            "service_password": "",
            "ssl_connection": "false",
        }
    )

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"
    assert store["builtin_torrserver_migrated"] == "true"


def test_migration_keeps_builtin_on_for_local_linux_x86_64(monkeypatch, store):
    _platform(monkeypatch, "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"


@pytest.mark.parametrize("pilot_linux, expected", [("true", "true"), ("false", "false")])
def test_migration_folds_pilot_linux_toggle_once(monkeypatch, store, pilot_linux, expected):
    # Pilot builds: the first migration already disabled the Android toggle
    # on Linux and a separate Linux toggle held the user's choice.
    _platform(monkeypatch, "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    store.update({"builtin_torrserver": "false", "builtin_torrserver_migrated": "true",
                  "builtin_torrserver_linux": pilot_linux})

    settings.migrate_builtin_torrserver()
    assert store["builtin_torrserver"] == expected
    assert store["builtin_torrserver_linux_migrated"] == "true"

    store["builtin_torrserver"] = "false"  # the user turns it off afterwards
    settings.migrate_builtin_torrserver()
    assert store["builtin_torrserver"] == "false"


@pytest.mark.parametrize("android_box, pilot_linux", [
    ("true", "false"), ("true", ""), ("false", "")])
def test_upgrade_on_linux_keeps_what_linux_used_before(
    monkeypatch, store, android_box, pilot_linux
):
    # Before, Linux ignored builtin_torrserver (it was the Android toggle)
    # and only the pilot Linux toggle (or nothing) decided: keep that result.
    _platform(monkeypatch, "linux_x64")
    monkeypatch.setattr(settings.platform, "machine", lambda: "x86_64")
    store.update({"builtin_torrserver": android_box, "builtin_torrserver_migrated": "true",
                  "builtin_torrserver_linux": pilot_linux,
                  "service_host": "192.168.50.26"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
    assert settings.get_service_host() == "192.168.50.26"


def test_upgrade_on_android_leaves_the_android_toggle_alone(monkeypatch, store):
    _platform(monkeypatch, "android_arm64")
    store.update({"builtin_torrserver": "true", "builtin_torrserver_migrated": "true"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"
    assert store["builtin_torrserver_linux_migrated"] == "true"


def test_migration_extra_conditions_run_only_once(monkeypatch, store):
    _platform(monkeypatch, "darwin_x64")
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})
    settings.migrate_builtin_torrserver()
    store["builtin_torrserver"] = "true"

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"


# ---- Linux ARM ----------------------------------------------------------


def _device(monkeypatch, machine, bits, android=False):
    """Resolve the platform through os_platform as on a real device."""
    from lib import os_platform

    monkeypatch.setattr(os_platform.platform, "system", lambda: "Linux")
    monkeypatch.setattr(os_platform.platform, "machine", lambda: machine)
    monkeypatch.setattr(os_platform, "sys", types.SimpleNamespace(maxsize=2 ** (bits - 1) - 1))
    if android:
        monkeypatch.setenv("ANDROID_STORAGE", "/storage")
    else:
        monkeypatch.delenv("ANDROID_STORAGE", raising=False)
    resolved = os_platform.get_platform()
    monkeypatch.setattr(settings, "get_platform_arch",
                        lambda sep="_": resolved.system + sep + resolved.arch)


@pytest.mark.parametrize(
    "machine, bits, android, expected",
    [
        ("aarch64", 64, False, "linux_arm64"),
        ("aarch64", 32, False, "linux_arm64"),  # static binary: 32-bit userland is fine
        ("arm64", 64, False, "linux_arm64"),
        ("armv7l", 32, False, "linux_armv7"),
        ("armv8l", 32, False, "linux_armv7"),
        ("armv6l", 32, False, None),
        ("armv5tel", 32, False, None),
        ("x86_64", 64, False, "linux_x64"),
        ("x86_64", 32, False, None),
        ("riscv64", 64, False, None),
        ("aarch64", 64, True, "android_arm64"),  # Android keeps priority
        ("aarch64", 32, True, "android_arm"),
        ("armv7l", 32, True, "android_arm"),
        ("x86_64", 64, True, None),
    ],
)
def test_detects_linux_arm_and_keeps_existing_rules(
    monkeypatch, store, machine, bits, android, expected
):
    _device(monkeypatch, machine, bits, android)

    assert settings.detected_builtin_platform() == expected
    assert settings.builtin_platform() == expected
    assert settings.builtin_torrserver_supported() is (expected is not None)


@pytest.mark.parametrize("key", ["linux_arm64", "linux_armv7"])
def test_explicit_linux_arm_choice_wins(monkeypatch, store, key):
    _device(monkeypatch, "riscv64", 64)
    store.update({"builtin_torrserver": "true", "builtin_torrserver_platform": key})

    assert settings.builtin_platform() == key
    assert settings.builtin_torrserver_active() is True


@pytest.mark.parametrize("machine, bits", [("aarch64", 64), ("aarch64", 32), ("armv7l", 32)])
def test_fresh_linux_arm_install_keeps_builtin_on(monkeypatch, store, machine, bits):
    _device(monkeypatch, machine, bits)
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"
    assert store["builtin_torrserver_migrated"] == "true"
    assert settings.builtin_torrserver_active() is True
    assert settings.get_service_host() == "127.0.0.1"


@pytest.mark.parametrize("linux_migrated", ["true", ""])
def test_migrated_linux_arm_install_is_not_migrated_again(monkeypatch, store, linux_migrated):
    # Before ARM support the first migration turned built-in off here.
    _device(monkeypatch, "aarch64", 64)
    store.update({"builtin_torrserver": "false", "builtin_torrserver_migrated": "true",
                  "builtin_torrserver_linux_migrated": linux_migrated,
                  "builtin_torrserver_linux": "true", "service_host": "192.168.50.26"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
    assert settings.builtin_torrserver_active() is False
    assert settings.get_service_host() == "192.168.50.26"


# ---- Windows ------------------------------------------------------------


def _windows(monkeypatch, machine, bits, arch, arch_w6432=None):
    """Resolve the platform through os_platform as on a real Windows PC."""
    from lib import os_platform

    monkeypatch.setattr(os_platform.platform, "system", lambda: "Windows")
    monkeypatch.setattr(os_platform.platform, "machine", lambda: machine)
    monkeypatch.setattr(os_platform, "sys", types.SimpleNamespace(maxsize=2 ** (bits - 1) - 1))
    monkeypatch.delenv("ANDROID_STORAGE", raising=False)
    for name, value in (("PROCESSOR_ARCHITECTURE", arch), ("PROCESSOR_ARCHITEW6432", arch_w6432)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    resolved = os_platform.get_platform()
    monkeypatch.setattr(settings, "get_platform_arch",
                        lambda sep="_": resolved.system + sep + resolved.arch)


@pytest.mark.parametrize(
    "machine, bits, arch, arch_w6432, expected",
    [
        ("AMD64", 64, "AMD64", None, "windows_x64"),
        ("AMD64", 64, "amd64", None, "windows_x64"),
        ("x86", 32, "x86", None, "windows_x86"),
        ("AMD64", 32, "x86", "AMD64", "windows_x64"),  # 32-bit Kodi on 64-bit Windows
        ("ARM64", 64, "ARM64", None, None),
        ("ARM64", 32, "x86", "ARM64", None),  # x86 emulation on Windows on ARM
        ("AMD64", 64, None, None, None),  # no architecture variable
        ("AMD64", 64, "IA64", None, None),
    ],
)
def test_detects_windows_from_the_os_architecture(
    monkeypatch, store, machine, bits, arch, arch_w6432, expected
):
    _windows(monkeypatch, machine, bits, arch, arch_w6432)

    assert settings.detected_builtin_platform() == expected
    assert settings.builtin_platform() == expected
    assert settings.builtin_torrserver_supported() is (expected is not None)


@pytest.mark.parametrize("arch", ["AMD64", "x86"])
def test_windows_variables_do_not_change_linux_or_android(monkeypatch, store, arch):
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", arch)
    _device(monkeypatch, "aarch64", 64)
    assert settings.detected_builtin_platform() == "linux_arm64"
    _device(monkeypatch, "armv7l", 32, android=True)
    assert settings.detected_builtin_platform() == "android_arm"
    _device(monkeypatch, "riscv64", 64)
    assert settings.detected_builtin_platform() is None


@pytest.mark.parametrize("key", ["windows_x64", "windows_x86"])
def test_explicit_windows_choice_wins(monkeypatch, store, key):
    _windows(monkeypatch, "ARM64", 64, "ARM64")
    store.update({"builtin_torrserver": "true", "builtin_torrserver_platform": key})

    assert settings.builtin_platform() == key
    assert settings.builtin_torrserver_active() is True


@pytest.mark.parametrize("bits, arch, arch_w6432", [(64, "AMD64", None), (32, "x86", "AMD64"),
                                                     (32, "x86", None)])
def test_fresh_windows_install_keeps_builtin_on(monkeypatch, store, bits, arch, arch_w6432):
    _windows(monkeypatch, "AMD64", bits, arch, arch_w6432)
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "true"
    assert store["builtin_torrserver_migrated"] == "true"
    assert settings.builtin_torrserver_active() is True
    assert settings.get_service_host() == "127.0.0.1"


def test_migrated_windows_install_is_not_migrated_again(monkeypatch, store):
    # Before Windows support the first migration turned built-in off here.
    _windows(monkeypatch, "AMD64", 64, "AMD64")
    store.update({"builtin_torrserver": "false", "builtin_torrserver_migrated": "true",
                  "builtin_torrserver_linux_migrated": "true",
                  "service_host": "192.168.50.26"})

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
    assert settings.builtin_torrserver_active() is False
    assert settings.get_service_host() == "192.168.50.26"


@pytest.mark.parametrize("extra", [{"service_host": "192.168.50.26"}, {"service_login": "user"},
                                   {"ssl_connection": "true"}])
def test_fresh_windows_install_with_external_setup_stays_external(monkeypatch, store, extra):
    _windows(monkeypatch, "AMD64", 64, "AMD64")
    store.update({"builtin_torrserver": "true", "service_host": "127.0.0.1"})
    store.update(extra)

    settings.migrate_builtin_torrserver()

    assert store["builtin_torrserver"] == "false"
