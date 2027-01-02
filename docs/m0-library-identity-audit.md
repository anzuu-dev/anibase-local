---
type: audit
status: reference
date: 2027-01-01
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
---

# Library identity audit — Batch A

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `audit` | `reference` | 2027-01-01 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

**Library Sources** tersedia dari Home di `/library/sources` dan berjalan bersama katalog yang memakai nama folder. Indeks menyimpan akar, seri, file, pencocokan dan progres per ID file. Jalur lama tetap dipakai oleh fitur berbasis nama. Jika URL playback membawa `file_id`, AniBase memvalidasi kembali lokasi dan identitas video. [Library Sources](../anibase/web/library_sources.py) · [Resolusi file](../anibase/web/indexed_media.py) · [Indeks](../anibase/library_identity.py)

Riwayat lama dapat diimpor dari host dan hasil ambigu dapat ditinjau manual. Backup Settings juga membawa progres dan keputusan pencocokan portabel. Entri dari penyimpanan yang belum bisa diverifikasi dapat disimpan untuk rekonsiliasi. Refresh penuh dan pemindaian Auto Import memperbarui inventaris. [Riwayat](../anibase/library_watch.py) · [Backup](../anibase/library_backup.py) · [Pemindaian](../anibase/scanner.py)

Batches B–D added the Library Sources index alongside the existing catalog. Later batches added watch history import, file-based playback and progress, manual review, and portable backup. The sections from “Current behavior and evidence” through “Implementation gates” record the original audit and migration design.

## Using Library Sources

Refresh the library from Home, then open **Library Sources** from the Home controls.
Folder names can repeat. To associate two locations with the same verified AniList
entry, use a folder suffix such as `[anilist-123]` on each source. The result shows
each source and all copies of a numbered episode. Use the correct AniList entry
for the specific season or edition. A title match from cached metadata is shown
as a suggestion and does not combine series.

When filenames in a folder specify distinct titles and episode numbers, the
index groups the files by title. Uncertain files in a mixed folder are listed
under **Unmatched Files**. The entry can play the indexed file with browser
controls. Codec support depends on the browser. The existing anime detail
and player still handle subtitles, MAL and Sonarr. Library Sources saves
new watch progress separately by file ID.

## Importing saved watch history

On the host, open **Library Sources** and choose **Import Watch History**.
The command scans configured anime folders before copying saved progress, completion
status and Continue Watching entries. It accepts an exact folder and relative file path,
including older entries recorded under a genre folder. Duplicate matches, unavailable files,
and movie entries stay in the original watch store. Connect every configured library drive
before importing. You can retry after paths become available. A retry preserves progress
already attached to an indexed file.

An import records the original history entry and its destination file ID.
Later imports keep that association even if the video moves and a new video
uses the old path. For files indexed by earlier versions, the scanner records
previous paths from this upgrade onward. A reused path with several plausible
files stays in **Review Matches**. Progress duplicated before the upgrade
remains available for inspection.

Before a copy, AniBase saves a verified SQLite snapshot and any existing watch JSON
mirrors and their backup files in the profile's `library-history-backups` directory.
The manifest lists each saved file's original name. The import leaves the original
rows and JSON files available. For offline recovery, close AniBase and make a separate
copy of the current profile first. Restore the snapshot into a spare profile directory
using the SQLite backup API, with its watch mirrors from the manifest. Keep any current
database WAL and SHM files with the current database. They belong to that database and
should not be paired with the restored snapshot. The snapshot is from before the import
and predates later playback changes.

In **Settings → Backup**, select **Watch History & Progress** to export legacy
history together with Library Sources progress and manual file matches. Before
restoring on a different profile, configure the anime folders and refresh the
library. A file must match by its path relative to the library root, size and
sampled content. The root and file ID may differ. Existing progress and manual
matches are kept. Unavailable, changed or ambiguous files are reported in the
restore summary. Keep the backup and retry after those files are indexed again.
While a file is unmatched, Library Sources holds its legacy history link for
review so a different video at the old path cannot inherit that progress.
Later exports retain the held links. To restore the original indexed progress,
retry the original backup after the matching file is available.

