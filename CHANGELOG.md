# Changelog

All notable changes to JackTorr are documented in this file.

## Unreleased

### Added
- Built-in TorrServer on Linux ARM (arm64 and armv7, such as Raspberry Pi) and Windows (x64 and x86), on by default for new installs. Upgrades keep their current server.
- New `linux_arm64`, `linux_armv7`, `windows_x64` and `windows_x86` zips with TorrServer included, for offline installation.

### Changed
- On Linux without `/usr/bin/python3` (LibreELEC, CoreELEC), the built-in TorrServer is started directly instead of failing to start.

## 1.4.0

### Added
- Built-in TorrServer: JackTorr can run TorrServer itself, so you no longer need to install it separately. It is on by default on Android (arm and arm64) and Linux x86-64.
- The `android_arm`, `android_arm64` and `linux_x64` zips include TorrServer and work offline. The plain zip downloads it the first time and checks it before use.
- **Built-in TorrServer platform** setting, to choose the platform by hand if it is detected wrongly.
- **Allow access from other devices (LAN)** setting, off by default, to use the built-in TorrServer from other devices on your network. It has no password.
- Subtitles included in a torrent are loaded automatically.
- Addons that play through JackTorr, such as Jacktook, are told when playback fails, so they can go back to their list of sources.

### Changed
- If you already use another TorrServer (a remote address, a login/password or SSL), JackTorr keeps using it after the update. A TorrServer already running on the same device and port is used instead of starting a new one.
- On 32-bit Android, Rutor search stays off in the built-in TorrServer: its database needs too much memory and made Kodi crash.
- With **Use disk** on, the built-in TorrServer saves torrents in JackTorr's data folder.
- Videos show their title while playing instead of an internal plugin address.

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
