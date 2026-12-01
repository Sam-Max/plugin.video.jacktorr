import os
import platform

from lib.kodi import (
    get_int_setting,
    get_boolean_setting,
    get_setting,
    once,
    set_boolean_setting,
)
from lib.os_platform import get_platform_arch

ANDROID_PLATFORMS = ("android_arm", "android_arm64")
LINUX_PLATFORMS = ("linux_x64", "linux_arm64", "linux_armv7")
WINDOWS_PLATFORMS = ("windows_x64", "windows_x86")
BUILTIN_PLATFORMS = ANDROID_PLATFORMS + LINUX_PLATFORMS + WINDOWS_PLATFORMS
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "")


def detected_builtin_platform():
    """Built-in platform key for this device, or None when unsupported."""
    arch = get_platform_arch()
    if arch in ANDROID_PLATFORMS:
        return arch
    if arch.startswith("windows_") or platform.system() == "Windows":
        # The OS architecture, not Python's bitness: 32-bit Kodi on 64-bit
        # Windows sees x86 in PROCESSOR_ARCHITECTURE and AMD64 in
        # PROCESSOR_ARCHITEW6432. ARM64 has no official build.
        os_arch = (os.environ.get("PROCESSOR_ARCHITEW6432")
                   or os.environ.get("PROCESSOR_ARCHITECTURE") or "").upper()
        return {"AMD64": "windows_x64", "X86": "windows_x86"}.get(os_arch)
    if not arch.startswith("linux_"):
        return None
    machine = platform.machine().lower()
    # os_platform reports any 64-bit Linux CPU that is not ARM as x64.
    if arch == "linux_x64" and machine in ("x86_64", "amd64"):
        return arch
    # The ARM executables are static, so the CPU decides, not Python's
    # bitness (os_platform reports 32-bit userland on aarch64 as armv7).
    if machine in ("aarch64", "arm64"):
        return "linux_arm64"
    if machine.startswith("armv7") or machine == "armv8l":
        return "linux_armv7"
    return None


def builtin_platform():
    """The platform chosen in settings, or the detected one for "Auto"."""
    choice = (get_setting("builtin_torrserver_platform") or "").strip()
    if choice in BUILTIN_PLATFORMS:
        return choice
    return detected_builtin_platform()


def builtin_torrserver_enabled():
    return get_boolean_setting("builtin_torrserver")


def builtin_torrserver_lan_enabled():
    return get_boolean_setting("builtin_torrserver_lan")


def builtin_torrserver_supported():
    return builtin_platform() is not None


def builtin_torrserver_active():
    return builtin_torrserver_enabled() and builtin_torrserver_supported()


def _is_true(value):
    return str(value).strip().lower() == "true"


def migrate_builtin_torrserver():
    upgrading = get_boolean_setting("builtin_torrserver_migrated")
    _migrate_builtin_default()
    _migrate_linux_to_single_toggle(upgrading)


@once("builtin_torrserver_migrated")
def _migrate_builtin_default():
    # Read the raw stored host: the getter is overridden while built-in is active.
    # Stay external when the saved setup could not work built-in: remote host,
    # unsupported platform, or credentials/SSL (ignored while built-in is on).
    host = (get_setting("service_host") or "").strip().lower()
    if (
        host not in LOCAL_HOSTS
        or not builtin_torrserver_supported()
        or (get_setting("service_login") or "").strip()
        or (get_setting("service_password") or "").strip()
        or _is_true(get_setting("ssl_connection"))
    ):
        set_boolean_setting("builtin_torrserver", False)


@once("builtin_torrserver_linux_migrated")
def _migrate_linux_to_single_toggle(upgrading):
    # Before the single toggle, Linux ignored builtin_torrserver (the Android
    # toggle) and only the pilot's builtin_torrserver_linux could turn the
    # built-in server on. Carry that result over, on or off, so an upgrade
    # never switches a Linux install away from its external server. Fresh
    # installs keep the default from _migrate_builtin_default().
    if upgrading and detected_builtin_platform() == "linux_x64":
        set_boolean_setting(
            "builtin_torrserver", get_boolean_setting("builtin_torrserver_linux")
        )


def get_service_host():
    if builtin_torrserver_active():
        return "127.0.0.1"
    return get_setting("service_host")


def get_port():
    return get_int_setting("service_port")


def get_metadata_timeout():
    return get_int_setting("metadata_timeout")


def get_buffering_timeout():
    return get_int_setting("buffer_timeout")


def get_buffer_retries():
    return get_int_setting("buffer_retries")


def show_status_overlay():
    return get_boolean_setting("overlay")


def get_min_candidate_size():
    return get_int_setting("min_candidate_size")


def ask_to_delete_torrent():
    return get_boolean_setting("ask_to_delete")


def service_enabled():
    return get_boolean_setting("service_enabled")


def apply_settings_to_torrserver():
    return get_boolean_setting("apply_settings_to_torrserver")


def set_service_enabled(value):
    set_boolean_setting("service_enabled", value)


def ssl_enabled():
    if builtin_torrserver_active():
        return False
    return get_boolean_setting("ssl_connection")


def get_username():
    if builtin_torrserver_active():
        return ""
    return get_setting("service_login")


def get_password():
    if builtin_torrserver_active():
        return ""
    return get_setting("service_password")


def get_files_order():
    return get_int_setting("files_order")


def hide_subfolder_components():
    return get_boolean_setting("hide_subfolder_components")


def show_rutor_search():
    return get_boolean_setting("show_rutor_search")


def show_torznab_search():
    return get_boolean_setting("show_torznab_search")