## Moving and renaming files

After a complete scan, AniBase can keep the file ID and Library Sources progress
when you rename a file or move it within the same filesystem. The scanner requires
one previous location, matching filesystem identity, file size, modification time
and sampled content, and an absent original path. The first scan after upgrading
records this evidence for files already in the library. Run that scan before moving
files you want to keep linked.

An independent copy, hard-link ambiguity, a move across filesystems, or a replacement
at the original path keeps its own identity. Previous progress is retained for possible
recovery. This applies to the indexed playback history in Library Sources. Legacy
folder-based progress and links still use their old paths.

Watchdog batches changes and scans the affected top-level branches. A move queues
both the original and destination branches. An initial scan, a change in configured
roots, and overlapping library roots can require a full scan. Unavailable roots
prevent relinking from incomplete evidence.

Auto Import requests a scan of the destination branch after moving a video,
including when the Watchdog observer is stopped. If another scan is running,
the destination is queued for a retry.

If reading a video fails during a scan, AniBase keeps the previous index for that
scan. Refresh the library again after the files become readable.

Changing the order of overlapping library folders can change a file's relative
path. AniBase keeps the file ID when the resulting path on disk and file evidence
agree. If an earlier scan created a second ID for that same path, AniBase can
recover the ID with saved progress or a manual correction when only one ID
carries that data. Conflicting progress on two IDs stays separate.

## Reviewing matches

On the host, open **Library Sources → Review Matches**. Assign an unmatched file
to an existing series or create a series, then enter its episode and optional
season. Open a series and use **Edit match** to correct an assigned file. For
files that belong to a different edition, create a separate series and assign
each file to it. **Use Detected Match** restores the latest scan result.
Corrections are stored by file ID and survive rescans and verified same-filesystem
moves. Files and folders remain where they are.

**Unlinked Watch Progress** lists unresolved legacy history and progress attached
to unavailable or replaced indexed files. Open an entry, search for a destination,
and use **Link Progress** to copy its position and watched status. The original
entry stays in its store and the selected destination must be available and have
no saved progress. A manually linked entry is skipped by later imports.

## Current behavior and evidence

