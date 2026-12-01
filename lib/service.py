import json
import logging
import os
import threading
from requests import request
from requests.auth import HTTPBasicAuth
from requests.exceptions import RequestException
from lib.utils import assure_unicode, megabytes_to_bytes
import xbmc
import xbmcgui

from lib import kodi
from lib.torrserver_embed import EmbeddedTorrServer, server_args
from lib.settings import (
    ANDROID_PLATFORMS,
    LINUX_PLATFORMS,
    WINDOWS_PLATFORMS,
    builtin_torrserver_active,
    builtin_torrserver_enabled,
    builtin_torrserver_lan_enabled,
    builtin_torrserver_supported,
    migrate_builtin_torrserver,
    get_password,
    get_port,
    builtin_platform,
    get_service_host,
    get_username,
    apply_settings_to_torrserver,
    service_enabled,
    ssl_enabled,
)


class AbortRequestedError(Exception):
    pass


class DaemonTimeoutError(Exception):
    pass


class DaemonMonitor(xbmc.Monitor):
    _settings_prefix = "s"
    _settings_separator = ":"
    _settings_get_uri = "settings"
    _settings_set_uri = "settings"

    settings_name = "settings.json"

    _embedded = None
    _embedded_port = None
    _embedded_listen_ip = None
    _embedded_failed_port = None
    _embedded_failed_listen_ip = None
    _unsupported_logged = False

    def __init__(self):
        super(DaemonMonitor, self).__init__()
        self._lock = threading.Lock()
        self._settings_path = os.path.join(kodi.ADDON_DATA, self.settings_name)
        self._enabled = None
        self._host = get_service_host()
        self._port = get_port()
        self._username = get_username()
        self._password = get_password()
        self._auth = HTTPBasicAuth(self._username, self._password)
        self._ssl_enabled = ssl_enabled()
        self._base_url = "{}://{}:{}".format(
            "https" if self._ssl_enabled else "http", self._host, self._port
        )
        self._settings_spec = [
            s
            for s in kodi.get_all_settings_spec()
            if s["id"].startswith(self._settings_prefix + self._settings_separator)
        ]

    def _request(self, method, url, **kwargs):
        return request(
            method,
            f"{self._base_url}/{url}",
            auth=self._auth,
            **kwargs,
        )

    def _get_kodi_settings(self):
        s = kodi.generate_dict_settings(
            self._settings_spec, separator=self._settings_separator
        )[self._settings_prefix]
        path = kodi.translatePath(s["TorrentsSavePath"])
        embedded = self._embedded
        if (
            builtin_torrserver_active()
            and embedded is not None
            and embedded.started_by_us
            and not (os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK))
        ):
            # The stored path may target an external server (default
            # /opt/ts/torrents); our own server keeps torrents in the profile
            # unless the stored path already works. A reused foreign server
            # gets the stored path untouched.
            profile_path = os.path.join(server_args(0, False)["data_dir"], "torrents")
            try:
                os.makedirs(profile_path, exist_ok=True)
                path = profile_path
            except OSError:
                logging.exception(
                    "Could not create %s; keeping the stored torrents path", profile_path
                )
        s["TorrentsSavePath"] = assure_unicode(path)
        if (
            s.get("EnableRutorSearch")
            and builtin_torrserver_active()
            and embedded is not None
            and embedded.started_by_us
            and builtin_platform() == "android_arm"
        ):
            # The server runs inside 32-bit Kodi: the Rutor database costs
            # ~550 MB RAM / ~350 MB address space and breaks later imports.
            logging.info(
                "Not enabling Rutor search on the built-in TorrServer: "
                "32-bit Kodi runs it in-process and the Rutor database needs too much memory"
            )
            s["EnableRutorSearch"] = False
        s["CacheSize"] = megabytes_to_bytes(s["CacheSize"])
        return s

    def _get_daemon_settings(self):
        try:
            r = self._request(
                "post", self._settings_get_uri, data=json.dumps({"action": "get"})
            )
        except RequestException as error:
            logging.error(
                "TorrServer is unavailable at %s; settings will sync on the next change: %s",
                self._base_url,
                error,
            )
            return None
        if r.status_code != 200:
            logging.error(
                "Failed getting daemon settings with code %d: %s", r.status_code, r.text
            )
            return None
        try:
            daemon_settings = r.json()
        except ValueError:
            logging.error(
                "Failed decoding daemon settings response as JSON; refusing to sync"
            )
            return None
        if not isinstance(daemon_settings, dict):
            logging.error(
                "Daemon settings payload is not a JSON object; refusing to sync"
            )
            return None
        return daemon_settings

    def _update_kodi_settings(self):
        daemon_settings = self._get_daemon_settings()
        if daemon_settings is None:
            return False
        kodi.set_settings_dict(
            daemon_settings,
            prefix=self._settings_prefix,
            separator=self._settings_separator,
        )
        return True

    def _refresh_connection(self):
        """Re-read connection settings so the long-running monitor picks up
        host/port/credential changes without requiring a Kodi restart."""
        self._host = get_service_host()
        self._port = get_port()
        self._username = get_username()
        self._password = get_password()
        self._auth = HTTPBasicAuth(self._username, self._password)
        self._ssl_enabled = ssl_enabled()
        self._base_url = "{}://{}:{}".format(
            "https" if self._ssl_enabled else "http", self._host, self._port
        )

    def _update_daemon_settings(self):
        self._refresh_connection()
        if not apply_settings_to_torrserver():
            return True

        daemon_settings = self._get_daemon_settings()
        if daemon_settings is None:
            return False

        kodi_settings = self._get_kodi_settings()
        # Overlay only the addon-managed settings on the current daemon
        # configuration: TorrServer replaces its whole config on "set", so any
        # unmanaged field (indexers, Torznab URLs, nested keys) must be carried
        # over verbatim or it would be lost.
        merged_settings = dict(daemon_settings)
        merged_settings.update(kodi_settings)
        if merged_settings != daemon_settings:
            r = self._request(
                "post",
                self._settings_set_uri,
                data=json.dumps({"action": "set", "sets": merged_settings}),
            )
            if r.status_code != 200:
                xbmcgui.Dialog().ok(kodi.translate(30102), r.json()["error"])
                return False

        return True

    def adopt_embedded(self, server):
        """Take over a server started by torrserver_embed.early_start()."""
        self._embedded = server
        self._embedded_port = server.port
        self._embedded_listen_ip = server.listen_ip

    def _stop_embedded_server(self):
        server, self._embedded = self._embedded, None
        if server is not None:
            server.stop()

    def _sync_embedded_server(self):
        """Start, stop or restart the built-in TorrServer to match settings.
        Never raises: EmbeddedTorrServer reports start failures itself."""
        try:
            if builtin_torrserver_active():
                port = get_port()
                platform_key = builtin_platform()
                args = server_args(port, builtin_torrserver_lan_enabled())
                listen_ip = args["listen_ip"]
                if self._embedded is not None and (
                    self._embedded_port != port
                    or self._embedded_listen_ip != listen_ip
                ):
                    self._stop_embedded_server()
                if (
                    self._embedded_failed_port != port
                    or self._embedded_failed_listen_ip != listen_ip
                ) and self._embedded is None:
                    self._embedded_failed_port = None
                    server = self._new_builtin_server(platform_key, args)
                    # Keep a server we started even if it never became
                    # ready, so abort, toggles and port changes still stop it
                    # and it is not started a second time.
                    if server is not None and (server.start() or server.started_by_us):
                        self._embedded = server
                        self._embedded_port = port
                        self._embedded_listen_ip = listen_ip
                    else:
                        # Do not retry (download, notification) until the
                        # port changes or the setting is toggled.
                        self._embedded_failed_port = port
                        self._embedded_failed_listen_ip = listen_ip
            else:
                self._embedded_failed_port = None
                self._stop_embedded_server()
                if (
                    builtin_torrserver_enabled()
                    and not builtin_torrserver_supported()
                    and not self._unsupported_logged
                ):
                    self._unsupported_logged = True
                    logging.info(
                        "Built-in TorrServer is only available on Android "
                        "arm/arm64, Linux x86-64/arm64/armv7 and Windows "
                        "x64/x86; using the external server settings"
                    )
        except Exception:
            logging.exception("Failed syncing the built-in TorrServer")

    def _new_builtin_server(self, platform_key, args):
        """Backend for platform_key, or None when there is none: an unknown
        key must never reach the Android library launcher."""
        if platform_key in ANDROID_PLATFORMS:
            return EmbeddedTorrServer(
                abort_requested=self.abortRequested, platform_key=platform_key, **args
            )
        if platform_key in LINUX_PLATFORMS:
            from lib.torrserver_linux import LinuxTorrServer
            return LinuxTorrServer(
                abort_requested=self.abortRequested, platform_key=platform_key, **args
            )
        if platform_key in WINDOWS_PLATFORMS:
            from lib.torrserver_windows import WindowsTorrServer
            return WindowsTorrServer(
                abort_requested=self.abortRequested, platform_key=platform_key, **args
            )
        logging.info("Built-in TorrServer: no built-in backend for %s", platform_key)
        return None

    def onSettingsChanged(self):
        with self._lock:
            self._sync_embedded_server()
            enabled = service_enabled()
            if enabled != self._enabled:
                self._enabled = enabled

            if self._enabled:
                self._update_daemon_settings()

    def start(self):
        # onSettingsChanged() also starts the built-in server, before the
        # settings sync, so it is attempted exactly once at boot.
        try:
            self.onSettingsChanged()
        except DaemonTimeoutError:
            logging.error("Timed out waiting for daemon")
        # Keep the monitor alive so Kodi can deliver onSettingsChanged callbacks
        # after runtime setting toggles. Without this loop the service thread ends
        # immediately after the initial sync and no later setting change reaches
        # the daemon.
        self.waitForAbort()
        with self._lock:
            self._stop_embedded_server()


@kodi.once("migrated")
def handle_first_run():
    logging.info("Handling first run")
    xbmcgui.Dialog().ok(kodi.translate(30100), kodi.translate(30101))
    kodi.open_settings()


def run(early=None):
    kodi.set_logger()
    migrate_builtin_torrserver()  # no-op when early_start() already ran it
    handle_first_run()
    monitor = DaemonMonitor()
    if early is not None:
        monitor.adopt_embedded(early)
    monitor.start()
