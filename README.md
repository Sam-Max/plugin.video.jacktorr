<div align="center">

# ⚡ JackTorr

*An TorrServer streaming addon for Kodi.*

[![Kodi Version](https://img.shields.io/badge/Kodi-19+-blue.svg)](https://kodi.tv)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Support on Ko-fi](https://img.shields.io/badge/Support%20on%20Ko--fi-F16061?logo=ko-fi&logoColor=white)](https://ko-fi.com/sammax09)

---

[Features](#-features) • [Installation](#-installation) • [Server Setup](#-server-setup) • [API Guide](#-api-guide) • [Donations](#-support)

</div>

## Overview

**JackTorr** is a high-performance torrent streaming addon for Kodi. It leverages the power of [TorrServer](https://github.com/YouROK/TorrServer) to provide a seamless streaming experience, featuring on-the-fly metadata retrieval, intelligent buffering, and comprehensive playback controls.

---

## Features

- **High-Speed Streaming**: Optimized for TorrServer's HTTP API for efficient torrent streaming.
- **Versatile Input**: Support for Magnet links, local `.torrent` files, and direct torrent URLs.
- **Real-time Status**: Optional status overlay showing download speed, active peers, and buffering progress.
- **Advanced Buffering**: Configurable pre-load cache and buffering timeouts.
- **Smart File Selection**: Automatically identifies video candidates or lets you choose from multiple files.
- **Optional Search Menus**: Rutor and Torznab search entries on the main menu can be enabled separately in the addon settings (both disabled by default).
- **API for Addons**: Simple plugin API allows other Kodi addons to trigger JackTorr playback.

---

## Installation

1.  **Direct Download**: Get the [latest release](https://github.com/Sam-Max/plugin.video.jacktorr/releases/latest).
2.  **Kodi Install**:
    - Go to `Settings` > `Add-ons`.
    - Select `Install from zip file`. (Ensure "Unknown Sources" is enabled).
    - Locate and select the downloaded file.
    
**NOTE**: On Android (arm and arm64), Linux (x86-64, arm64 and armv7) and Windows (x64 and x86) JackTorr can run a built-in [TorrServer](https://github.com/YouROK/TorrServer), so no separate install is needed (see [Server Setup](#-server-setup)). Other platforms need an external server configured in the addon settings.

### Search Menu Settings

The main menu **Rutor search** and **Torznab search** entries are hidden by default. Enable **Show Rutor search** / **Show Torznab search** in the addon settings (Playback category) to display them.

Server-side search can be enabled from the addon's **Advanced** category: turn on **Apply settings to TorrServer**, then enable **Enable RutorSearch** and **Enable Torznab Search**. Applying settings keeps every other TorrServer option (including Torznab indexer URLs and keys) and only writes the addon-managed fields. A Kodi restart is needed once after updating the addon so the settings-sync service picks the change up.

**Rutor search and 32-bit Android**: the built-in TorrServer on Android runs inside Kodi, and TorrServer's Rutor database needs about 550 MB of RAM (about 350 MB of address space), which exhausts a 32-bit Kodi and later causes `MemoryError` or crashes. So JackTorr never turns Rutor search on for a built-in server it started on 32-bit Kodi (`android_arm`, including 32-bit Kodi on an arm64 device), even if **Enable RutorSearch** is on; your stored setting is not changed. Every other platform, and an external or reused server, get your value unchanged. If the server had already loaded the Rutor database, it stays loaded until TorrServer restarts, so restart Kodi for the change to take effect.

When a search returns no results, the addon checks whether the provider is actually enabled on TorrServer: if it is disabled you get a hint to enable it there; otherwise you get a neutral "No results" message.

---

## Server Setup

JackTorr talks to TorrServer over its HTTP API. It can start TorrServer itself on Android arm/arm64, Linux x86-64/arm64/armv7 and Windows x64/x86.

### 📦 Built-in TorrServer (Android, Linux, Windows)
**Use built-in TorrServer** is on by default in the Connection settings. On supported devices JackTorr then starts TorrServer itself and connects to `127.0.0.1` on the configured port; host, SSL, login and password are ignored and greyed out.

- **Built-in TorrServer platform**: `Auto` (default) detects the device. Choose `android_arm`, `android_arm64`, `linux_x64`, `linux_arm64`, `linux_armv7`, `windows_x64` or `windows_x86` only if detection picks the wrong one, for example a 32-bit Kodi on an arm64 Android device needs `android_arm`. On Linux ARM the processor decides (`aarch64` uses `linux_arm64` even with a 32-bit Kodi; older ARM such as armv6 is not supported). On Windows the system decides, so a 32-bit Kodi on 64-bit Windows uses `windows_x64`; Windows on ARM is not supported. Restart Kodi after changing it.
- **How it runs**: on Android, TorrServer runs inside Kodi as a library from [torrserver-embed](https://github.com/Sam-Max/torrserver-embed). On Linux and Windows, JackTorr runs the [official MatriX.152 executable](https://github.com/YouROK/TorrServer/releases/tag/MatriX.152) as a separate process and stops only the process it started. Linux needs an executable filesystem for the addon profile; with `/usr/bin/python3` TorrServer also stops if Kodi crashes, and without it (LibreELEC, CoreELEC) it is started directly and may keep running after a Kodi crash until the next start reuses it. On Windows it runs without a console window and Windows stops it together with Kodi.
- **Where the server comes from**: the `android_arm`, `android_arm64`, `linux_x64`, `linux_arm64`, `linux_armv7`, `windows_x64` and `windows_x86` addon zips include it and work offline. With the plain zip, JackTorr downloads the file for your platform once, refuses it unless its SHA256 matches the hash pinned in the addon, and reuses the saved copy while it still matches. If a bundled file is corrupt, JackTorr refuses to run it instead of downloading a replacement. On Linux and Windows the download must finish within 120 seconds; on slow connections use the zip for your platform.
- **Already running a TorrServer on that port** (for example the TorrServer app, or your own TorrServer on Linux or Windows): JackTorr uses it and does not start or stop it.
- **Upgrading with a remote server configured**: if your saved host is not local, a login/password or SSL is set, or the device is not supported, JackTorr switches the built-in server off once, so your setup keeps working.
- **Allow access from other devices (LAN)**: off by default, so the built-in server listens on `127.0.0.1` only. When on, it listens on all interfaces and other devices can use it at `http://<device-ip>:<port>`. The built-in server has no password, so anyone on your network can use it. JackTorr itself still connects through `127.0.0.1`; changing the option restarts the built-in server.
- **Using an external server instead**: turn **Use built-in TorrServer** off and fill in the host.
- **Other platforms**: the setting has no effect; use one of the options below.

The built-in server keeps its data in the addon profile (`torrserver/`) and writes `torrserver.log` there. With **Use disk** on, a built-in server started by JackTorr saves torrents in `torrserver/torrents/` in that profile unless **Torrents save path** is an existing writable folder. A reused external server always gets **Torrents save path**.

On 32-bit Kodi (`android_arm`) a built-in server started by JackTorr never receives Rutor search enabled: its database needs about 550 MB of RAM inside Kodi's process (see the Rutor search note above). Restart Kodi after the change if the server had already loaded the database.

### 📱 Android (TorrServer app)
If you prefer a separate app on Android-based devices (including Android TV/Nvidia Shield), install the official TorrServer APK:
1.  **Download & Install**: [TorrServer on F-Droid](https://f-droid.org/packages/ru.yourok.torrserve/)
2.  **Launch the App**: Open TorrServer and ensure the service is running.
3.  **Config**: In JackTorr settings, use `127.0.0.1` as the host if running on the same device.

### 🐳 Docker (Cross-Platform)
The easiest way to run TorrServer on servers or PCs is via Docker. Use the following `docker-compose.yml` fragment:

```yaml
version: '3.3'
services:
    torrserver:
        image: ghcr.io/yourok/torrserver
        container_name: torrserver
        environment:
            - TS_PORT=5665
            - TS_DONTKILL=1
            - TS_HTTPAUTH=0
            - TS_CONF_PATH=/opt/ts/config
            - TS_TORR_DIR=/opt/ts/torrents
        volumes:
            - './CACHE:/opt/ts/torrents'
            - './CONFIG:/opt/ts/config'
        ports:
            - '5665:5665'
        restart: unless-stopped
```

---

## API Guide

Developers can integrate JackTorr into their own addons using the following protocol:

| Action | URL Pattern | Description |
| :--- | :--- | :--- |
| **Play Magnet** | `plugin://plugin.video.jacktorr/play_magnet?magnet=<magnet>` | Plays the provided Magnet link |
| **Play URL** | `plugin://plugin.video.jacktorr/play_url?url=<url>` | Plays torrent from a web URL |
| **Play Path** | `plugin://plugin.video.jacktorr/play_path?path=<path>` | Plays torrent from a local file path |

All play actions accept an optional `resolution_token=<token>` parameter. If playback fails or is cancelled before it starts, JackTorr sets the Home window (ID 10000) property `plugin.video.jacktorr.resolution_status.<token>` to `failed`, so the calling addon can return cleanly instead of waiting for playback. Nothing is set on success.

---

## Screenshots

| Player Interface |
| :---: |
| ![Screenshot](resources/screenshots/screenshot-1.jpg) |

---

## ☕ Support

If you enjoy using **JackTorr** and want to support its development, you can buy me a coffee!

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/sammax09)

---

## ⚖️ License

Distributed under the MIT License. See `LICENSE` for more information.

---

<div align="center">
Made with ❤️ for the Kodi Community
</div>