This section describes the legacy checkout used for the Batch A audit. For behavior in the reviewed checkout, use [Kondisi pada kode saat ini](#kondisi-pada-kode-saat-ini).

- `anibase/db.py` defines `anime_library.name` as the primary key. `watch_history.history_key` is the anime name for series, while `episode_watch_status` uses `(anime_name, episode)`. Reviews and queued MAL scrobbles also include the name in their keys.
- `anibase/scanner.py` indexes by normalized folder name and chooses one path for a duplicate. Configured root order wins, then shallowest and lexical path. A name lookup returns only one directory.
- `anibase/library_folders.py` associates video files with a containing title folder. A folder containing unrelated loose files cannot currently be split into multiple series.
- `anibase/watch.py` stores resume state by series and per-episode state by series and relative path. SQLite and JSON compatibility stores both matter during migration.
- `anibase/metadata.py` and `anibase/integrations/mal.py` resolve metadata, playback, reviews and pending scrobbles using names and season paths. Settings contain AniList mappings keyed by local names.
- `anibase/web/routes_pages.py`, API routes and JavaScript use names and relative episode paths in URLs and requests. Existing bookmarks, player routes, LAN streaming and external players need compatibility handling.
- `anibase/watcher.py` routes changes and Auto Import by name. `anibase/desktop/subscriptions.py` also uses local names, paths and external IDs to connect Sonarr imports. Preserve subscription IDs, paths and host-only action controls.
- `anibase/web/api/backup_routes.py` validates and restores exported data. Changing the model requires versioned backup and restore coverage, including existing exports.

These are verified entry points, not a complete inventory of every dynamic reference. Before changing each subsystem, trace its callers and inspect compatibility adapters and persisted formats.

## Proposed model

Introduce stable local series IDs, source records and individual media-file records. Store root-relative paths and retain the owning root, rather than treating a title as a filesystem path. A series may have multiple sources. A file may be linked to a series with season, episode and parsing confidence. Keep the original file path and name. Retain manual decisions and provenance.

External IDs provide evidence for matching. AniList identity alone must not automatically merge releases when season mappings, editions or conflicting user choices make the relationship uncertain. Duplicate episodes remain separate files with explicit selection. A file in a mixed directory must never grant ownership of the directory for deletion.

Preserve legacy name routes only when a name resolves uniquely. Ambiguous names need a disambiguation response and ID-based links. Enforce root containment, safe traversal, and Windows case and separator behavior for every file operation.

## Migration and compatibility requirements

1. Inventory SQLite schema, JSON stores, mappings, cached metadata, review data, MAL queue, subscription records and backup formats with representative old profiles.
2. Create a consistent pre-migration backup, including SQLite using its backup mechanism, and verify restore. Do not assume the database is the only store. Version migration and make retries idempotent.
3. Match existing entries to source paths only when evidence is unambiguous. Preserve unresolved records without assigning them to an arbitrary title. Avoid deleting old data during scanning or partial drive outages.
4. Transfer history and status by verified file location. Handle multiple histories competing for one target without overwriting data. Keep originals until migration validation succeeds.
5. Resolve metadata mappings, reviews, queued MAL activity and Sonarr subscriptions individually. Keep existing external identifiers and protect against duplicate scrobbles and duplicate subscriptions.
6. Test restore, upgrade interruption, rollback, disconnected drives, duplicate names, moved files, overlapping library roots and concurrent scans. Exercise Linux and Windows semantics with real Windows validation when available.

## Implementation gates

- Batch B establishes schema and compatibility without enabling automatic merging.
- Batch C adds parsing and mixed-folder grouping with uncertain files retained for review.
- Batch D adds evidence-based matching and duplicate handling.
- Batch E implements backed-up, repeatable migration and restoration tests.
- Batch F handles changed paths and incremental scanning, with conservative identity evidence.
- Batch G provides review and correction, including unmerge and reassignment.
- Batch H verifies playback, search, backup, Watchdog, Sonarr, MAL, LAN, safety and upgrades end to end.

A path or filename alone cannot reliably identify a moved file in every case. Evidence and a user decision are required for ambiguous matches. A backup cannot recover data it did not include, so backup coverage and restoration must be tested before migration is enabled.

## Batch H verification

The Linux checks used AniBase Local `6dd94ba` and AniBase Private `1098716`,
temporary profiles, generated video, and isolated test networks.

- The full source checks passed in both editions. Local passed 891 tests with
  5 skipped. Private passed 986 with 4 skipped.
- Chromium in both editions imported category-based legacy history after a
  configured drive became available. The backup SQLite database was restored
  into a fresh database and checked for the original resume position. The
  saved JSON mirror was checked against its source.
- A real Watchdog observer kept the file ID through a directory move and a
  filename change. A subsequent copy and deletion produced a separate file ID.
  Review Matches assigned that file to a new series and linked its previous
  progress. Continue Watching opened the selected file and playback advanced
  past the saved position after a rescan.
- Focused suites passed 94 checks in Local and 159 in Private. They covered
  library identity, Auto Import, MAL with test responses, and, in Private,
  Library Sharing and Ongoing Tracker. LAN route checks ran through the source
  suite. A separate device on a physical LAN was outside this run.
- A Local run with managed Sonarr and qBittorrent downloaded and imported
  generated media using a fixture feed and torrent peer. Spotlight found the
  episode. Both the legacy player and the Library Sources ID served it.
  The test did not use a public RSS feed or personal MAL credentials.

Native Windows verification is pending. When a Windows test environment is
available, run the source checks and repeat the move, rename, disconnect,
restore and playback scenarios with Windows paths and drives.
