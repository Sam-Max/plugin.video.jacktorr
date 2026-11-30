# Changelog

All notable changes to JackTorr are documented in this file.

## 1.4.0

### Added
- Built-in TorrServer on Android arm and arm64, on by default: JackTorr starts TorrServer inside Kodi, so no separate install is needed. The library is bundled in the per-architecture zips or downloaded once, checked against a pinned SHA256 and reused while it matches. A failed start is not retried until the port or the setting changes, and Kodi shutdown interrupts the wait and download.
- Optional **Allow access from other devices (LAN)** setting (off by default) makes the built-in TorrServer listen on all interfaces instead of loopback only; the built-in server has no password.
- An already running local TorrServer on the configured port is reused instead.
- `scripts/build_zips.py` to build the plain and per-architecture addon zips.
- Built-in TorrServer on Linux x86-64, on by default for new installs like Android (upgrades keep their current server): JackTorr runs the verified official executable as a separate process. The plain ZIP downloads the pinned binary on demand; the `linux_x64` ZIP includes it for offline installation. An already running local TorrServer on the configured port is reused.
- **Built-in TorrServer platform** setting (`Auto` by default) to override the detected platform, like Elementum's platform selector.
- External subtitles shipped inside a torrent (`.srt`, `.ass`, …) are loaded automatically from TorrServer's m3u playlist, and played items always get a title instead of the plugin route.
- Optional `resolution_token` on playback URLs: when playback fails or is cancelled before it starts, JackTorr sets the Home window property `plugin.video.jacktorr.resolution_status.<token>` to `failed`, so the calling addon (for example Jacktook) can return to its source list.

### Fixed
- With **Apply settings to TorrServer** and **Use disk** on, the built-in TorrServer received the external server's save path (default `/opt/ts/torrents`), so every chunk write failed and downloads crawled at KB/s. A built-in server started by JackTorr now saves torrents in the addon profile unless the stored path is an existing writable folder; a reused external server still receives the stored path.

### Changed
- JackTorr no longer enables Rutor search on a built-in TorrServer it started on 32-bit Android (`android_arm`), because TorrServer's Rutor database measured about 550 MB RAM and 350 MB address space inside 32-bit Kodi, which caused `MemoryError` and crashes; other platforms and external servers get the stored value. A Kodi restart is needed if the database was already loaded.
- The built-in TorrServer starts earlier during Kodi boot.
- Installs with a non-local server address, a saved login/password or SSL, or on an unsupported platform keep using their external server: the built-in server is switched off once for them.
- One **Use built-in TorrServer** setting for every supported platform. Linux test builds that had a separate Linux toggle keep their choice.

## 1.3.0

### Added
- Torznab search through TorrServer, with its own main-menu entry and search history.
- Torrent and file sizes displayed in torrent and file lists.
- An "All Torrents" entry and localized TorrServer category labels (Movies, Series, Music, Other).
- Separate settings to show or hide the Rutor and Torznab search entries.
- An "Enable Torznab Search" option in the TorrServer settings.

### Changed
- The Rutor search entry on the main menu is hidden by default and is enabled from the addon settings.
- Applying settings to TorrServer updates only addon-managed fields, preserving Torznab indexers and the rest of the server configuration.
- Updated Romanian translations.

### Fixed
- Search notifications now distinguish a provider that is disabled in TorrServer from a genuine empty result.
- Invalid or non-object TorrServer settings responses are rejected instead of overwriting server configuration.
- Plugin directory errors log the full traceback in kodi.log.

## 1.2.2

### Added
- Torrent lists are organized by categories, including uncategorized torrents.
- Display titles, descriptions, and posters are retained for added torrents.

## 1.2.1

### Fixed
- TorrServer settings are now correctly gated by the apply-settings option in Kodi.

## 1.2.0

### Added
- Rutor search with persistent recent-search history.
- Poster and category actions for torrent items.
- A dedicated magnifying-glass icon for Search.

### Changed
- Torrent file lists now focus on playable files and remove shared folder prefixes.
- An optional setting can hide subfolder names in torrent file lists.
- Requested season episodes are selected automatically when available.
- Settings are organized more clearly and include additional localizations.

### Fixed
- Buffering retries transient failures and TorrServer connection and error handling is more resilient.
- TorrServer settings synchronization updates only explicitly enabled options.

## 1.1.0
Baseline release.
