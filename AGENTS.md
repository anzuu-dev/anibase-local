# AGENTS.md — AniBase Local

Single source of truth for engineering, design, and workflow rules in this repository. No other agent rule files (`CLAUDE.md`, `.cursorrules`, `.github/copilot-instructions.md`) exist.

**Priority order:** this file → existing codebase contracts (IDs, routes, tests) → `.agents/skills/design-taste-frontend/SKILL.md` (§6).

## 1. Identity & Architecture (Non-Negotiable)

AniBase is a **local-first personal anime library** (local files, LAN streaming, external players, desktop shell) with metadata from AniList and optional MyAnimeList progress sync. Stay on the current stack; do **not** migrate to cloud hosting, hosted databases, Node/React/Tailwind frameworks, or bundlers.

- **Stack:** Python 3.10+ for development (Linux release builder targets 3.12.x, Windows portable bundles 3.12.x) + Flask (`create_app()` in `anibase/web/__init__.py`, re-exported by `anibase/__init__.py`), Jinja2 (`templates/`), SQLite + FTS5 (`anibase/db.py`), Vanilla ES6+ JS & CSS (`static/`), Plyr (`static/js/plyr.js`), media pipeline (`anibase/ffmpeg.py`, `anibase/thumbnails.py`, `anibase/subtitles.py`).
- **Distribution:** Ship one AniBase Local package per platform. Always bundle managed Sonarr and qBittorrent in `tools/companions/`. Automatic Downloads requires explicit opt-in before either service runs. Keep existing user profiles and subscription IDs on upgrade. Keep companion administration on loopback and subscription actions host-only with an action token. Sonarr imports into the library, and Watchdog indexes the result. Keep the managed working folder separate from Auto Import. [M15](docs/m15-sonarr-integration-plan.md)
- **Episode search:** The active RSS feed monitors future episodes. On-demand downloads require an explicitly configured loopback Torznab adapter. The built-in snapshot adapter, archive setup in Settings, and M17 release filters are planned work. [M15.2](docs/m15-sonarr-integration-plan.md#m152) · [M17](docs/m17-archive-search-plan.md)
- **Library identity:** Library Sources indexes media and watch progress by file ID alongside the name-based catalog. Revalidate indexed file targets before playback and preserve existing progress and bookmarks. [Library Identity](docs/m0-library-identity-audit.md)
- **Layout:**
  - `main.py` (web server) · `tray_ui.py` (tray app) · `anibase/desktop/` (desktop shell helpers) · `scripts/` (build, release check, dev setup).
  - `anibase/` core services: `constants.py`, `db.py`, `scanner.py`, `metadata.py`, `media.py`, `player.py`, `watch.py`, `watcher.py`, `settings.py`, `utils.py`, `crypto.py`.
  - `anibase/integrations/`: AniList, Tenrai, Jikan, MyAnimeList, AniSkip, Discord RPC, Sonarr, qBittorrent and anime ID mapping.
  - `anibase/desktop/`: `companions.py` and `companion_manifest.py` for managed processes and package manifests, `download_setup.py` and `download_configuration.py` for setup, `subscription_matching.py` and `subscriptions.py` for series and season linking.
  - `anibase/web/`: `routes_pages.py` and `pages/` (HTML), `routes_api.py` (API registry), `helpers.py`, `api/*_routes.py`, `subscription_detail.py` (signed detail context and season choices).
  - `templates/` (views + `_*.html` partials) · `static/` (`css/`, `js/`, `img/`, `vendor/`, offline `fonts/neue-montreal/`, `fonts/Noto_Serif_JP/`) · `tests/` (unittest).
- **Commands:**
  - Dev server: `./run_server.sh` (or `.venv/bin/python main.py`) · Tray: `./run_tray.sh`
  - Targeted tests (prefer over full suite): `.venv/bin/python -m unittest tests.<module> -v` — e.g. `test_movie_player`, `test_seo_meta`, `test_settings_paths`, `test_shortcuts`, `test_spotlight`, `test_external_anime`, `test_desktop`, `test_build`, `test_watch_history`, `test_mal_profile`.
  - Static sanity: `node --check static/js/<file>.js`; CSS `{`/`}` balance; bump `?v=N` cache-busters for every edited CSS/JS.

## 2. Theme Tokens (`static/css/core.css`)

The four theme labels in Setup and Settings are **Cobalt Blue** (`:root`, default), **Emerald Jade** (`dark-green`), **Amber Gold** (`dark-orange`) and **Crimson Rose** (`dark-rose`).

| Category | Variables | Values |
| --- | --- | --- |
| Canvas & Surface | `--v2-canvas`, `--v2-surface`, `--v2-glass-bg`, `--v2-glass-bg-strong`, `--v2-container-max` | `#141414`, `#1c1c1e`, `rgba(28,28,30,0.58)`, `rgba(24,24,26,0.88)`, `1440px` |
| Borders | `--v2-glass-border`, `--v2-accent-border`, `--v2-modal-border` | `rgba(255,255,255,0.10)`, accent `@0.42`, `color-mix(...)` |
| Modal Glass | `--v2-modal-backdrop`, `--v2-modal-backdrop-blur`, `--v2-modal-bg`, `--v2-modal-blur`, `--v2-modal-shadow` | `rgba(10,10,10,0.56)`, `blur(6px)`, `rgba(22,22,24,0.78)`, `blur(28px) saturate(150%)` |
| Ink | `--v2-ink`, `--v2-ink-dark`, `--v2-muted` | `#f4f4f5`, `#09090b`, `#98a2b3` |
| Accent | `--v2-accent`, `--v2-accent-bright`, `--v2-accent-soft`, `--v2-accent-border` | Blue `#3b82f6`/`#60a5fa` · Green `#10b981`/`#34d399` · Orange `#f59e0b`/`#fbbf24` · Rose `#e11d48`/`#fb7185` |

- **Strict token rule:** never hardcode accent/surface hex or rgba in CSS, inline HTML, or JS templates. Only exceptions: theme-preview swatches and the LAN QR white quiet-zone.
- **Do not invent tokens** (e.g. `--v2-border-subtle`). Derive hairlines via `color-mix(in srgb, var(--v2-glass-border) 60%, transparent)`.
- **Legacy v1 tokens** (`--bg`, `--bg2`, `--card`, `--border`, `--text`, `--text-secondary`, `--primary`, `--primary-hover`, `--cyan`, `--surface-glass`) are banned in new work; migrate them away during redesign.
- **Semantic error/warning colors** must stay distinguishable from Crimson Rose (e.g. orange `#f97316` error, amber warning) and always pair with an icon.

## 3. v2 Design Contract

- **Typography:** offline `Neue Montreal` (`--font-sans`) + `Noto Serif JP` (`--font-jp`, CJK fallback). `font-variant-numeric: tabular-nums` on clocks, scores, counters, durations, episode numbers, sizes, versions.
- **Layout:** full-page shells span `width: 100%` with `padding-inline: clamp(24px, 4.5vw, 64px)` — flush with `#anibaseTopbar`. No `max-width` cap on outer shells; `--v2-container-max` only for centered inner reading blocks.
- **Glass discipline:** modals/popovers use `--v2-modal-*`. Never nest `backdrop-filter`, and never leave `opacity`/animation `fill-mode: both|forwards` on an ancestor of a glass card — put dim/blur on a sibling or `::before` (prevents Gecko/Chromium Backdrop Root failures).
- **Borderless editorial:** no box-in-box, no pill spam, no stacked dividers; separate groups with whitespace, type contrast, and subtle row hover.
- **Micro-dots (`•`)** only on genuine live states (`Releasing`, `LIVE NOW`, active watching, update available) — never on static headings/eyebrows, and never replaced by decorative lines or icons.
- **Icons:** inline SVG (`stroke="currentColor"`, `aria-hidden="true"`); never OS emoji.
- **Controls:** Primary CTA = solid `var(--v2-ink)` with `var(--v2-ink-dark)` text, one per view. Secondary = dark glass or ghost. Close `×` = borderless ghost. Focus rings only on `:focus-visible`.
- **Back button:** unified `14×14` chevron (`<polyline points="15 18 9 12 15 6">`, `stroke-width="2.2"`). On sub-view pages (Detail, Seiyuu, Studio, External Anime) the `< Back` pill replaces the `AniBase` logo pill via `{% block topbar_brand %}`; never two pills top-left. The active page is not repeated as a topbar nav item.
- **Defensive CSS (mandatory):**
  - Posters: frame `overflow: hidden; contain: layout paint;`, `<img>` `font-size: 0; color: transparent;`, plus `onerror` / `.is-broken` placeholder; posters locked to `aspect-ratio: 2/3`.
  - Long text: `min-width: 0` on flex/grid children + ellipsis or `-webkit-line-clamp`, with a `title` for the full value.
  - Sticky toolbars: opaque `var(--v2-canvas)` mask filling the gap under the floating topbar.
  - Right-aligned numbers: fixed track width + `nowrap` + `text-align: right` + `tabular-nums`.
- **Motion:**
  - **Parallax** (`translate3d` in rAF) on cinematic heroes (Home, Detail, Movies, External Anime). **Scatter reveal** (`IntersectionObserver` + WAAPI) on collections/rosters/lists (Home, Movies, Detail episodes, Schedule, Seiyuu, Studio). Not on utility/form pages (Settings, About, MAL Profile).
  - One-shot guard (`dataset.scatterDone = '1'`); never leave `fill: 'both'|'forwards'` pinned. Dense lists: capped stagger, `translateY` only.
  - Always honor `prefers-reduced-motion: reduce`. No RGB-split, fisheye, or other dizzying effects. Hero slideshows keep advancing on hover.
  - The custom hover cursor effect is applied consistently on browsable card/row lists.

## 4. Data, Language & Interaction

- **English-only UI copy:** labels, placeholders, tooltips, toasts, prompts, empty/error states, and backend-generated strings. Never translate content data (anime titles, folder names, `Sub Indo`/`DualSubs`). Use "Movie/Movies" (never "Film/Films") in UI copy, pluralized by count.
- **Plain copy, no slogans:** no decorative eyebrows/kickers ("YOUR PRIVATE CINEMA", "Settle in."), no marketing taglines, no fake mockups or filler stats.
- **Normalize before rendering:** formats (`TV_SHORT` → `TV Short`, `MOVIE` → `Movie`, etc.), statuses (`FINISHED` → `Finished`), scores `0–100` → `★ 7.7`, separators `·` with `margin: 0 5px`, Indonesian relative times via `normalize_relative_time()` (`anibase/utils.py`) / `formatRelativeTimeEn()` (`static/js/topbar-notifications.js`).
- **Keycaps:** `←`/`→`/`↑`/`↓`, uppercase letters, modifiers as separate `<kbd>` (`Shift` + `S`).
- **Player shortcuts** (`DEFAULT_PLAYER_SHORTCUTS` in `anibase/constants.py`): `aniskip` = `Shift+S`, `screenshot` = `S`. Listeners in `static/js/player.js` validate modifier keys strictly; legacy `("s","s")` configs auto-migrate in `anibase/utils.py`.
- **Single source of truth for shared state:** e.g. `syncScheduleBadge()` in `static/js/topbar-notifications.js` drives `#notificationBadge`.
- **No inline `<script>` or `style="..."` / `onclick` in templates:** extract to `static/js/*.js` and pass server data via `data-*` attributes.

## 5. Surface Map

### Locked v2 Surfaces — do NOT alter layout/styling unless explicitly requested

| Surface | Templates | CSS / JS | Backend |
| --- | --- | --- | --- |
| Global Shell & Topbar | `base.html` | `core.css`, `topbar.css`, `desktop-shell.js`, `page-transitions.js` | `web/helpers.py` |
| Home | `index.html` | `home.css`, `home.js`, `home-motion.js`, `home-scatter.js` | `/`, `api/library_routes.py` |
| Anime & Movie Detail | `anime.html` | `anime-redesign.css`, `movie-detail.css`, `anime-detail.js`, `anime-hero-motion.js`, `movie-detail.js` | `/anime/<anime_name>`, `/movie/<path:filename>`, `anibase/media.py` |
| Movies Index | `movies.html` | `movies-redesign.css`, `movies.js` | `/movies`, `api/media_routes.py` |
| Player & Mini Player | `player.html`, `_global_mini_player.html` | `player-redesign.css`, `player.js`, `global-mini-player.css`, `global-mini-player.js` | `/player/<anime_name>/<path:episode>`, `api/media_routes.py` |
| Schedule | `schedule.html` | `schedule-redesign.css`, `schedule.js` | `/schedule`, `/api/schedule-alerts` |
| Seiyuu | `seiyuu.html` | `seiyuu.css`, `seiyuu.js` | `/seiyuu/<int:staff_id>` |
| Studio | `studio.html` | `studio-redesign.css`, `studio.js`, `studio-canvas.js` | `/studio/<path:studio_name>` |
| Spotlight (`Ctrl+K`) | `_spotlight.html` | `spotlight.css`, `spotlight.js` | `/api/search/spotlight` |
| Notifications Popover | `_topbar_notifications.html` | `topbar.css`, `topbar-notifications.js` | `/api/schedule-alerts` |
| Match Folder Modal | `anime.html` | `core.css` (`.metadata-match-*`) | `/api/anilist/search`, `/api/anime/metadata-match` |
| Keyboard Shortcuts | `player.html` (`#playerShortcutsModal`) | `player-redesign.css` | `constants.py`, `utils.py`, `player.js` |
| Error Pages | `anime_not_found.html`, `external_anime_error.html` | `anime-not-found.css` | `routes_pages.py` |
| Settings | `settings.html` | `settings.css`, `settings.js` | `/settings`, `api/settings_routes.py`, `api/backup_routes.py`, `api/path_routes.py`, `anibase/player.py` |
| MAL Profile | `mal_profile.html` | `mal-profile.css`, `mal-profile.js` | `/profile`, `/mal/profile`, `api/tracking_routes.py`, `integrations/mal.py` |
| External Anime | `external_anime.html` | `external-anime.css`, `external-anime.js` | `/anime/external/<int:anilist_id>`, `/anime/external/mal/<int:mal_id>`, `pages/discovery_pages.py`, `metadata.py` |
| Setup & Setup Loading | `setup.html`, `setup_loading.html` | `setup.css`, `setup-loading.css`, `setup.js`, `setup-loading.js` | `/setup`, `/setup/sync`, `routes_pages.py`, `api/settings_routes.py`, `scanner.py` |
| About | `project-overview.html` | `about.css`, `about.js` | `/about`, `pages/profile_about_pages.py` |

### Automatic Downloads surfaces

| Surface | Templates | CSS / JS | Backend |
| --- | --- | --- | --- |
| Automatic Downloads settings and subscription management | `settings.html` (`#settings-automatic-downloads`), `_settings_subscriptions.html` | `settings.css`, `settings.js`, `rss-sources.js`, `settings-subscriptions.js` | `POST /api/subscriptions/{status,list,preflight,enable,retry,disable,subscribe,unsubscribe}`, `api/subscription_routes.py`, `anibase/desktop/download_configuration.py` |
| Anime subscriptions and import status | `_anime_subscription.html` on local and external anime detail | `subscriptions.css`, `subscriptions.js` | `POST /api/subscriptions/{status,lookup,subscribe,unsubscribe}`, `api/subscription_routes.py`, `subscription_detail.py`, `anibase/desktop/subscriptions.py` |
| Missing Episodes | `_anime_subscription.html` on local and external anime detail | `subscriptions.css`, `subscriptions.js` | `POST /api/subscriptions/episodes`, `POST /api/subscriptions/episode-downloads` with `/status` and `/retry` subroutes, `anibase/desktop/subscription_episodes.py`, `anibase/desktop/episode_downloads.py` |

### Remaining v1 Surfaces — open for v2 redesign

- None — all surfaces are on v2.

## 6. `design-taste-frontend` Skill Integration

For any UI redesign, polish, or review, read `.agents/skills/design-taste-frontend/SKILL.md` and use it as an **anti-slop review filter**:

- **Adopt:** plain copy in a voice of its own, equal left/right edges, one clear system, real product UI instead of decoration, quiet micro-interactions, no templated/"AI-made" look.
- **Ignore (not applicable to a local app):** marketing-site structure ("one section per screen", business-kind metas), stock photography and licensed stand-ins, external icons/fonts/CDNs, Node build gates/`gate.mjs` hooks, and any framework (React/Next/Tailwind) guidance.
- **On any conflict, this file wins:** Vanilla JS/CSS + Jinja, `--v2-*` tokens, 4-theme parity, locked surfaces, and existing test contracts.

## 7. Agent Workflow

1. **Audit & plan read-only first** for multi-file edits or redesigns; present a concise plan and execute only the approved scope.
2. **Clean separation:** when redesigning a v1 surface, delete obsolete CSS instead of layering overrides; keep all IDs, `name`s, `data-*`, endpoints, and test-asserted text intact.
3. **Verify:** 4-theme parity (Blue, Green, Orange, Crimson Rose), `node --check` on touched JS, CSS brace balance, bumped cache-busters, and relevant targeted tests. Move a surface to Locked only after the user confirms it visually.
4. **Git hygiene:** stage explicit task files only; never stage unrelated changes or pre-existing deletions unless asked.
5. **Work in batches:** execute milestone plans in batches with a defined scope and acceptance checks. Record the scope, verification results, and open items in the relevant plan before closing each batch. Record follow-up changes as numbered revisions tied to the original batch. A small change can fit in one batch or revision. See the [batch and revision templates](docs/README.md#batch-dan-revisi).

## 8. Documentation

- Every batch or revision that changes code includes a review of the relevant Markdown files in `docs/`. Update affected descriptions, routes, configuration, commands, examples, and release requirements in the same batch or revision. If an internal change leaves the documented behavior and contracts intact, record that finding in the batch or revision summary.
- Before closing a batch or revision, check the updated docs against the code and verification results. Update the current-behavior section and milestone status where appropriate. Preserve earlier plans and results as history. Record which package or platform checks were performed and which remain open.
- Use the [documentation template](docs/README.md) for Markdown files in `docs/`. Keep the visible metadata table aligned with YAML fields `type`, `status`, `date`, `reviewed_on` and `reviewed_against`.
- Use the documented types `audit`, `guide` and `plan`, and statuses `reference`, `planned`, `in-progress` and `completed`. Put implementation and verification details in the body. Retain the original document date and update the review date and commit when rechecking against code.
