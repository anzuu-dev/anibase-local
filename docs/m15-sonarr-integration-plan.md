---
status: feasibility
batch_a: partial
date: 2026-12-21
baseline: f56d354
editions: [standard, complete]
platforms: [arch-linux-x86_64, win64]
---

# M15 — AniBase Complete untuk langganan anime ongoing

**Status studi.** Batch A berjalan pada baseline AniBase v2.0.0 cabang `public`. [Hasil pengujian](#9-hasil-batch-a) mencakup Linux native dan executable Windows melalui Wine. Preset belum lolos untuk rilis. Implementasi kode Batch B dimulai 22 Desember 2026. Uji native Windows dilewati sesuai keputusan pengguna.

## 1. Pengalaman yang dituju

Pengguna mengekstrak **AniBase Complete**, memilih folder library seperti biasa, lalu mengaktifkan **Automatic Downloads** sekali. Setelah itu, satu klik **Subscribe** pada seri yang teridentifikasi dengan pasti cukup untuk memantau episode mendatang. AniBase menyiapkan proses lokal, kunci, folder, profil dan sumber rilis. Pengguna cukup berinteraksi dengan AniBase.

| Edisi | Isi dan perilaku |
| --- | --- |
| Standard | Paket lokal saat ini. Pemutar, Auto Import, Schedule dan sinkronisasi MAL dapat dipakai mandiri. |
| Complete | Aplikasi yang sama dengan Sonarr v4, klien BitTorrent, preset sumber rilis dan pengelola proses. Otomasi aktif setelah pengguna memilihnya. Library dan pemutaran lokal tetap tersedia saat jaringan atau pendamping bermasalah. |

**Cakupan awal.** Serial `RELEASING` berformat TV, TV Short dan ONA episodik. Langganan berlaku untuk seri TVDB beserta musim mendatang. Tampilkan cakupan ini sebelum klik. Prioritaskan 1080p dengan 720p sebagai pilihan cadangan. Hindari unduhan episode lama dan penggantian kualitas otomatis pada konfigurasi awal.

**Batas produk.** Target pertama adalah BitTorrent pada mesin lokal. Usenet, instalasi layanan sistem, server eksternal dan pemetaan volume lintas mesin ditunda. Complete memprioritaskan penanda subtitle Indonesia lalu Inggris pada judul rilis. Player memeriksa track embedded dan sidecar yang benar-benar tersedia. Ketersediaan bahasa bergantung pada rilis, dan dukungan Bazarr dapat dinilai pada tahap terpisah. [Bazarr](https://www.bazarr.media/)

**Radarr** mengelola Movie dan mengharapkan folder per judul. `get_movies()` di [helpers.py](../anibase/web/helpers.py) membaca file langsung dalam `MOVIE_PATH`. Integrasi Radarr perlu desain tersendiri untuk path relatif, URL playback, riwayat, subtitle dan penghapusan. [Radarr](https://wiki.servarr.com/radarr) · [Struktur folder Radarr](https://wiki.servarr.com/radarr/faq)

## 2. Studi indexer untuk penggunaan tanpa akun

**Kandidat utama adalah feed magnet SubsPlease melalui Torrent RSS Feed bawaan Sonarr.** Shana Project gagal dalam pengujian ukuran konten. Belum ada sumber yang dinyatakan siap untuk rilis.

| Kandidat | Akses dan kemampuan | Keputusan M15 |
| --- | --- | --- |
| SubsPlease | Situs memublikasikan feed torrent dan magnet untuk SD, 720p, 1080p serta seluruh resolusi. Halaman feed tidak meminta API key. [Daftar feed](https://subsplease.org/rss-feeds/) | Kandidat utama. Mulai dari satu feed seluruh resolusi, saring melalui profil. Ukur cakupan judul dan bahasa. Periksa apakah tautan unduhan bergantung pada host lain. |
| Shana Project | Feed situs memuat 50 rilis terakhir dari berbagai grup. Ada feed per grup dan feed pribadi berkunci. [Dokumentasi RSS](https://www.shanaproject.com/help/feeds/) | Kandidat kedua memakai feed situs publik. Ukur seberapa cepat 50 entri berganti. Periksa duplikat lintas grup dan apakah tautan benar-benar bisa diteruskan ke klien. |
| Nyaa | Sonarr memiliki adapter anime. Servarr mencatat masalah parsing dan risiko pemblokiran IP untuk otomasi. [Dukungan Sonarr](https://wiki.servarr.com/sonarr/supported) | Keluarkan dari preset otomatis. Tautan pencarian manual yang sudah ada di AniBase tidak membuktikan layanan cocok untuk polling massal. |
| Anime Tosho | Operator mengumumkan penghentian penerimaan rilis baru pada Mei 2026. [Pengumuman operator](https://animetosho.org/about/shutdown2) | Keluarkan dari kandidat ongoing, termasuk jika arsip lama masih merespons. |
| Torznab melalui Prowlarr atau Jackett | Protokol dan perantara untuk indexer lain, dengan kemampuan pencarian bergantung pada sumber dan kredensialnya. [Torznab](https://wiki.servarr.com/sonarr/supported) · [Prowlarr](https://wiki.servarr.com/prowlarr) · [Jackett](https://github.com/Jackett/Jackett) | Opsi lanjutan bila pencarian episode terlewat diperlukan. Menambah proses dan konfigurasi. Preset dasar memakai RSS langsung. |

### Cara memilih sumber sebelum rilis

1. **Verifikasi akses.** Periksa ketentuan pemakaian otomatis, izin distribusi konten, batas frekuensi, TLS dan domain tujuan. Pastikan alur normal bisa berjalan tanpa login, cookie pribadi, CAPTCHA atau key bersama. Tiga sampel XML publik berhasil diambil pada 21 Desember 2026.
2. **Periksa bentuk feed.** Uji dengan versi Sonarr yang dipin. Pastikan ada tanggal publikasi, identitas stabil, judul yang dapat diparse, URL unduhan atau magnet yang cocok dan ukuran konten. Sonarr dapat menolak ukuran kosong atau terlalu kecil. Periksa apakah angka yang disajikan adalah ukuran video atau hanya ukuran berkas metadata torrent. Pertahankan pemeriksaan ukuran pada preset awal. [Detektor RSS](https://github.com/Sonarr/Sonarr/blob/main/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssSettingsDetector.cs) · [Pengaturan RSS](https://github.com/Sonarr/Sonarr/blob/main/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssIndexerSettings.cs)
3. **Ukur kecocokan.** Usulan sampel minimal 10 seri ongoing selama satu pekan rilis, termasuk sekuel dan penomoran absolut. Catat per sumber berapa judul tercakup, item diterima parser, episode cocok, waktu muncul, bahasa yang terverifikasi dan ketergantungan domain. Gunakan metadata publik untuk cakupan. Gunakan media uji yang diizinkan untuk transfer. Salah seri atau episode ganda memblokir peluncuran preset.
4. **Batasi polling.** Sonarr menjadi satu-satunya pembaca RSS. Satu feed aktif per instalasi untuk semua langganan. Ikuti batas sumber, tangani 429, timeout, XML rusak dan respons HTML. Hindari retry bertubi-tubi. Sumber cadangan hanya boleh aktif jika telah lulus verifikasi dan tercakup dalam pilihan pengguna. Periksa identitas episode, antrean dan file sebelum peralihan.
5. **Pulihkan bila tertinggal.** Torrent RSS Feed Sonarr mendukung rilis baru dan tidak menyediakan pencarian. Setelah sleep atau keluar penuh, periksa rilis yang masih ada dalam jendela feed. Jika ada celah, bandingkan episode termonitor, antrean dan file lokal. Tampilkan **Possibly missed releases** serta opsi **Rescan Library** untuk impor yang sudah ada di disk. Episode yang sudah keluar dari feed membutuhkan sumber dengan kemampuan pencarian atau impor manual. [Implementasi Torrent RSS](https://github.com/Sonarr/Sonarr/blob/main/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssIndexer.cs) · [FAQ Sonarr](https://wiki.servarr.com/sonarr/faq)
6. **Putuskan kelayakan.** Jika kedua kandidat gagal, tampilkan **Source unavailable** dan pertahankan akses library. Tunda klaim langganan otomatis tanpa konfigurasi sampai ada sumber yang lolos. Feed sehat berarti bisa dibaca, sedangkan ketersediaan suatu judul memerlukan bukti terpisah.

## 3. Temuan dari checkout dan paket yang ada

| Bukti | Dampak terhadap desain |
| --- | --- |
| [build_schedule_items()](../anibase/metadata.py) mengarahkan judul lokal ke Anime Detail dan judul lain ke External Anime. [discovery_pages.py](../anibase/web/pages/discovery_pages.py) mencocokkan metadata per musim. | Sediakan aksi di kedua halaman detail. Gunakan navigasi Schedule yang ada. Pencocokan teks Schedule cukup untuk navigasi, belum cukup untuk memulai langganan. |
| [anime.html](../templates/anime.html) dipakai juga untuk Movie dan meneruskan action token lewat atribut skrip. [external_anime.html](../templates/external_anime.html) memakai [base.html](../templates/base.html) dan memiliki tautan pencarian manual. | Gunakan satu partial dan modul JS bersama. Berikan token lewat kontrak masing-masing halaman. Pisahkan tindakan langganan dari tautan manual dan aksi Movie. |
| [watcher.py](../anibase/watcher.py) memindahkan file stabil dari sumber Auto Import. Pemindaian manual dapat dipaksa meski worker mati. Watchdog memantau root library secara rekursif dan mengantrekan nama folder pertama. | Sonarr menguasai pengunduhan dan impor. Arahkan Watchdog ke hasil akhir. Hindari dua proses yang memindahkan file yang sama, termasuk saat **Scan Now**. |
| [main.py](../main.py) dan [tray_ui.py](../tray_ui.py) menjalankan scanner awal serta sinkronisasi berkala dengan interval bawaan 900 detik. [scanner.py](../anibase/scanner.py) memakai antrean saat scan sibuk. | Pakai jalur yang sama untuk server dan tray. Uji pemulihan setelah event terlewat atau aplikasi ditutup. Tidak perlu worker pencarian atau webhook baru. |
| Scanner menghitung video secara rekursif. [anime_detail()](../anibase/web/routes_pages.py) memilih subfolder berisi video bila ada. Folder seri kosong pun bisa terdata. | Standarkan satu tingkat folder musim. Uji file lepas bercampur folder musim, folder kosong, dan folder terlalu dalam. Status siap diputar harus dibuktikan dengan file yang bisa dibuka. |
| [media.py](../anibase/media.py) mengenali pola `S02E03`. [watch.py](../anibase/watch.py) menyimpan progres dengan nama seri dan path episode. Resolusi folder memilih root pertama yang cocok. | Nama seri yang sama di dua root bisa salah arah. Pergantian nama dapat memutus resume. Tolak konflik dan pertahankan nama stabil setelah impor. |
| [subtitles.py](../anibase/subtitles.py) memeriksa track embedded dan sidecar dengan stem sama, ekstensi dan suffix tertentu. [media_routes.py](../anibase/web/api/media_routes.py) menyajikannya ke player. | Uji track yang benar-benar dapat dipilih. Nama rilis dan label bahasa dari indexer saja belum membuktikan adanya subtitle. |

Inspeksi daftar isi kedua ZIP lokal v2.0.0 menemukan template Settings dan kedua halaman detail, modul integrasi MAL sebagai contoh, serta FFmpeg dan FFprobe. ZIP Linux memakai `_internal/`. ZIP Windows memuat `anibase/`, `templates/`, `static/` di root aplikasi dan `requests` di Python embeddable. Pemeriksaan ini hanya membuktikan struktur paket lama. Acuan build sebelumnya ada di [M6](m6-arch-linux-build-plan.md), [M7](m7-windows-build-plan.md) dan [checklist Windows M14](m14-project-global-fix-plan.md).

## 4. Alur pengguna dan kontrak folder

1. **Aktivasi sekali.** Gunakan root anime yang sudah dipilih di Setup atau Settings. Tawarkan folder kerja terpisah, profil kualitas, bahasa subtitle dan batas penggunaan jaringan. Jelaskan bahwa BitTorrent dapat mengunggah selama transfer dan seeding. Usulkan berhenti seeding setelah unduhan selesai sebagai default awal jika didukung klien, dengan pilihan rasio atau waktu. Verifikasi arti nilai batas pada klien sebelum menetapkan default.
2. **Persiapan otomatis.** Tampilkan **Setting up downloads** selama pemeriksaan proses, akses folder, ruang disk, klien dan RSS. Status **Ready** memerlukan hasil pemeriksaan lengkap. Ketika gagal, tampilkan penyebab dan **Retry**. Pengguna dapat kembali ke library kapan saja.
3. **Subscribe.** Dari Schedule, pengguna membuka detail lokal atau eksternal. Jika identitas seri dan folder pasti, satu klik menyimpan langganan. Tampilkan **Choose a series** hanya bila ada konflik atau identitas belum jelas. Sertakan judul, tahun, cakupan musim dan TVDB ID.
4. **Pantau.** Gunakan **Subscribed** setelah monitoring dikonfirmasi, **Downloading** berdasarkan antrean, **Importing** ketika transfer selesai dan impor berlangsung, dan **Ready to watch** setelah episode terkait dapat dibuka. Tampilkan gangguan sumber terpisah dari status seri. Pertahankan angka episode agar episode lama tidak terlihat sebagai rilis baru.
5. **Unsubscribe.** Hentikan monitoring mendatang pada seri milik Complete. Tampilkan dampak pada semua season yang menunjuk seri yang sama. Biarkan transfer yang sudah berjalan selesai dan pertahankan media serta progres. Menonaktifkan fitur menjeda proses kelolaan sekaligus menyimpan konfigurasi untuk dilanjutkan nanti.
6. **Latar belakang.** Menutup jendela ke tray melanjutkan monitoring. **Quit** menghentikan pendamping secara tertib. Saat dibuka lagi, pulihkan antrean, periksa impor yang tertunda dan jalankan rekonsiliasi. Jelaskan perbedaan ini di Settings.

| Lokasi contoh | Arch Linux | Windows x64 |
| --- | --- | --- |
| Sumber milik klien | `/data/downloads/AniBase/` | `D:\Downloads\AniBase\` |
| Root akhir di kedua aplikasi | `/data/Anime/` | `D:\Anime\` |
| Video relatif ke root | `Example/Season 02/Example - S02E03.mkv` | `Example\Season 02\Example - S02E03.mkv` |
| Subtitle di sebelah video | `Example - S02E03.id.ass` | `Example - S02E03.en.srt` |

**Pemisahan folder.** Buat subfolder sementara dan selesai di folder kerja yang dikelola klien. Sonarr mengimpor ke root akhir dengan kategori khusus AniBase. Utamakan hardlink pada filesystem yang mendukung, sediakan kapasitas salinan lintas volume dan pertahankan sumber selama seeding. Pakai nama stabil `SxxEyy`, satu tingkat folder musim dan impor file subtitle yang cocok. [Panduan impor Sonarr](https://wiki.servarr.com/sonarr/quick-start-guide) · [Pengaturan Sonarr](https://wiki.servarr.com/sonarr/settings)

**Validasi.** Cocokkan root dengan `get_settings_library_paths()` memakai path kanonis, periksa izin dan volume. Tolak path tumpang tindih antara sumber Auto Import, folder kerja, Movie dan root anime kelolaan. Ulangi saat menyimpan Settings, restore, **Scan Now**, startup dan sebelum mendaftarkan seri. Tangani symlink, junction, perbedaan kapitalisasi dan drive yang dilepas. Bila root hilang, tangguhkan impor dan pertahankan data sampai kembali tersedia.

## 5. Proses lokal yang dikelola AniBase

### Paket pendamping

- **Sonarr v4.** Gunakan ZIP Windows x64 dan tarball Linux x64 resmi dengan versi tetap. Tempatkan seluruh runtime yang dibutuhkan di `tools/sonarr/`. Arahkan direktori data ke profil khusus, cegah browser pendamping terbuka, batasi API ke loopback dan koordinasikan pembaruan dengan updater AniBase. Uji dependensi dan autentikasi awal pada mesin bersih. [Distribusi Sonarr](https://sonarr.tv/) · [Direktori data](https://wiki.servarr.com/sonarr/appdata-directory) · [Konfigurasi proses](https://wiki.servarr.com/sonarr/environment-variables)
- **qBittorrent.** Targetkan build headless dengan WebUI API pada kedua platform di `tools/qbittorrent/`. Linux memakai `qbittorrent-nox`. Pada Windows, halaman resmi menawarkan installer. Ketersediaan artefak headless yang dapat didistribusikan harus dibuktikan. Uji build lokal dari sumber upstream yang dipin dengan GUI dimatikan dan WebUI aktif. Siapkan artefak Windows terverifikasi untuk builder Linux bila perlu. Hormati pemberitahuan penggunaan pertama pada versi yang dipilih. [Paket resmi](https://www.qbittorrent.org/download) · [Opsi build](https://github.com/qbittorrent/qBittorrent/blob/master/CMakeLists.txt) · [WebUI API](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29)
- **Alternatif bila Windows gagal.** Evaluasi Transmission Daemon yang didukung Sonarr dengan kriteria yang sama pada kedua OS. Putuskan satu klien setelah uji kelayakan, sebelum membangun UI yang bergantung pada detail klien. [Dukungan klien Sonarr](https://wiki.servarr.com/sonarr/supported) · [Transmission headless](https://github.com/transmission/transmission/blob/main/docs/Headless-Usage.md)

### Startup, isolasi dan shutdown

1. Usulkan pengelola proses di `anibase/desktop/` yang dipanggil dari jalur worker utama [main.py](../main.py) dan [tray_ui.py](../tray_ui.py). Pastikan hanya satu pemilik per profil dengan lock lintas proses. Lewati helper tray, reloader induk, Standard dan Complete yang belum diaktifkan. Jalankan persiapan di latar belakang agar startup UI tetap cepat.
2. Pisahkan biner di direktori instalasi dari data persisten di `USER_DATA_DIR/complete/` dengan subfolder untuk Sonarr, klien, status dan kredensial. Gunakan akun OS pengguna, izin privat dan direktori kerja eksplisit. Luncurkan executable berdasarkan path absolut, tanpa shell, dengan environment yang dibersihkan dari library PyInstaller. Cegah jendela konsol tambahan di Windows.
3. Bind API administrasi ke `127.0.0.1` sejak proses pertama. Pilih port terpisah yang tersedia dan tangani benturan saat bind. Buat kredensial acak per instalasi. Verifikasi identitas dan kesiapan proses sebelum menyerahkan konfigurasi. Jangan mengambil alih layanan pengguna yang kebetulan mendengarkan pada port bawaan. Bedakan koneksi admin lokal dari trafik peer BitTorrent.
4. Simpan rahasia milik AniBase melalui [crypto.py](../anibase/crypto.py) dan penulisan atomik privat. Akses konfigurasi dan database pendamping dibatasi ke pengguna OS karena aplikasi tersebut dapat menyimpan salinan kredensial sendiri. Kecualikan profil lengkap dari ekspor/restore, cache cleanup, log, Git, ZIP dan penggantian file updater. Gunakan [constants.py](../anibase/constants.py) untuk lokasi data dan [.gitignore](../.gitignore) untuk mode runtime proyek.
5. Siapkan klien, lalu Sonarr. Baca API versi dan skema konfigurasi. Buat atau perbarui hanya entri milik Complete untuk root, profil, penamaan, klien, kategori dan RSS. Uji klien dan feed, lalu periksa health. Simpan ID dan revisi konfigurasi sesudah setiap langkah terkonfirmasi. Saat restart, lanjutkan dari hasil pemeriksaan aktual agar konfigurasi parsial tidak menghasilkan duplikasi.
6. Saat terjadi crash, batasi restart dengan jeda bertahap dan sediakan **Retry**. Untuk Quit atau update, hentikan penerimaan aksi baru, tunggu batas aman impor, hentikan Sonarr lalu minta klien menyimpan antrean dan keluar. Verifikasi identitas proses sebelum penghentian paksa. Tunda update jika file masih terkunci. Uji pemulihan setelah listrik mati dan kegagalan saat konfigurasi berlangsung.

## 6. Langganan dan kontrak API

### Identitas seri

- Gunakan kunci sumber ber-namespace AniList atau MAL, identitas musim bila ada dan pemetaan yang sudah dikonfirmasi pengguna. Evaluasi snapshot [Kometa Anime IDs](https://github.com/Kometa-Team/Anime-IDs) untuk menjembatani ID AniList/MAL ke TVDB. Verifikasi hak distribusi data, tanggal snapshot dan cakupan judul baru. TVDB ID ini mengidentifikasi seri. Beberapa musim bisa berbagi ID yang sama.
- Validasi kandidat terhadap lookup Sonarr dan metadata judul, tahun serta musim. Kecocokan ID tunggal yang konsisten atau pilihan lama yang tervalidasi mengaktifkan satu klik. Judul fuzzy, remake, split cour, data hilang atau perbedaan tahun yang belum terjelaskan memerlukan konfirmasi di AniBase. Simpan keputusan untuk pemakaian berikutnya.
- Simpan relasi sumber, `tvdbId`, `seriesId`, folder dan revisi profil di penyimpanan privat terpisah dari pemetaan metadata dan antrean MAL. Sonarr menjadi acuan monitoring. Saat tautan terakhir dihapus, hentikan monitoring seri. Jika ada tautan lain yang masih aktif, jelaskan bahwa seri masih dipantau melalui tautan tersebut.
- Untuk serial lokal, pastikan folder tepat berada di root yang dipilih, cocok dengan seri dan memakai pola musim yang kompatibel. Uji penambahan dengan path seri yang sudah ada dan pemindaian episode lama sebelum mengaktifkan monitoring. Jangan memindahkan atau mengganti nama file lama. Blokir duplikasi folder ketika nama bertabrakan atau struktur bercampur. Sediakan pilihan folder tervalidasi di AniBase.

### Rute yang diusulkan

Gunakan modul `anibase/integrations/sonarr.py`, adapter klien dan `anibase/web/api/subscription_routes.py` yang didaftarkan melalui [routes_api.py](../anibase/web/routes_api.py). Semua operasi UI lewat `POST /api/subscriptions/...`, dibatasi `@host_only`, `@require_action_token`, JSON dan `Cache-Control: no-store`. Flask memakai `requests` dengan tujuan lokal tetap, `trust_env=False`, tanpa redirect, header `X-Api-Key` untuk Sonarr serta daftar operasi terbatas. Klien LAN tidak mendapat kontrol atau rahasia pendamping.

| Operasi AniBase | Perilaku | Jalur Sonarr relatif ke `/api/v3` |
| --- | --- | --- |
| `enable`, `retry` | Aktifkan atau perbaiki konfigurasi kelolaan, termasuk prioritas subtitle di profil kualitas. Baca skema versi terpasang dan validasi respons. | `/system/status`, `/rootfolder`, `/customformat`, `/qualityprofile`, `/config/naming`, `/config/mediamanagement`, `/downloadclient`, `/indexer`, `/health` |
| `lookup` | Temukan seri atau tampilkan kandidat bila perlu. | `GET /series/lookup?term=…` |
| `subscribe` | Pastikan seri ada sekali dan pantau episode mendatang. | `GET /series?tvdbId=…`, `POST /series` untuk seri baru, baca ulang. |
| `status` | Gabungkan monitoring, transfer, impor dan pemeriksaan file lokal. | `GET /series/{id}`, `/queue`, `/episode`, `/episodefile` sesuai kebutuhan. |
| `unsubscribe` | Hentikan pemantauan musim saat tautan aktif terakhir pada musim itu dilepas. Hentikan pemantauan seri saat seluruh musim dilepas. | `PUT /series/{id}` dan `PUT /episode/monitor`, lalu baca ulang. |
| `disable` | Jeda pendamping dan pertahankan profil. | Penghentian proses kelolaan secara tertib. |

Verifikasi skema dan status respons pada versi yang dipaketkan, termasuk perbedaan antara API v3 dan versi aplikasi v4. [OpenAPI](https://github.com/Sonarr/Sonarr/blob/main/src/Sonarr.Api.V3/openapi.json) · [Series editor](https://github.com/Sonarr/Sonarr/blob/main/src/Sonarr.Api.V3/Series/SeriesEditorController.cs)

**Pembuatan seri.** Backend memverifikasi kandidat terpilih terhadap hasil lookup dan revisi konfigurasi. Bangun payload dari data tepercaya. Uji bentuk minimal ini terhadap Sonarr v4 nyata di batch A.

| Tingkat payload | Field dan nilai |
| --- | --- |
| Seri | `title` dan `tvdbId` dari lookup, `rootFolderPath` dan `qualityProfileId` dari pilihan yang divalidasi. |
| Pemantauan seri | `seriesType=anime`, `seasonFolder=true`, `monitored=false`, `monitorNewItems=none`. Aktifkan pemantauan untuk musim terpilih setelah scan awal selesai. |
| Objek `addOptions` | `monitor=none`, `searchForMissingEpisodes=false`, `searchForCutoffUnmetEpisodes=false`. Pastikan Sonarr sudah mengosongkan `addOptions` sebelum menerapkan pemantauan. |

AniBase menerapkan pemantauan episode reguler pada musim terpilih. Saat Subscribe, episode yang sudah tayang tidak dipantau. Episode mendatang dan episode tanpa tanggal tetap dipantau pada musim tersebut. Sonarr menjalankan pengaturan awal lagi setelah disk scan dan baru kemudian mengosongkan `addOptions`. [Kebijakan monitoring](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Tv/EpisodeMonitoredService.cs) · [Penanganan scan awal](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Tv/SeriesScannedHandler.cs)

**Berlangganan kembali.** Cocokkan identitas seri yang sudah ada dan cek status tiap musim. Mengaktifkan kembali flag seri saja belum membuktikan kebijakan future untuk episode baru. Uji pembaruan monitoring dengan API versi yang dipin. Pastikan episode yang terlewat saat berhenti tidak otomatis menjadi backlog.

**Konkurensi dan pemulihan.** Batasi jumlah request aktif, ukuran respons dan waktu tunggu. Usulan awal 2 detik untuk koneksi, 8 detik untuk baca dan 20 detik untuk satu operasi. Hindari I/O Sonarr pada jalur sinkron startup, render halaman, transaksi SQLite atau lock scanner. Cegah klik ganda per koneksi dan TVDB ID. Verifikasi revisi sebelum mengirim dan sebelum menyimpan hasil. Jika respons hilang setelah POST, lakukan pencarian ulang berdasarkan TVDB ID sebelum mencoba lagi. Saat hasil masih meragukan atau penyimpanan lokal gagal setelah seri dibuat, tampilkan **Check status** dan pulihkan tautan tanpa menghapus seri.

**Status lokal.** Validasi lokasi seri terhadap root yang dipilih sebelum memeriksa disk. Folder kosong dan berkas sementara belum siap diputar. Bedakan episode lama yang sudah tersedia dari episode baru yang masih ditunggu. Klaim episode tertentu selesai memerlukan pencocokan episode dan file lokal. Jika belum ada bukti cukup, tampilkan status monitoring saja. Uji kasus Sonarr menyalin file besar, impor ulang dengan nama berubah, dan subtitle menyusul video.

### Antarmuka

Ikuti [aturan v2](../AGENTS.md) dan tinjauan `design-taste-frontend` sesuai §6. Batasi perubahan visual pada opsi Complete di Setup dan Settings, serta aksi sekunder pada Anime Detail dan External Anime. Gunakan navigasi Schedule yang ada. Pakai partial bersama, JS eksternal dan token `--v2-*`. Tampilkan status serta error dalam bahasa Inggris, dukung keyboard, pengembalian fokus, judul panjang dan keadaan sibuk. Uji empat tema, layar sempit dan reduced motion. Naikkan cache-buster setiap aset yang disentuh.

## 7. Build, distribusi dan pembaruan

**Dua edisi dari satu kode sumber.** Usulkan opsi builder `--edition standard|complete` dengan Standard sebagai default kompatibel. Teruskan pilihan ke builder Windows saat `--all-platforms`. Gunakan staging dan folder keluaran terpisah. Pertahankan nama ZIP Standard dan root internal berversi yang diharapkan validator. Contoh nama kandidat untuk Complete adalah `AniBase-v<version>-complete-arch-linux-x86_64.zip` dan `AniBase-v<version>-complete-win64.zip`.

| Area | Perubahan yang perlu dirancang |
| --- | --- |
| Masukan build | Manifest versi pendamping berisi platform, arsitektur, asal, SHA-256, lisensi, resep build dan sumber yang sesuai. Verifikasi sebelum ekstraksi aman. Tolak input hilang atau berbeda. Hindari fallback diam-diam dari Complete ke Standard atau source. |
| Aset | Tambahkan partial, CSS dan JS baru ke `REQUIRED_ASSETS`. Kedua builder memakai `validate_packaged_assets()`. Tambahkan validasi khusus Complete untuk manifest edisi, executable pendamping, dependensi, preset dan atribusi. Periksa [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [Sonarr](https://github.com/Sonarr/Sonarr) dan [qBittorrent](https://github.com/qbittorrent/qBittorrent). |
| Linux | [build_arch_linux.py](../scripts/build_arch_linux.py) memakai PyInstaller onedir dengan aset di `_internal/`. Salin pendamping sesudah pengemasan ke `tools/` di luar direktori internal. Periksa executable bit, library dinamis, ICU, dependensi native dan konflik lingkungan Qt. Uji Chromium App dan WebKit2GTK. |
| Windows | [build_windows.py](../scripts/build_windows.py) menyalin paket sumber, Python 3.12 embeddable, wheels dan launcher. Tambah pendamping ke staging sebelum validasi. Periksa PE x64, DLL dan runtime yang dibutuhkan. Uji WebView2, fallback browser, ACL, junction, drive berbeda dan file terkunci. |
| Validasi | Perluas [release_check.py](../scripts/release_check.py) dan validator kedua ZIP agar dapat memilih edisi secara eksplisit. Periksa ketiadaan profil, kunci, database dan data unduhan. Hitung ulang SHA-256 setiap ZIP dan verifikasi hasil ekstraksi updater. |

**Risiko updater lama.** [select_release_asset()](../anibase/desktop/updater.py) memberi skor berdasarkan platform. ZIP Standard dan Complete untuk OS yang sama dapat memperoleh skor identik. Pengguna v2.0.0 bisa menerima edisi yang salah bila keduanya berada pada rilis yang sama. Usulkan kanal publikasi terpisah untuk Complete sejak rilis pertama. Pertahankan kanal lama khusus Standard. Simpan edisi di manifest instalasi dan validasi sebelum memilih aset, menggunakan cache update, mengunduh dan mengekstrak. Instalasi lama tanpa manifest dikenali sebagai Standard. Tolak perpindahan edisi otomatis.

**Izin Linux setelah update.** `safe_extract_update_zip()` saat ini memulihkan izin eksekusi untuk `AniBase`, `tools/ffmpeg` dan `tools/ffprobe` saja. Tambahkan daftar eksplisit executable pendamping yang disetujui untuk Complete. Uji peluncuran kedua pendamping setelah ekstraksi melalui updater, termasuk saat profil berasal dari versi lama.

**Ukuran dan rollback.** Ukur ukuran ZIP, total hasil ekstraksi, jumlah entri, kebutuhan ruang sementara dan RAM ketika idle serta saat transfer. Batas updater saat ini 650 MiB terkompresi, 1.500 MiB hasil ekstraksi dan 25.000 entri. Jika paket melewati batas, evaluasi ukuran dan jalur update sebelum publikasi. Simpan snapshot konsisten profil pendamping setelah proses berhenti, lalu uji pemulihan biner beserta profil jika versi baru memigrasikan database. Pertahankan media dan riwayat pengguna.

## 8. Urutan implementasi setelah persetujuan

| Batch | Pekerjaan | Kriteria selesai |
| --- | --- | --- |
| A — Kelayakan | Uji feed publik dan pemetaan seri. Buktikan Sonarr dan klien headless dapat dijalankan terisolasi pada mesin bersih Linux dan Windows. | Pilih klien dan minimal satu preset yang lolos §2. Buktikan setup tanpa instalasi manual, API key pengguna atau dashboard eksternal. |
| B — Paket dan proses | Manifest edisi, staging, profil, startup, shutdown, isolasi dan pemulihan. | Standard berfungsi mandiri. Complete pulih setelah benturan port, restart dan crash tanpa menyentuh instalasi lain. |
| C — Konfigurasi | Persiapan otomatis, profil kualitas, RSS, klien, folder dan diagnosis. | Ulangi setelah kegagalan parsial tanpa duplikasi. Verifikasi pemisahan folder, penggunaan disk dan kebijakan seeding. |
| D — Langganan | Pemetaan ID, subscribe, status, unsubscribe, pemulihan dan kontrol v2. | Satu klik pada identitas pasti. Kasus ambigu meminta pilihan. Uji dua tab, respons hilang, monitoring ulang dan judul lokal. |
| E — Library | Watchdog, Auto Import, status impor, prioritas subtitle Indonesia lalu Inggris, play dan resume. | Satu episode pada seri dan musim yang tepat. Verifikasi ranking rilis, Spotlight, subtitle yang tersedia, playback, resume dan impor setelah restart. |
| F — Rilis | Build dari commit dan versi kandidat yang sama, dokumentasi pengguna, pemisahan kanal updater dan pengujian native. | Catat versi, checksum, hasil pengujian per OS dan bukti pemulihan. Publikasi memerlukan keputusan tersendiri. |

### Status implementasi Batch B, 22 Desember 2026

- Builder Linux dan Windows menerima `--edition complete`, `--companion-manifest` dan `--companion-source`. Standard tetap menjadi default. Manifest memuat `schema: 1`, `platform` (`linux-x64` atau `win-x64`), `files` berupa path relatif dan SHA-256, serta `components` untuk Sonarr dan qBittorrent. Tiap komponen mencantumkan `version`, `source`, `build_recipe` dan `license_file`. Semua berkas dan lisensi wajib tersedia di sumber lokal dan cocok dengan checksum sebelum staging. Builder tidak mengunduh versi pendamping secara dinamis.
- Paket Complete menaruh biner pada `tools/complete/` dan `edition.json` di root aplikasi. Profil, log, kunci terenkripsi dan persetujuan penggunaan pertama berada di data pengguna `complete/`. Startup berjalan hanya setelah aktivasi eksplisit. API administrasi diarahkan ke loopback. Proses yang diluncurkan AniBase dihentikan pada Quit. Monitor mencoba ulang setelah crash atau benturan port tanpa menghentikan proses lain.
- Updater memilih aset berdasarkan edisi yang terpasang dan memvalidasi marker, checksum serta executable bit saat ekstraksi Complete. Cache aset edisi lama diabaikan. `release_check.py` memvalidasi manifest pada folder Complete.
- Pengujian kode menggunakan biner sintetis untuk staging Linux dan Windows, pemulihan proses, benturan port, pemisahan edisi updater dan ekstraksi ZIP Linux. **Belum ada build Complete dengan biner Sonarr/qBittorrent nyata yang dipin pada workspace ini.** Karena itu kriteria startup nyata, restart nyata dan distribusi paket belum dinyatakan lulus. Uji native Windows dilewati; pengujian builder Windows di sini hanya memeriksa staging sintetis.

### Status implementasi Batch C, 1 Januari 2027

- **Settings → Automatic Downloads** tersedia di AniBase Complete. Pilih root anime yang sudah terdaftar, folder kerja yang terpisah, dan satu feed torrent RSS publik lewat HTTPS. Konfirmasi pemberitahuan qBittorrent untuk memulai. Settings menampilkan tahap setup, penyebab kegagalan dan opsi retry. **Pause** menghentikan kedua proses kelolaan sambil mempertahankan konfigurasi dan file.
- qBittorrent memakai WebUI loopback dengan kredensial yang dibuat AniBase, kategori `anibase`, serta subfolder `incomplete` dan `complete`. Batas rasio seeding ditetapkan ke 0 dengan aksi Pause dan file dipertahankan. Port forwarding otomatis dinonaktifkan. [API qBittorrent 5](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29)
- Sonarr memakai profil **AniBase Complete 1080p / 720p** tanpa upgrade otomatis. Sonarr mengimpor dengan hardlink jika folder ada pada volume yang sama dan hardlink didukung. Folder musim, penamaan `SxxEyy` dan impor subtitle `srt,ass,ssa` dikonfigurasi. Preferences dan restore mencegah folder kerja bertumpang tindih dengan library, Movie atau Auto Import. Pemeriksaan startup memvalidasi kembali folder aktif. [API Sonarr v4.0.20.3014](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Api.V3/openapi.json)
- Sonarr memvalidasi satu feed RSS saat konfigurasi dan retry. Pencarian otomatis dan interaktif dinonaktifkan untuk indexer ini. Feed diisi pengguna karena kandidat dari Batch A masih memerlukan penerimaan rilis. Konfigurasi yang terkonfirmasi disimpan per langkah sehingga retry dapat memakai root, profil, klien dan indexer yang sudah ada.
- Rute `POST /api/subscriptions/{status,preflight,enable,retry,disable}` memerlukan JSON, host lokal dan action token, serta mengirim `Cache-Control: no-store`. Preflight memeriksa akses tulis, hubungan folder setelah resolusi path, ruang tersedia, dan kesamaan volume. Setup berjalan di background.
- Uji native Linux dengan Sonarr 4.0.20.3014 dan qBittorrent 5.3.1 memakai profil sementara dan RSS sintetis di jaringan loopback terisolasi. RSS yang gagal bisa diperbaiki lewat retry. ID konfigurasi tetap sama ketika retry dan ketika aktif kembali setelah Pause. qBittorrent menghentikan torrent uji yang sudah lengkap dan mempertahankan file sintetisnya. Chromium memeriksa form, persetujuan, kegagalan feed, retry, status dan Pause pada empat tema dengan lebar 390 dan 1.440 piksel.
- Di Linux, 352 tes regresi lulus dalam proses utama dan 40 tes sinkronisasi, backup serta shutdown lulus dalam proses terpisah. Jika digabung, tes shutdown Batch B3 terkena mock `DeferredThread` dari modul riwayat yang tertinggal di antrean. Kegagalan yang sama muncul di commit awal `b3fa19a`.
- Uji native Windows dan penerimaan ZIP Complete masuk Batch F. Langganan seri dan pengujian transfer hingga impor dari paket tetap menjadi bagian Batch D sampai F.

### Status implementasi Batch D, 1 Januari 2027

- Detail anime lokal dan eksternal menampilkan **Subscribe** di AniBase Complete pada perangkat host. Halaman memakai ID AniList dan MAL dari metadata serta daftar pemetaan Kometa yang dibaca saat diperlukan dan disimpan sementara di memori. Sonarr memverifikasi seri dan musim. Pemetaan tunggal dengan judul dan metadata yang cocok bisa dipakai langsung. Jika hasil meragukan, pengguna mengonfirmasi seri serta musim dan dapat mencari lewat judul atau TVDB ID. Split cour dipantau pada cakupan musim TVDB yang dipilih. [Kometa Anime IDs](https://github.com/Kometa-Team/Anime-IDs)
- Tautan disimpan secara atomik di profil privat Complete. Retry membaca seri yang telah dibuat melalui TVDB ID. Status **Subscribed** memakai hasil baca ulang Sonarr. Untuk perubahan yang belum terkonfirmasi, **Check Status** melanjutkan rekonsiliasi. Sonarr memakai folder lokal yang sudah ada jika berada langsung di root yang dikelola dan memakai struktur `Season 01` serta nama episode `SxxEyy`. File lama dipertahankan.
- **Unsubscribe** melepas satu tautan pada musim. Tautan lain pada musim yang sama tetap berlaku. Resubscribe memilih episode mendatang berdasarkan waktu mulai monitoring yang baru. Aksi langganan tidak mengubah progres tontonan.
- Sebanyak 326 tes regresi terarah lulus. Uji Sonarr 4.0.20.3014 di Linux memakai SkyHook sintetis dengan jaringan terisolasi. Verifikasi mencakup folder lokal, dua musim, dua tautan pada satu musim, Unsubscribe, Subscribe ulang, dan isi file lama. Chromium memeriksa dialog detail lokal dan eksternal pada empat tema di lebar 390 dan 1.440 piksel, serta konfirmasi musim dan pengembalian fokus lewat Escape.
- Pengujian transfer, status impor dan playback masuk Batch E. Validasi paket Windows dan Linux masuk Batch F.

### Implementasi Batch E

- Profil **AniBase Complete 1080p / 720p** menyetarakan kedua resolusi dan mematikan prioritas terpisah untuk Proper dan Repack. Judul rilis dengan penanda eksplisit seperti `Sub Indo` mendapat 100 poin, dan `English Subs` mendapat 10. Resolusi 1080p mendapat 1 poin sebagai pembanding terakhir untuk skor bahasa yang sama. Rilis tanpa penanda tetap memenuhi syarat. Preferensi berlaku untuk kandidat yang tersedia bersama. Upgrade otomatis tetap mati. Penanda judul hanya petunjuk. [Pengaturan Custom Format Sonarr](https://wiki.servarr.com/sonarr/settings#custom-formats-2)
- Profil Complete yang sudah dikonfigurasi diperbarui di latar belakang menggunakan ID profil yang sudah dipakai seri. Setup baru dan **Retry** menerapkan aturan yang sama. Perubahan memelihara entri Sonarr milik profil Complete.
- **Check Status** memeriksa antrean Sonarr dan mencocokkan episode baru ke seri, musim, root, path, serta ukuran berkas. **Play Episode** muncul setelah file lokal lengkap dan bisa ditemukan oleh AniBase. Watchdog dan sinkronisasi awal memperbarui katalog serta Spotlight. Folder kerja Complete tetap terpisah dari sumber Auto Import.
- Player memilih subtitle dialog Indonesia lalu Inggris untuk episode pada musim yang terhubung ke Complete. Pemilihan mencakup subtitle embedded dan sidecar nama episode yang sama. Pemilihan manual dan pengaturan untuk mematikan subtitle tetap tersedia. Subtitle yang menyusul video dapat ditemukan pada pemuatan ulang player.
- Uji native Linux memakai Sonarr `4.0.20.3014`, qBittorrent-nox `5.3.1`, SkyHook dan RSS sintetis, serta peer di jaringan terisolasi. Dari tiga kandidat dalam satu sinkronisasi, Sonarr memilih **720p Sub Indo** di atas **1080p English Subs** dan **1080p** tanpa penanda. qBittorrent menyelesaikan transfer, lalu Sonarr mengimpor satu video dengan hardlink beserta sidecar `.id.srt` dan `.en.srt`. AniBase memilih `.id.srt`, mengindeks episode di Spotlight, dan masih melihat file yang sama setelah Sonarr dimulai ulang.
- Tes integrasi AniBase memverifikasi streaming, fallback Inggris, subtitle Indonesia yang datang belakangan, resume setelah restart, dan ketiadaan scrobble saat impor. Chromium memeriksa dialog di empat tema pada lebar 390 dan 1.440 piksel. Penerimaan dari paket Linux dan pengujian native Windows tetap dicatat di Batch F.

### Pengujian otomatis

- Tambah `tests/test_sonarr.py` untuk adapter dan route menggunakan server loopback tiruan, runtime sementara, kredensial sintetis dan permintaan bersamaan. Uji 401/403, 409, 429, 5xx, JSON tak valid, timeout, respons terlalu besar, retry aman dan kegagalan tulis.
- Perluas pengujian terkait di `test_settings_paths`, `test_external_anime`, `test_season_matching`, `test_data_sync_b3`, `test_watch_history`, `test_ass_subtitles` dan `test_subtitle_improvements`. Simulasikan rename atomik, hardlink, copy antardrive, subtitle yang tiba terlambat, event hilang, root dilepas, restart dan folder ganda. Pastikan subscribe dan impor tidak mengubah progres atau memicu scrobble.
- Periksa `test_arch_linux_build_m6`, `test_windows_build_m7`, `test_updater_build_b7`, `test_build` dan `test_desktop`. Buat fixture ZIP yang sengaja memuat berkas rahasia sintetis untuk membuktikan validator menolaknya. Jalankan pemeriksaan JS per file, keseimbangan kurung CSS dan tes browser yang relevan.
- Uji lifecycle pada tray, server dan helper. Simulasikan proses ganda, port dipakai aplikasi lain, profil terkunci, penghentian saat impor, secret di log dan konfigurasi rusak. Uji pemilihan ZIP dengan urutan aset dibalik dan cache update dari edisi lain.
- Pada batch F gunakan Python 3.12.x, pemeriksaan `scripts/release_check.py --project-only`, preflight kedua builder, build executable kedua edisi di checkout terisolasi, lalu validasi per edisi. Lingkungan studi memakai Python 3.14.10. Catat hasil cross-build terpisah dari hasil eksekusi native.

### Uji alur lengkap pada paket hasil ekstraksi

1. Mulai dari profil OS bersih tanpa instalasi Sonarr atau klien. Aktifkan fitur sekali dengan root lokal dan jalankan semua aksi dari AniBase. Uji ulang pada profil dengan aplikasi pendamping pribadi yang sudah berjalan.
2. Verifikasi metadata dari preset yang dipilih. Untuk transfer yang dapat diulang, pakai feed uji terisolasi dengan bentuk serupa, klip buatan sendiri, nomor episode yang dikenal Sonarr dan satu rilis kontrol di luar profil. Catat hasil sumber publik dan simulasi secara terpisah.
3. Klik **Subscribe** sekali, tunggu refresh awal, lalu terbitkan rilis uji baru. Ikuti jejak RSS, antrean, transfer, impor, pemindaian, subtitle dan playback tanpa pencarian manual atau menyalin file sendiri. Ulangi saat aplikasi diminimalkan ke tray.
4. Uji kehilangan jaringan, feed berhenti memperbarui, disk penuh, sleep, Quit, restart dan episode di luar jendela RSS. Catat tahap terakhir yang berhasil. Uji **Unsubscribe** sebelum rilis berikutnya.
5. Uji alur lengkap pada kedua OS dengan sumber yang disetujui untuk distribusi dan media yang boleh digunakan. Catat batas cakupan sumber serta bahasa subtitle yang benar-benar terverifikasi.

| Skenario paket | Linux x86_64 | Windows x64 |
| --- | --- | --- |
| Standard dan Complete nonaktif, library lokal offline | Belum diuji | Belum diuji |
| Complete bersih, proses terisolasi, aktivasi tanpa key manual | Belum diuji | Belum diuji |
| Feed publik kompatibel, pemetaan judul dan penanganan gangguan | Belum diuji | Belum diuji |
| Subscribe satu klik, seri lama, season ambigu, unsubscribe dan subscribe ulang | Belum diuji | Belum diuji |
| Transfer, seeding sesuai pilihan, impor satu kali, episode dapat diputar | Belum diuji | Belum diuji |
| ASS embedded, sidecar Indonesia, subtitle terlambat, video tanpa subtitle, resume | Belum diuji | Belum diuji |
| Tray, Quit, restart, feed terlewat, drive dilepas dan pemulihan | Belum diuji | Belum diuji |
| Update sesuai edisi, izin executable, perlindungan data dan rollback | Belum diuji | Belum diuji |

**Kriteria rilis.** Complete layak disebut siap pakai bila pengguna baru pada kedua OS bisa menyelesaikan setup sekali dan mengikuti seri yang didukung tanpa memasang alat tambahan, mengisi API key, atau membuka dashboard lain. Lampirkan bukti pengujian dan hasil tinjauan visual sebelum mengubah status M15.

## 9. Hasil Batch A

**21 Desember 2026 — lulus sebagian.** Sonarr dan qBittorrent dapat dijalankan dari hasil ekstraksi pada dua lingkungan uji. Pertahankan qBittorrent sebagai kandidat. Pencocokan langsung dari RSS masih terbatas. Normalisasi tambahan di laboratorium berhasil untuk sepuluh seri. Belum ada paket AniBase Complete atau perubahan builder.

### Uji proses dan API

| Pemeriksaan | CachyOS x86_64 | Windows x64 melalui Wine 11.23 dan Xvfb |
| --- | --- | --- |
| Sonarr 4.0.20.3014, `GET /api/v3/system/status` | `Sonarr` 200 | `Sonarr.Console.exe` 200 |
| qBittorrent WebUI, login lalu versi dan antrean | 204, v5.3.1, kosong | 204, v5.2.3, kosong |
| Sonarr `POST /api/v3/downloadclient/test` | 200 | 200 |
| Lookup PSYREN, tambah root dan seri sesuai §6 | 200, 201, 201 | 200, 201, 201 |
| Setelah refresh dengan `monitor=future` | S01E10–13 aktif | S01E10–13 aktif |

**Cara mengulang.** Gunakan profil aplikasi sementara dan jaringan terisolasi tanpa rute keluar. Jalankan Sonarr dengan `-data=<profil> -nobrowser` di Linux atau `/data=<profil> /nobrowser` di Windows. Gunakan `SONARR__SERVER__BINDADDRESS=127.0.0.1`, port 18382 dan API key acak. Atur alamat WebUI ke loopback sebelum menjalankan klien dengan `--profile=<profil> --webui-port=18381`. Uji sekali pakai memakai `--confirm-legal-notice` dan sandi sesi sementara. Pertahankan persetujuan pengguna saat distribusi. Verifikasi kedua listener API dengan `ss`. Port peer terpisah dari WebUI.

Gunakan skema dari `/api/v3/downloadclient/schema` dan `/api/v3/indexer/schema`. Uji klien dengan kategori `anibase`. Sajikan salinan XML melalui HTTP lokal dan respons [Skyhook PSYREN](https://skyhook.sonarr.tv/v1/tvdb/shows/en/471609) serta sembilan ID di bawah melalui HTTPS lokal dengan sertifikat uji khusus sandbox. Setelah menambahkan seri, cek `GET /api/v3/episode?seriesId=…`. Episode 1–9 dan tiga spesial PSYREN tidak dipantau. Episode 10 bertanggal 28 Desember dan 11–13 belum bertanggal. Tidak ada torrent ditambahkan, transfer atau seeding.

**Batas lingkungan.** Linux memakai libtorrent-rasterbar 2.1.3 dan sebagian library host termasuk Qt. Windows memakai paket pihak ketiga dengan libtorrent 2.0.13, Qt 6.10.3 dan runtime MSVC. Percobaan pertama di Wine berhenti dengan kode 3 sebelum WebUI aktif. Setelah `wineboot -u`, registrasi `rsaenh.dll` dan menunggu registry tersimpan, uji ulang berhasil termasuk dengan profil aplikasi baru. Langkah Wine hanya untuk laboratorium. Satu permintaan metadata besar mengalami reset saat replay. Pengulangan dengan HTTP/1.1 berhasil.

### Hasil indexer dan pemetaan

| Sampel tanpa akun | Hasil `POST /api/v3/indexer/test` pada kedua lingkungan | Keputusan |
| --- | --- | --- |
| [SubsPlease magnet](https://subsplease.org/rss) | 200, 50 magnet, 50 GUID unik, ukuran tercantum | Kandidat utama |
| [SubsPlease torrent](https://subsplease.org/rss/?t) | 200, seluruh 50 tautan menuju halaman Nyaa `/view/` | Jangan gunakan untuk unduhan langsung |
| [Shana Project](https://www.shanaproject.com/feeds/site/) | 400, ukuran konten tidak ditemukan | Tolak dengan validasi ukuran tetap aktif |

Sampel magnet mencakup 19 Desember 08.31 hingga 21 Desember 06.31 UTC. Kedua executable memberikan hasil identik pada `GET /api/v3/parse?title=…`. Nomor absolut dan resolusi cocok untuk 50/50 judul rilis, terdiri dari 18 versi 1080p, 16 versi 720p dan 16 versi 480p. Ada 18 pasangan judul dan episode. Hasil ini belum membuktikan ukuran sebenarnya, bahasa subtitle atau ketersediaan peer.

Secara terpisah, ambil 50 anime terpopuler AniList dengan `FALL 2026`, `RELEASING` dan `POPULARITY_DESC`. Sebanyak 39 memiliki tepat satu entri [Kometa Anime IDs](https://github.com/Kometa-Team/Anime-IDs) dengan pasangan AniList dan MAL yang cocok serta TVDB dan musim numerik. Sebanyak 11 belum terpetakan dengan syarat tersebut.

Untuk uji episode, tambahkan 10 seri pilihan dari feed ke Sonarr dan ulangi parse atas judul 1080p. Bandingkan TVDB, musim dan episode dengan jadwal Skyhook. **Hanya 3/10 cocok** pada kedua lingkungan tanpa sinkronisasi alias eksternal. Tujuh lainnya tidak menghasilkan pasangan seri dan episode. Hasil ini khusus sampel offline.

| Rilis | TVDB | Target | Judul asli sebelum dan sesudah sinkronisasi Sonarr |
| --- | ---: | --- | --- |
| PSYREN 09 | 471609 | S01E09 | Cocok |
| Dragon Ball Super - Beerus 11 | 473154 | S01E11 | Cocok |
| Black Clover 182 | 331753 | S02E12 | Cocok |
| Ao Ashi S2 12 | 407840 | S02E12 | Belum cocok |
| Hotel Inhumans S2 12 | 456463 | S02E12 | Belum cocok |
| Ace of Diamond Act II S2 24 | 273005 | S04E24 | Belum cocok |
| Kanata kara 12 | 475628 | S01E12 | Belum cocok |
| Kyoufu Collector 11 | 471316 | S01E11 | Belum cocok |
| Shinja Zero no Megami-sama to Hajimeru Isekai Kouryaku 11 | 472640 | S01E11 | Belum cocok |
| Saikyosoubi 12 | 459942 | S01E12 | Belum cocok |

### Uji ulang judul dan nomor episode

**21 Desember 2026.** Gunakan profil Sonarr baru, versi dan lingkungan yang sama. SHA-256 XML magnet identik dengan pengujian awal (`e69bc113f639d22c2a4548d531eb2b5893a84c2379f3f194560ed75bc0f8eab9`). Pertahankan sepuluh target di atas sebagai acuan independen. Delapan judul 1080p lain menjadi kontrol di luar katalog.

| Masukan ke `GET /api/v3/parse` | Linux | Windows via Wine |
| --- | ---: | ---: |
| Judul asli, tanpa alias eksternal | 3/10 | 3/10 |
| Judul asli, setelah `UpdateSceneMapping` | 3/10 | 3/10 |
| Judul kanonis dan SxxExx dari eksperimen AniList + Kometa + Skyhook | 10/10 | 10/10 |

1. Ambil [daftar pemetaan Sonarr](https://services.sonarr.tv/v1/scenemapping) dan sajikan salinannya melalui HTTPS lokal setelah pengukuran pertama. Jalankan `POST /api/v3/command` dengan `{"name":"UpdateSceneMapping"}`, tunggu `completed`. Kedua profil memuat 11.916 baris `ServicesProvider`. [TheXEM](https://wiki.servarr.com/sonarr/xem-guide) mengembalikan HTTP 403 saat mengambil `allNames` dan `havemap`. Hasil tahap kedua hanya mencakup sumber Sonarr.
2. Ambil ID AniList dari tiap seri Skyhook. Baca judul romaji, Inggris dan sinonim dari [AniList](https://graphql.anilist.co). Sertakan alias ASCII bila ID AniList, MAL dan TVDB sejalan dengan [Kometa](https://github.com/Kometa-Team/Anime-IDs). Gunakan judul Skyhook sebagai nama kanonis. Contoh sinonim AniList yang membantu adalah `Saikyosoubi` untuk ID 186541.
3. Bandingkan judul tanpa membedakan kapitalisasi, spasi dan tanda baca. Untuk sampel ini, samakan `of the` dengan `of` serta `Second Season`, `2nd Season` dan `Season 2` dengan `S2`. Alias bermusim menunjuk musim **TVDB dari Kometa**. Cocokkan nomor rilis dengan nomor dalam musim tersebut. Untuk judul tanpa penanda musim, cari nomor absolut di episode reguler Skyhook. Tolak ID, musim atau pasangan episode yang ambigu.
4. Contoh pembeda adalah `Black Clover 182` → S02E12 melalui nomor absolut dan `Ace of Diamond Act II S2 24` → S04E24 melalui nomor dalam musim TVDB. Rilis terakhir sudah memakai nomor berkelanjutan dalam musim 4. Menambahkan lagi offset 13 dari bagian kedua akan keliru.
5. Kirim salinan judul dengan nama kanonis dan SxxExx, pertahankan grup, resolusi, CRC dan ekstensi. Syarat lulus adalah tepat satu hasil dengan TVDB, musim dan episode yang sesuai target. Kedua platform memberikan hasil identik. Tidak ada kontrol yang dipetakan ke katalog uji.

**Batas hasil.** Angka 10/10 berlaku untuk masukan yang dinormalisasi di laboratorium. RSS bawaan tetap menerima judul asli. Sebelum mengandalkan hasil ini untuk langganan, uji cara meneruskan hasil pemetaan ke Sonarr dan identitas episode saat impor. Sampel ini belum mencakup penomoran yang dimulai ulang per bagian, alias non-ASCII tambahan atau seluruh katalog.

**Regresi offline.** Jalankan `.venv/bin/python -m unittest tests.test_m15_mapping -v`. [Eksperimen](../tests/test_m15_mapping.py) memakai [cuplikan katalog dan judul](../tests/m15_mapping.json) dengan episode relevan serta pembanding lintas musim. Tes mencakup sepuluh target, delapan kontrol dan konflik alias atau nomor absolut. Tes ini tidak menjalankan Sonarr atau menghubungi jaringan.

### Normalisasi sebelum sinkronisasi RSS Sonarr

Sonarr 4.0.20.3014 membaca feed pengujian di `http://127.0.0.1:18383/replay` melalui indexer bawaan Torrent RSS Feed. Adapter pengujian menerima snapshot SubsPlease yang sama, membatasi sampel ke 1080p, dan menjalankan pencocokan AniList, Kometa dan Skyhook dari uji sebelumnya. Adapter menyajikan judul kanonis dengan SxxExx untuk pasangan yang unik dan mempertahankan tanggal publikasi serta ukuran. GUID dan magnet diganti dengan nilai sintetis yang stabil. Sonarr memakai Torrent Blackhole untuk menyimpan magnet ke folder sementara dalam jaringan terisolasi.

| Skenario pada profil bersih | Linux native | Windows via Wine |
| --- | --- | --- |
| Judul asli, episode dipantau | 3 dari 18 rilis diambil, cocok untuk 3 dari 10 seri target | 3 dari 18 rilis diambil, cocok untuk 3 dari 10 seri target |
| Judul dinormalisasi, episode dipantau | 10 dari 10 rilis diambil | 10 dari 10 rilis diambil |
| Ulangi sinkronisasi feed yang dinormalisasi | 0 pengambilan tambahan | 0 pengambilan tambahan |
| Judul dinormalisasi, jadwal asli dan `monitor=future` | 0 episode lama diambil | 0 episode lama diambil |

Pada kedua platform, catatan `Grabbed` menunjuk ke 10 kombinasi TVDB, musim dan episode yang tercantum di atas. Delapan judul kontrol tersaring dari feed yang dinormalisasi. Simulasi tambahan di Linux memajukan tanggal tayang Skyhook tujuh hari pada profil baru. Dengan `monitor=future`, Sonarr mengambil 10 target dan melewati semuanya pada sinkronisasi kedua.

Untuk mengulang bagian RSS, jalankan `.venv/bin/python -m tests.m15_rss [snapshot.xml]` dan gunakan URL replay pada indexer di profil Sonarr sementara. Gunakan `--raw` untuk menyajikan judul asli. Jika snapshot tidak diberikan, adapter memakai judul dari fixture dan metadata sintetis. Atur Torrent Blackhole untuk menyimpan magnet, tambahkan seri target dari tabel, lalu jalankan `POST /api/v3/command` dengan `{"name":"RssSync"}`. Setelah perintah selesai, bandingkan catatan `Grabbed` dengan target per seri. Empat tes regresi mapping dan replay dapat dijalankan dengan `.venv/bin/python -m unittest tests.test_m15_mapping tests.test_m15_rss -v`.

Uji replay ini mencakup keputusan pengambilan Sonarr dan penulisan magnet ke disk. Pengujian transfer terpisah menggunakan magnet yang mengarah ke torrent berisi media sintetis.

### Transfer dan impor dengan media sintetis

**22 Desember 2026.** Uji memakai Sonarr 4.0.20.3014 dan qBittorrent-nox 5.3.1 di Linux. Pada Wine 11.23, executable Windows Sonarr dan qBittorrent-nox 5.2.3 menjadi target. Seeder awal dan klien verifikasi memakai qBittorrent-nox Linux pada kedua uji. Seluruh peer dan tracker berada dalam jaringan tanpa rute keluar.

FFmpeg menghasilkan gambar warna datar dan suara sinus selama 13 menit. Satu MKV 1080p berukuran 6.667.778 byte dipakai untuk sepuluh payload torrent uji, masing-masing dengan nama rilis asli dan infohash tersendiri. SHA-256 media uji adalah `f4b9068ba1f5b178863b2f27b5124b757d0154e9fc16726d80b37c3256250ed5`. Judul magnet RSS memakai hasil normalisasi Batch A. Jadwal historis memakai `monitor=all` hanya di profil uji dan batas minimum ukuran profil kualitas disetel nol agar klip sintetis diterima.

```bash
ffmpeg -f lavfi -i 'color=c=0x303050:size=1920x1080:rate=5' \
  -f lavfi -i 'sine=frequency=380:sample_rate=48000' -t 780 \
  -c:v libx264 -threads 4 -pix_fmt yuv420p -preset ultrafast \
  -c:a aac -b:a 64k clip.mkv
```

1. Tambahkan media ke seeder awal dan periksa verifikasi piece. Sajikan magnet, ukuran serta judul kanonis lewat Torrent RSS Feed. Jalankan `RssSync` dan periksa sepuluh torrent masuk melalui kategori `anibase`. Pada uji akhir, pakai antrean nonaktif, aktifkan force start dan tambahkan peer secara eksplisit melalui WebUI API untuk mengendalikan penemuan peer dalam jaringan uji.
2. Tunggu qBittorrent melaporkan progres 100 persen. Uji awal menunjukkan judul RSS yang benar masih bisa ditolak saat impor. Contohnya, nama berkas asli Ace of Diamond terbaca sebagai S01E24, sementara item yang diambil menunjuk S04E24. Klip lima detik juga ditolak sebagai sampel.
3. Cocokkan torrent dengan infohash dari feed. Gunakan `POST /api/v2/torrents/renameFile` untuk mengubah nama berkas tunggal di dalam qBittorrent sesuai judul kanonis dan SxxExx. Hilangkan karakter nama berkas yang ditolak Windows. Pertahankan infohash dan data piece. Jalankan `RefreshMonitoredDownloads` dan bandingkan riwayat `downloadFolderImported` dengan sepuluh target.
4. Setelah impor, hentikan proses seeder awal melalui `app/shutdown` dan tunggu proses keluar. Mulai klien verifikasi dengan direktori kosong dan arahkan ke satu-satunya seeder yang tersisa, yaitu qBittorrent target. Bandingkan SHA-256 setiap file hasil unduh ulang. Jalankan `RssSync` sekali lagi untuk memeriksa duplikasi.

| Pemeriksaan | Linux native | Windows via Wine |
| --- | ---: | ---: |
| Magnet diambil dari RSS dan selesai di qBittorrent | 10/10 | 10/10 |
| Impor dengan TVDB, musim dan episode yang tepat | 10/10 | 10/10 |
| File unduhan dipertahankan sesudah impor | 10/10 | 10/10 |
| File diunduh ulang dari target setelah seeder awal keluar | 10/10 | 10/10 |
| Pengambilan tambahan saat RSS disinkronkan ulang | 0 | 0 |

Ketiga salinan per episode, yaitu file qBittorrent, file library, dan unduhan klien verifikasi, cocok byte per byte dengan media uji. Klien verifikasi menerima total 66.677.780 byte per lingkungan dari target. Pemeriksaan inode host menemukan hardlink pada semua pasangan file unduhan dan library di filesystem uji, termasuk saat Sonarr dijalankan lewat Wine. Penamaan ulang berkas dan konfigurasi peer pada pengujian ini dijalankan oleh skrip laboratorium. Otomasi penamaan di aplikasi dan pengujian pada Windows native masih terbuka.

### Penamaan otomatis sebelum impor

**22 Desember 2026.** Prototipe Batch A memakai dua kategori. Proxy loopback mengarahkan permintaan Add dari Sonarr ke `m15-hold`. Sonarr membaca antrean `m15-ready`. Rencana penamaan disimpan sebagai JSON per infohash sebelum perubahan berkas. Worker menunggu verifikasi piece selesai dan membaca inventaris dari qBittorrent. Ia hanya mengirim `renameFile` untuk nama lama yang masih ada. Pada pemeriksaan berikutnya, worker memastikan nama tujuan sudah muncul dan ukuran tetap cocok sebelum memindahkan torrent ke `m15-ready`.

Tujuh torrent memuat satu video. Tiga torrent multifile memakai sampel Ao Ashi, Hotel Inhumans dan Ace of Diamond, masing-masing berisi video, subtitle Inggris sintetis dan `readme.txt`. Worker menormalkan nama video dan subtitle ke stem yang sama. Setelah nama berkas terverifikasi, worker mengubah nama folder induk dengan `renameFolder` dan nama tampil torrent dengan `rename`. Ia membaca ulang status dan inventaris sebelum promosi. README tetap tersedia di torrent. Seluruh isi video dan subtitle dibuat untuk pengujian. Semua input dan peer terbatas pada jaringan lokal terisolasi.

Uji RSS awal memasukkan sepuluh magnet ke kategori tahan. Beberapa magnet tetap dalam tahap pengambilan metadata, sehingga pengujian impor memakai RSS dengan referensi `.torrent` lokal. Harness menyediakan payload sintetis dan meminta qBittorrent memverifikasi piece hingga 100 persen. Penamaan berkas saja menghasilkan 8/10 impor di kedua lingkungan. Menambahkan penamaan folder induk menghasilkan 9/10. Log menunjukkan bahwa Sonarr masih membaca nama tampil torrent untuk Ao Ashi dan mengambil nomor episode yang keliru dari nama tersebut. Prototipe kemudian memeriksa nama tampil sebelum promosi.

Kode percobaan dan tes regresi tersedia di [m15_rename.py](../tests/m15_rename.py) dan [test_m15_rename.py](../tests/test_m15_rename.py). Jalankan `.venv/bin/python -m unittest tests.test_m15_mapping tests.test_m15_rss tests.test_m15_rename -v`.

Skenario restart menghentikan qBittorrent dan Sonarr setelah nama video Ace of Diamond berubah, saat subtitle dan folder masih memakai nama lama. Setelah keduanya aktif kembali, harness memuat ulang rencana dari disk. Pemeriksaan Sonarr sebelum promosi tetap menghasilkan nol impor. Worker meneruskan operasi yang tersisa berdasarkan inventaris qBittorrent. Ini menguji restart proses dengan profil yang sama dan penulisan state yang sempat selesai.

| Pemeriksaan akhir | Linux native | Windows via Wine |
| --- | ---: | ---: |
| Torrent tuntas yang tetap ditahan sebelum dan sesudah restart | 10/10 | 10/10 |
| Impor sebelum penamaan dan promosi selesai | 0 | 0 |
| Episode diimpor dengan TVDB, musim dan episode yang benar | 10/10 | 10/10 |
| Impor dari torrent multifile dan subtitle yang ikut terimpor | 3/3 | 3/3 |
| Pengambilan tambahan pada sinkronisasi ulang | 0 | 0 |

Sepuluh MKV dan tiga SRT cocok byte per byte dengan fixture. Ketiga README tetap di direktori unduhan. Sepuluh infohash tetap sama dengan progres 100 persen setelah impor. Pengujian akhir mengukur pemulihan penamaan dan impor dengan payload lokal yang sudah diverifikasi. Pengujian ini tidak mengukur ulang transfer magnet end-to-end.

### Identitas artefak uji

| Asal | SHA-256 |
| --- | --- |
| [Sonarr Linux x64 tar.gz](https://github.com/Sonarr/Sonarr/releases/tag/v4.0.20.3014) | `1fc48544b5a3401b2fc3df8d0642c1e6a73a28e41a351169edd9cd8f54770db5` |
| [Sonarr Windows x64 ZIP](https://github.com/Sonarr/Sonarr/releases/tag/v4.0.20.3014) | `40ffa15710d791e71ab787e152610602e4e0d9ce4c2316e3b618c3c3d265d2af` |
| [Arch qbittorrent-nox 5.3.1-1](https://archlinux.org/packages/extra/x86_64/qbittorrent-nox/) | `8b888efadcdc9dc00aca54906d2d1903a0745e5a6e107aff57e63020fdb5f802` |
| [Arch libtorrent-rasterbar 1:2.1.3-1](https://archlinux.org/packages/extra/x86_64/libtorrent-rasterbar/) | `68e8fe2bd13a9ace281d1423ab65e2145a1405628045696a81807702ec362752` |
| [gpslab Windows qbt-nox-5.2.3_2](https://github.com/gpslab/qbittorrent-nox-win-build/releases/tag/qbt-nox-5.2.3_2) | `f866ac1eab62f5d6f4f9222ccdb038bebecca9b690d72ad41f5fe10d92153646` |

**Syarat tersisa untuk menutup A.** Ulangi di Windows native dan Linux bersih, validasi dependensi, build headless dari sumber dan hak redistribusi. Uji TheXEM bila tersedia dan validasi cakupan pemetaan selama satu pekan rilis sesuai §2. Periksa pemulihan setelah penghentian paksa dan ulangi transfer magnet multifile dengan pelacakan peer yang stabil. Verifikasi ketentuan sumber, batas polling, bahasa dan akses langsung sebelum menetapkan preset. Jangan mengaktifkan langganan otomatis untuk kecocokan ambigu.
