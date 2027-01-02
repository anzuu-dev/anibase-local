<div align="center">

<h1>
  <img src="static/assets/AniBase-Neko-Maru/Logo/horizontal/anibase-horizontal-rose-box-white.svg" alt="AniBase" width="288">
</h1>

### Local anime library manager and player

Scans your local anime and movie folders, fetches metadata from AniList,<br>
plays with ASS subtitles, and optionally syncs progress to MyAnimeList.

<p>
  <a href="https://github.com/anzuu-dev/anibase-local/releases"><img src="https://img.shields.io/badge/Download-Releases-38d878?style=for-the-badge" alt="Download releases"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-30363d?style=for-the-badge" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/Python-3.12-30363d?style=for-the-badge" alt="Python 3.12">
</p>

**[Preview](#preview) · [Features](#features) · [Get started](#get-started) · [Develop](#run-from-source) · [Build](#build-a-release) · [Docs](docs/README.md)**

<sub>Local media · Windows & Linux (Arch Linux recommended) · ASS/SSA subtitles</sub>

</div>

---

## Preview

![AniBase Home](docs/screenshots/Home.png)

<details>
<summary><strong>Inside the library: movies, series, player & profile</strong></summary>

|                 Player                 |
| :------------------------------------: |
| ![Player](static/assets/v2/Player.png) |

|                Anime Detail                 |                      Movies                       |
| :-----------------------------------------: | :-----------------------------------------------: |
| ![Anime detail](static/assets/v2/Anime.png) | ![Anime Movies](docs/screenshots/AnimeMovies.png) |

|                     Movie Detail                     |           MyAnimeList Profile            |
| :--------------------------------------------------: | :--------------------------------------: |
| ![Movie Detail](static/assets/v2/AnimeMovieDetail.png) | ![Profile](docs/screenshots/Profile.png) |

</details>

## Features

| Library & discovery                                                                                                                                                                   | Playback & privacy                                                                                                                                                        |
| :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Unified library.** Anime series and movie folders, multi-season grouping, and an optional background folder watcher.                                                                | **Built-in & external playback.** Plyr player with resume tracking, seek thumbnails, mini player, and handoff to VLC or mpv.                                              |
| **Metadata & discovery.** Posters, synopses, cast, studios, relations, and airing schedules from AniList, with Jikan and Tenrai as fallbacks.                                         | **ASS/SSA subtitles.** SubtitlesOctopus (WebAssembly) rendering with embedded MKV fonts and Inter fallback.                                                               |
| **Spotlight search (`Ctrl+K`).** Search titles, studios, voice actors, and quick actions from any page.                                                                               | **AniSkip.** Optional opening and ending skip using AniSkip timestamps.                                                                                                   |
| **MyAnimeList sync.** Optional OAuth 2.0 progress sync, profile statistics, and an offline queue that replays updates later.                                                          | **Schedule & alerts.** Weekly airing times in your timezone, countdowns, watchlist, and new-episode notifications.                                                        |
| **Desktop & themes.** Native OS window for Linux and Windows, tray app, four accent themes (Cobalt Blue, Amber Gold, Emerald Jade, Crimson Rose), and optional Discord Rich Presence. | **Local & private.** AniBase runs on your device without an AniBase account. MyAnimeList tokens are encrypted locally (Windows DPAPI or a local Linux vault key), and LAN access is off by default. |

<sub>Metadata: AniList with Jikan & Tenrai fallbacks · Subtitles: SubtitlesOctopus (WASM) & Inter fallback · Sync: MyAnimeList OAuth 2.0 & Discord RPC · Storage: SQLite + FTS5</sub>

### Automatic Downloads

Each Linux and Windows release includes Sonarr and qBittorrent. Both services stay off until you enable Automatic Downloads. You can use the library, player, Auto Import, schedule and MyAnimeList sync independently.

On the host, select **Subscribe** on an anime detail page or open **Settings → Automatic Downloads**. Choose a **Release Source** you have permission to use for repeated checks, downloads and sharing. If you have multiple libraries, choose where to save episodes. Review the BitTorrent notice and select **Enable & Subscribe** in the dialog.

- **SubsPlease (preview)** lets you select all resolutions, 1080p or 720p without entering a URL. [SubsPlease publishes these feeds](https://subsplease.org/rss-feeds/). AniBase matches releases locally using confirmed titles, seasons and absolute episode numbers. It skips ambiguous matches and episode packs. Indonesian subtitles are not guaranteed.
- **Custom RSS** accepts your own public HTTPS torrent feed. Your saved URL stays selected on upgrade.

AniBase creates a separate **AniBase Downloads** folder next to your library when possible. To use an existing folder instead, expand **Download location** before activation. Keep it separate from your libraries, Movies and Auto Import. If setup fails, correct the highlighted problem and retry. Pausing preserves the working folder, feed and accepted notice. Select **Resume** to start the services again.

One feed serves all subscriptions. Sonarr checks the selected feed periodically. AniBase never selects a preview feed automatically or switches to one as a fallback. You can change your choice in Settings. The [matching tests](docs/m15-sonarr-integration-plan.md#m151-batch-i--pencocokan-rilis-anime-1-januari-2027) cover a one-week sample. Older subscriptions may lack title aliases saved on new subscriptions.

Sonarr prefers releases labeled with Indonesian subtitles, then English. Resolution breaks ties at the same subtitle score. The player checks the actual subtitle tracks in the imported file and its sidecars.

For a season you already started collecting, **Missing Episodes** shows gaps in your library. Downloading selected episodes requires an explicitly configured local Torznab search adapter. The selected RSS feed continues to monitor future episodes. See [episode selection and search requirements](docs/m15-sonarr-integration-plan.md#m152) and the [M17 plan](docs/m17-archive-search-plan.md) for planned archive configuration and release filters.

In [Linux playback tests](docs/m15-sonarr-integration-plan.md#m151-batch-j--subscribe-hingga-pemutaran-di-linux-1-januari-2027), Sonarr imported synthetic episodes with alternate titles and absolute numbering. If Sonarr reads the wrong season from a preset download, AniBase can [retry the import](docs/m15-sonarr-integration-plan.md#m151-batch-k--pemulihan-impor-otomatis-1-januari-2027) by renaming a verified, completed single MKV in the working folder through qBittorrent. Ambiguous matches and filename conflicts stay on hold. Package validation for Linux and Windows remains pending in [Batch F](docs/m15-sonarr-integration-plan.md#8-urutan-implementasi-setelah-persetujuan).

## Get started

1. **Download & extract** a package from [Releases](https://github.com/anzuu-dev/anibase-local/releases).
2. **Launch** `AniBase.exe` on Windows or `./AniBase` on Linux.
3. **Add your folders** during setup, pick a theme, and open your library.

For a collection such as `Anime/Action/86/Season 01`, select `Anime` as the library root. See the [folder and episode naming guide (Indonesian)](docs/m0library-folders-and-episodes.md) for examples.

### Linux desktop launcher (optional)

Inside the extracted Linux release folder, run `install-desktop.sh` once to register AniBase in your application menu and dock with its icon:

```bash
chmod +x AniBase install-desktop.sh uninstall-desktop.sh
./install-desktop.sh
```

This writes `~/.local/share/applications/anibase.desktop` pointing to the current folder (re-run it if you move the folder). To remove the launcher later, run `./uninstall-desktop.sh`.

On Linux, AniBase opens in **Chromium App mode** by default when a Chromium-based browser is installed and falls back automatically to **WebKit2GTK**. You can switch engines anytime in **Settings → Desktop Window Engine** (or pass `--browser-app` / `--webview`).

Open the dashboard from the tray or at **http://127.0.0.1:5000/**. Movies, auto-import, external players, and LAN access are configured in Settings.

Executable releases need no separate Python installation. Windows portable packages include FFmpeg/FFprobe. The library reads media from your device. Metadata requests, optional online integrations, and enabled BitTorrent downloads use the network.

<details>
<summary><strong>Playback tips & where your data lives</strong></summary>

Browser playback depends on codec support. If a video cannot play, try the external-player option. Native fullscreen/PiP may use basic subtitles instead of full ASS styling.

Settings, cache, database, watch history, logs, and temporary files live in:

- **Windows:** `%LOCALAPPDATA%\AniBase\`
- **Linux:** `$XDG_DATA_HOME/AniBase`, or `~/.local/share/AniBase` by default.

Set `ANIBASE_USE_PROJECT_RUNTIME=1` before launching from source to use project-local development data. Keep runtime data and media out of Git and release packages. Limit server access to your own device or a trusted LAN.

</details>

## Run from source

<details>
<summary><strong>Developer setup · Python 3.10+ (release build: 3.12.x)</strong></summary>

### On Linux (Arch Linux recommended)

Install system dependencies:

```bash
# Arch Linux (recommended):
sudo pacman -S --needed python python-pip ffmpeg vlc mpv webkit2gtk-4.1 python-gobject zenity libnotify

# Debian / Ubuntu:
sudo apt-get install python3 python3-pip ffmpeg zenity python3-gi python3-gi-cairo gir1.2-webkit2-4.1 libnotify-bin

# Fedora:
sudo dnf install python3 python3-pip ffmpeg zenity python3-gobject webkit2gtk4.1 libnotify
```

Clone and run the setup script:

```bash
git clone https://github.com/anzuu-dev/anibase-local.git
cd anibase-local
chmod +x scripts/setup_dev.sh run_tray.sh run_server.sh
./scripts/setup_dev.sh
```

Launch AniBase:

```bash
# Tray + Desktop window (recommended):
./run_tray.sh

# Or web server only:
./run_server.sh
```

### On Windows

```powershell
git clone https://github.com/anzuu-dev/anibase-local.git
cd anibase-local
powershell -ExecutionPolicy Bypass -File .\scripts\setup_dev.ps1
.\.venv\Scripts\Activate.ps1
python tray_ui.py
```

The setup script installs dependencies and checks FFmpeg/FFprobe. Development works with Python 3.10+ on Linux and Windows. The Linux tray can use system PyGObject. Use `python main.py` to run only the web server.

</details>

## Build a release

<details>
<summary><strong>Build, validate & recover a package</strong></summary>

Run these commands from the repository root in the development environment. Install the build dependencies with `python -m pip install -r requirements-build.txt`. Use Python **3.12.x** for the Linux PyInstaller build and have FFmpeg/FFprobe available. The Windows portable builder cross-compiles locally from Linux with Zig or MinGW and bundles Python **3.12.10** for Windows.

Prepare the pinned Sonarr and qBittorrent inputs for each target under `.cache/v<version>-companion-inputs/`. Use `linux-x64.json` with `linux-x64/` for Linux and `win-x64.json` with `win-x64/` for Windows. To override these paths, supply both `--companion-manifest` and `--companion-source` to the respective builder. Checks and builds fail if required files, licenses or checksums are missing or invalid. See [M15 build and distribution](docs/m15-sonarr-integration-plan.md#7-build-distribusi-dan-pembaruan).

```bash
python -m scripts.build_arch_linux --check
python -m scripts.build_arch_linux --exe-only
python -m scripts.build_windows --check
python -m scripts.build_windows
```

Both builders default to `APP_VERSION` in `anibase/constants.py`. Pass a version such as `v2.0.0` to override it. `--check` checks prerequisites without producing a release package.

The builders write these files under `releases/`.

- **Arch Linux** — `AniBase v<version>/` and `AniBase-v<version>-linux-x86_64.zip`.
- **Windows** — `AniBase-v<version>-windows-x86_64.zip` with `AniBase.exe`, Python and FFmpeg/FFprobe.
- **Checksums** — an archive-specific `.sha256` file and `SHA256SUMS.txt`.

To retry Linux packaging from an existing `dist/AniBase`:

```bash
python -m scripts.build_arch_linux --package-existing --check
python -m scripts.build_arch_linux --package-existing
```

| Option                                           | Purpose                                                                  |
| :----------------------------------------------- | :----------------------------------------------------------------------- |
| `--source-only`                                  | Export development sources separately. Requires Python and FFmpeg/FFprobe. The updater skips source archives. |
| `--keep-temp`                                    | Retain Linux compilation output. `--package-existing` always preserves `dist`. |
| `--allow-python`                                 | Override the Linux builder's Python 3.12 version check for local builds. |
| `python scripts/release_check.py --project-only` | Run source and unit checks without a built release. |

When preparing a release, run `python scripts/release_check.py` for the latest extracted release folder on the host. The checker verifies that ZIP names appear in `SHA256SUMS.txt`. Verify archive hashes separately and smoke-test each package on its target OS before publishing.

</details>

---

## Support my work

I'm an independent developer from Indonesia, where the government sucks, the cost of living keeps rising, and developers still need to eat.

If you enjoy AniBase, consider supporting my work. Your donation keeps me fed, caffeinated, and motivated to build more cool open-source projects.

Every coffee counts.

[Support me on Ko-fi](https://ko-fi.com/anzu483169)

---

<div align="center">

The source code is licensed under the [MIT License](LICENSE).<br>
The Neko symbol, Maru wordmark and app icons have a separate [logo license](static/assets/AniBase-Neko-Maru/LOGO-LICENSE.txt).<br>
Original AniBase distributions and reviews may use the logo. Rebranded forks must use their own artwork.<br>
Bundled software retains its own licenses.<br>
[Third-Party Notices](THIRD_PARTY_NOTICES.md)

</div>
