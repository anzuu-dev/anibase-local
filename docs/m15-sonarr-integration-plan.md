---
type: plan
status: in-progress
date: 2026-12-21
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
baseline: f56d354
distribution: single-package-per-platform
platforms: [linux-x86_64, windows-x86_64]
---

# M15 — AniBase untuk langganan anime ongoing

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `plan` | `in-progress` | 2026-12-21 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

- **Aktivasi.** Pengguna host memilih **Release Source** dari Settings atau Subscribe, memilih library dan folder kerja, lalu menyetujui BitTorrent. Paket berisi dua pendamping. Saat aktif, Sonarr dan qBittorrent dikelola dari profil AniBase. Folder kerja dipisahkan dari Anime, Movies dan Auto Import. [Setup](../anibase/desktop/download_configuration.py) · [Lifecycle pendamping](../anibase/desktop/companions.py)
- **Episode mendatang.** Sonarr memantau seri tipe Anime pada musim yang sudah terkonfirmasi. **AniBase RSS** memakai Custom RSS atau preset SubsPlease yang dipilih. Sonarr menggunakan satu grup 720p/1080p, skor Indonesia +100, Inggris +10, 1080p +1 dan penalti paket −1.000. Custom Format batas 1,4 GB dan bonus mini-encode masih direncanakan di M17. [Profil Sonarr](../anibase/integrations/sonarr.py) · [M17](m17-archive-search-plan.md)
- **Episode yang hilang.** Dialog tersedia di detail lokal dan eksternal. Preview membedakan episode dimiliki, belum tayang, diproses dan hilang. Pengguna hanya dapat meminta episode yang memenuhi syarat dari adaptor **AniBase Episode Search** yang dikonfigurasi eksplisit. Instalasi RSS biasa tetap dapat berlangganan dan memantau episode mendatang. [M15.2](#m152) · [Adaptor](../anibase/desktop/episode_sources.py) · [Worker unduhan](../anibase/desktop/episode_downloads.py)
- **Impor dan playback.** Sonarr mengimpor ke folder seri. Watchdog memperbarui indeks. AniBase memvalidasi file impor dan `file_id` sebelum menautkan Play. Untuk episode terkelola, pemilihan awal trek mengutamakan subtitle dialog Indonesia, lalu Inggris. Preferensi bahasa manual dan opsi subtitle mati tetap berlaku. Pengunduhan berikutnya, Retry dan pergantian seri mengikuti validasi sumber, penyimpanan dan konteks langganan. [API langganan](../anibase/web/api/subscription_routes.py) · [Validasi playback](../anibase/web/indexed_media.py)
- **Status verifikasi.** Source M15.2 diuji di Linux dengan fixture, termasuk adaptor lokal dan kasus Retry halaman lanjutan. Verifikasi paket baru dan alur native Windows perlu bukti terpisah. Pengaturan adaptor arsip produksi di Settings masih berada dalam cakupan M17.

**Cakupan dan verifikasi.** Batch A mencatat studi kelayakan yang baru mencakup sebagian target. Batch E terverifikasi di Linux. Batch F untuk paket rilis ditunda. Karena verifikasi rilis belum lengkap, dokumen M15 berstatus `in-progress`.

**M15 awal.** Implementasi sampai [Batch E](#implementasi-batch-e) sudah masuk cabang `public` pada commit `bdd444d`. Alur langganan, transfer, impor, dan pemilihan subtitle diverifikasi di Linux dengan media sintetis. **Batch F untuk paket rilis ditunda**, termasuk build paket kandidat, uji native Windows, dan validasi updater. [Hasil Batch A](#9-hasil-batch-a) tetap menjadi catatan studi awal, termasuk uji Windows melalui Wine dan kandidat sumber RSS.

**M15.1** melanjutkan penyederhanaan Automatic Downloads. Batch E (`f449951`) mencakup aktivasi dari Subscribe. Batch F mencakup dialog langganan, progres episode dan Settings. Batch G menguji integrasi dari kode sumber di Linux dan memeriksa prasyarat kedua platform. Batch H menambahkan preset RSS yang dipilih sendiri oleh pengguna. Batch I mencocokkan rilis preset dengan langganan aktif sebelum Sonarr memprosesnya. Batch J menguji transfer, impor dan pemutaran melalui Chromium di Linux. Batch K menangani konflik penomoran saat impor dari preset.

**M15.2.** [M15.2 — unduh episode yang dipilih](#m152) mulai diterapkan pada `b769979`. Perbaikan Retry untuk halaman lanjutan RSS masuk pada `0940d27`, lalu tes regresi ditambahkan pada `5141a7b`. Saat audit ulang, JavaScript langganan dan template detail lokal serta eksternal di ZIP Linux v2.0.5 cocok dengan aset dari `0940d27` dan `5141a7b`. Pemeriksaan ini mencakup tiga aset tersebut. Verifikasi native Windows masih terbuka, dan pengaturan sumber pencarian produksi dicatat di [M17](m17-archive-search-plan.md).

## 1. Distribusi dan cakupan

Pengguna **AniBase** memilih satu preset uji atau memasukkan feed torrent RSS publik melalui HTTPS di **Subscribe** atau **Settings → Automatic Downloads**. AniBase memilih library tunggal dan menyiapkan folder kerja terpisah, proses lokal, akses API, profil kualitas dan konfigurasi RSS. Langganan memantau episode mendatang pada musim yang cocok.

**M15.1 Batch A — 1 Januari 2027.** Setiap paket rilis menyertakan Sonarr v4 dan qBittorrent headless. Layanan hanya berjalan setelah pengguna menyetujui pemberitahuan BitTorrent dan mengaktifkan Automatic Downloads. Pemutar, Auto Import, Schedule dan sinkronisasi MAL tetap dapat digunakan secara mandiri. Setup tersedia langsung di **Subscribe** atau melalui Settings. Pemilihan otomatis masih menunggu validasi sumber.

**Cakupan kode.** Detail anime lokal dan eksternal menyediakan langganan pada host. Bila format diketahui, aksi tersedia untuk TV, TV Short, ONA dan OVA. Langganan berlaku per musim TVDB untuk episode mendatang. Profil menerima 720p dan 1080p, dengan urutan subtitle Indonesia, Inggris, lalu resolusi sebagai pembanding skor bahasa yang sama. Upgrade otomatis dimatikan.

**Batas produk.** Target pertama adalah BitTorrent pada mesin lokal. Usenet, instalasi layanan sistem, server eksternal dan pemetaan volume lintas mesin ditunda. AniBase memprioritaskan penanda subtitle Indonesia lalu Inggris pada judul rilis. Player memeriksa track embedded dan sidecar yang benar-benar tersedia. Ketersediaan bahasa bergantung pada rilis, dan dukungan Bazarr dapat dinilai pada tahap terpisah. [Bazarr](https://www.bazarr.media/)

**Radarr** mengelola Movie dan mengharapkan folder per judul. `get_movies()` di [helpers.py](../anibase/web/helpers.py) membaca file langsung dalam `MOVIE_PATH`. Integrasi Radarr perlu desain tersendiri untuk path relatif, URL playback, riwayat, subtitle dan penghapusan. [Radarr](https://wiki.servarr.com/radarr) · [Struktur folder Radarr](https://wiki.servarr.com/radarr/faq)

## 2. Studi indexer untuk penggunaan tanpa akun

**[M15.1 Batch B — hasil validasi RSS](m15-1-batch-b-rss.md).** Belum ada preset yang lolos. Untuk pekan 25–31 Desember 2026, Sonarr mengenali 5 dari 13 episode uji pada judul asli. Eksperimen alias offline mengenali 11. Custom RSS tetap tersedia.

**M15.1 Batch C — pengelolaan sumber RSS, 1 Januari 2027.** Subscribe dan Settings memakai [daftar sumber yang sama](../anibase/desktop/rss_sources.py). Pada Batch C hanya **Custom RSS Feed** yang tersedia. Batch H menambah pilihan manual. Profil lama tetap memakai URL yang tersimpan.

- Setelah ada sumber yang lolos validasi Batch B, kedua formulir akan menawarkan **Automatic**, nama tiap penyedia, dan **Custom RSS**. URL preset ditentukan server. Saat pengguna memilih penyedia tertentu atau Custom RSS, AniBase hanya mencoba sumber itu.
- Saat setup **Automatic**, AniBase mendahulukan preset aktif yang masih terdaftar. Bila alamat gagal divalidasi atau Sonarr menolak konfigurasi indexer dengan HTTP 400, AniBase dapat mencoba preset berikutnya. Kegagalan DNS dan koneksi saat membaca konfigurasi indexer lokal mendapat satu percobaan ulang setelah satu detik. Respons HTTP 429 dari API Sonarr atau hasil penulisan yang tidak pasti menghentikan setup. Jika semua pilihan ditolak, konfigurasi lama yang sudah berhasil dipertahankan selama folder tetap sama.
- Sonarr menangani polling setelah aktivasi. Settings membaca daftar indexer dan laporan kesehatan Sonarr melalui loopback. Peringatan ditampilkan tanpa meneruskan isi diagnostik mentah. Status siap menunjukkan konfigurasi layanan. Ketersediaan episode, kecocokan judul dan bahasa subtitle tetap bergantung pada rilis.
- Uji Linux terisolasi dengan Sonarr `4.0.20.3014` dan salinan RSS lokal berhasil beralih dari feed yang ditolak ke feed yang diterima. Percobaan ulang mempertahankan ID indexer. Saat penggantian ditolak, satu indexer lama tetap aktif. Pengujian ini tidak mengunduh media. Jalankan tes regresi dengan `python -m unittest tests.test_rss_sources tests.test_sonarr tests.test_sonarr_subscriptions`.

**M15.1 Batch D — pencocokan seri, musim dan episode, 1 Januari 2027.**

- Di **Subscribe**, AniBase membandingkan judul asli, romaji, Inggris dan sinonim dari metadata. Bila pencarian pertama kosong, AniBase mencoba hingga tiga judul secara keseluruhan. Pencarian manual tetap memakai permintaan pengguna. Hanya pemetaan ID tunggal yang konsisten dan didukung judul yang dapat dipilih otomatis. Musim pertama juga memerlukan tahun yang cocok. Musim lanjutan memerlukan alias khusus untuk musim TVDB itu. Split cour atau hasil ambigu memerlukan konfirmasi.
- AniBase memeriksa konflik ID AniList dan MAL saat memakai tautan lama. Nomor atau ID episode ganda menghentikan perubahan monitoring. Episode yang sudah memiliki file dilewati saat aktivasi. Tombol putar hasil impor memerlukan nama file dengan akhiran ` - SxxEyy` yang sesuai dengan episode dan folder musim.
- Profil Sonarr revisi 2 menambahkan aturan **AniBase Episode Packs**. Penanda paket dan rentang episode yang dikenali mendapat skor −1000 sehingga skor total tetap di bawah minimum 0 meskipun subtitle dan resolusi mendapat nilai maksimum. Uji migrasi dari revisi 1 dan penerapan ulang mempertahankan ID profil serta ketiga ID dan skor format lama. Hanya satu aturan baru yang ditambahkan.

**Hasil uji Linux.** Sonarr `4.0.20.3014` berjalan di jaringan loopback dengan profil sementara. Uji RSS sintetis menggunakan Torrent Blackhole, ukuran 1,25 GiB per item dan magnet inert. Waktu tayang episode 9–12 digeser ke masa depan. Sonarr menolak episode 9 berlabel `[Batch]` dan paket `S01E11-E12` meski keduanya berlabel 1080p Sub Indo. Dari dua pilihan episode 10, hanya 1080p yang diambil. Sinkronisasi berikutnya menambahkan versi v2 dengan GUID baru. Riwayat tetap mencatat satu pengambilan dengan pengaturan AniBase `downloadPropersAndRepacks=doNotPrefer` dan upgrade nonaktif. Tanpa pengaturan tersebut, kontrol uji mengambil v2 juga. Uji ini tidak mengukur transfer atau impor media.

**Batas pemetaan RSS.** Pada [sampel mingguan](m15-1-batch-b-rss.md), API parse Sonarr mengenali 5/13 target dari judul asli di tiap resolusi. Dengan alias katalog dan penomoran absolut atau relatif yang dinormalisasi **dalam uji offline**, Sonarr mengenali 11/13. Keempat belas kontrol di luar katalog tetap tidak cocok. Dua judul yang belum dikenali adalah `Tantei wa Mou, Shindeiru. S2` dan `Zombie Sagashitemasu`. Custom RSS tetap dibaca langsung oleh Sonarr. AniBase menggunakan normalisasi judul saat Subscribe dan tidak menulis ulang isi feed pengguna.

Jalankan regresi dengan `python -m unittest tests.test_sonarr_subscriptions tests.test_sonarr tests.test_rss_sources tests.test_m15_mapping tests.test_m15_rss`.

**Pada studi Batch A**, SubsPlease menjadi kandidat melalui Torrent RSS Feed bawaan Sonarr. Shana Project gagal dalam pengujian ukuran konten. Batch H memisahkan preset pilihan pengguna dari sumber yang lolos untuk pemilihan otomatis.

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
4. **Batasi polling.** Sonarr menjadi satu-satunya penjadwal pembaruan RSS. Satu feed aktif per instalasi untuk semua langganan. Ikuti batas sumber, tangani 429, timeout, XML rusak dan respons HTML. Hindari retry bertubi-tubi. Sumber cadangan hanya boleh aktif jika telah lulus verifikasi dan tercakup dalam pilihan pengguna. Periksa identitas episode, antrean dan file sebelum peralihan.
5. **Pulihkan bila tertinggal.** Torrent RSS Feed Sonarr mendukung rilis baru dan tidak menyediakan pencarian. Setelah sleep atau keluar penuh, periksa rilis yang masih ada dalam jendela feed. Jika ada celah, bandingkan episode termonitor, antrean dan file lokal. Tampilkan **Possibly missed releases** serta opsi **Rescan Library** untuk impor yang sudah ada di disk. Episode yang sudah keluar dari feed membutuhkan sumber dengan kemampuan pencarian atau impor manual. [Implementasi Torrent RSS](https://github.com/Sonarr/Sonarr/blob/main/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssIndexer.cs) · [FAQ Sonarr](https://wiki.servarr.com/sonarr/faq)
6. **Putuskan kelayakan.** Jika kedua kandidat gagal, tampilkan **Source unavailable** dan pertahankan akses library. Tunda klaim langganan otomatis tanpa konfigurasi sampai ada sumber yang lolos. Feed sehat berarti bisa dibaca, sedangkan ketersediaan suatu judul memerlukan bukti terpisah.

## 3. Temuan dari checkout dan paket awal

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

1. **Aktivasi sekali.** Bila ada beberapa library, pilih tujuan episode. Pilih preset yang diizinkan atau masukkan satu feed torrent RSS publik melalui HTTPS. Konfirmasi pemberitahuan BitTorrent. Profil kelolaan memakai rasio seeding `0` dengan aksi Pause. File unduhan dipertahankan.
2. **Persiapan otomatis.** Settings menampilkan tahap pemeriksaan folder, proses, qBittorrent dan RSS. Jika salah satu tahap gagal, perbaiki input lalu pilih **Retry**.
3. **Subscribe.** Buka detail anime lokal atau eksternal, termasuk lewat Schedule. Satu klik cukup saat identitas seri dan musim cocok. Jika perlu konfirmasi, dialog menampilkan kandidat berdasarkan judul, tahun, TVDB ID dan musim.
4. **Pantau.** **Subscribed** berarti Sonarr telah mengonfirmasi monitoring. **Check Status** memeriksa antrean dan impor. **Play Episode** muncul ketika file sesuai dengan episode dan musim serta bisa dibuka dari library.
5. **Unsubscribe.** Hentikan pemantauan musim ketika tautan terakhir pada musim itu dilepas. File dan progres tetap tersedia. **Pause** di Settings menghentikan kedua layanan kelolaan dan menyimpan konfigurasi.
6. **Latar belakang.** Menutup jendela ke tray membiarkan layanan berjalan. **Quit** menghentikan pendamping. Saat dijalankan lagi, AniBase menyalakan pendamping yang masih aktif di profil dan menjalankan pemindaian library.

| Lokasi contoh | Arch Linux | Windows x64 |
| --- | --- | --- |
| Folder kerja otomatis | `/data/AniBase Downloads/` | `D:\AniBase Downloads\` |
| Root akhir di kedua aplikasi | `/data/Anime/` | `D:\Anime\` |
| Video relatif ke root | `Example/Season 02/Example - S02E03.mkv` | `Example\Season 02\Example - S02E03.mkv` |
| Subtitle di sebelah video | `Example - S02E03.id.ass` | `Example - S02E03.en.srt` |

**Pemisahan folder.** Buat subfolder sementara dan selesai di folder kerja yang dikelola klien. Sonarr mengimpor ke root akhir dengan kategori khusus AniBase. Utamakan hardlink pada filesystem yang mendukung, sediakan kapasitas salinan lintas volume dan pertahankan sumber selama seeding. Pakai nama stabil `SxxEyy`, satu tingkat folder musim dan impor file subtitle yang cocok. [Panduan impor Sonarr](https://wiki.servarr.com/sonarr/quick-start-guide) · [Pengaturan Sonarr](https://wiki.servarr.com/sonarr/settings)

**Validasi.** Cocokkan root dengan `get_settings_library_paths()` memakai path kanonis, periksa izin dan volume. Tolak path tumpang tindih antara sumber Auto Import, folder kerja, Movie dan root anime kelolaan. Ulangi saat menyimpan Settings, restore, **Scan Now**, startup dan sebelum mendaftarkan seri. Tangani symlink, junction, perbedaan kapitalisasi dan drive yang dilepas. Bila root hilang, tangguhkan impor dan pertahankan data sampai kembali tersedia.

### M15.1 Batch E — aktivasi dari Subscribe, 1 Januari 2027

- **Subscribe** dan **Settings** memakai pengaturan yang sama. Bila belum ada library, tambahkan di Settings. Satu library dipilih otomatis. Pilihan lama tetap dipakai jika tersedia. Setelah **Enable & Subscribe**, dialog yang masih terbuka melanjutkan ke pencocokan seri dan musim.
- **Download location** menyediakan pilihan folder kerja manual sebelum aktivasi. Bila kosong, AniBase merencanakan `AniBase Downloads` di samping library pada volume yang sama. Preflight hanya memeriksa lokasi. Setelah persetujuan dan validasi alamat RSS, proses setup membuat folder baru beserta `complete` dan `incomplete`. Folder bernama sama, symlink, lokasi lintas volume atau induk yang tidak dapat ditulis memerlukan pilihan manual. Kesalahan penyimpanan membuka bagian lokasi saat retry.
- Setup ulang mempertahankan folder yang sudah dipakai qBittorrent. **Pause** memindahkan penanda persetujuan dari `enabled.json` ke `notice-accepted.json`. Hanya `enabled.json` yang mengizinkan layanan mulai saat aplikasi dibuka. **Resume** tetap memerlukan tindakan pengguna pada host dengan token yang valid. Profil lama tanpa catatan persetujuan yang sah perlu mengonfirmasi sekali lagi.
- Pengujian Linux memakai Sonarr dan qBittorrent dari masukan rilis, profil sementara dan RSS sintetis dalam jaringan loopback. Uji mencakup penolakan sebelum persetujuan, pembuatan folder, aktivasi, jeda, pembukaan kembali saat dijeda dan aktivasi ulang dengan ID sumber daya yang sama. Validasi HTTPS diganti khusus di pengujian ini untuk mengarah ke server lokal. Tidak ada transfer media.

### M15.1 Batch F — status unduhan dan pengelolaan langganan, 1 Januari 2027

- **Subscribe** menampilkan judul dan panduan mencari tautan RSS. Saat aktivasi pertama, pilih sumber yang diizinkan dan setujui pemberitahuan BitTorrent. Bila status awal gagal dimuat di Settings, **Check Again** memeriksa ulang sebelum aktivasi tersedia.
- **Subscribed** menampilkan musim yang dipantau dan status episode. Saat episode mengantre, sedang diunduh atau diimpor, dialog meminta status setiap 8 detik selama tab terlihat. Persentase berasal dari ukuran total dan sisa unduhan yang valid di antrean Sonarr. Setelah transfer selesai, AniBase menunggu hasil impor dan pengindeksan sebelum menawarkan pemutaran episode baru. Episode sebelumnya tetap dapat diputar jika tersedia.
- **Unsubscribe** meminta konfirmasi sebelum menghentikan pemantauan. **Keep Subscription** membatalkan tindakan itu. File yang sudah ada tetap tersimpan dan langganan lain tetap berlaku.
- Uji Chromium di Linux memakai respons simulasi untuk memeriksa progres, peringatan, pembatalan dan pemutaran di empat tema. Uji ini belum mencakup transfer aktual dari paket rilis atau Windows native.

### M15.1 Batch G — verifikasi sebelum build, 1 Januari 2027

- Uji Linux menjalankan Sonarr `4.0.20.3014` dan qBittorrent-nox `5.3.1` dengan profil sementara di jaringan yang hanya memiliki loopback. Katalog SkyHook, RSS dan video 720p dibuat untuk pengujian. Hanya di lingkungan uji, pemeriksaan URL feed diganti agar Sonarr bisa memakai server lokal. qBittorrent mengunduh torrent privat lewat web seed lokal. Sinkronisasi RSS dan pembacaan antrean dipicu manual untuk mempercepat pengujian.
- Melalui API AniBase, pengguna uji memilih satu musim. Episode yang sudah tayang tetap tidak dipantau. Sonarr mengambil episode kedua sekali, mengimpornya dengan hardlink, lalu Watchdog mengindeksnya di Spotlight. Halaman player terbuka dan permintaan rentang byte menghasilkan HTTP 206 dengan isi sesuai video sumber. Impor tidak mengubah riwayat tontonan atau memicu scrobble.
- **Pause** menghentikan kedua layanan di tengah transfer. Sesudah **Resume**, permintaan pertama ke web seed dimulai dari offset 2 MiB. Identitas torrent, konfigurasi dan langganan tetap sama. Sinkronisasi ulang tidak mengambil episode yang sama.
- Sesudah transfer, qBittorrent mencapai `stoppedUP`. Keadaan ini bisa menyusul setelah episode siap diputar. Dua permintaan **Unsubscribe** berturut-turut mematikan pemantauan tanpa menghapus berkas di folder kerja maupun library. Streaming lokal tetap tersedia. FFmpeg berhasil mendekode seluruh trek audio dan video sebelum dan sesudah **Unsubscribe**.
- Dua kasus antrean diperbaiki dan diuji kembali. Peringatan sementara saat torrent menunggu peer tetap menampilkan progres jika Sonarr masih melacak unduhan dengan status sehat. Bila Sonarr menahan impor dengan peringatan atau kesalahan, AniBase menampilkan `blocked`. Video uji tanpa trek audio memicu kondisi ini. Respons untuk episode tersebut tidak memuat tautan putar atau rincian antrean privat. [Tes regresi](../tests/test_sonarr_subscriptions.py)
- `scripts/release_check.py --project-only` lulus 3 dari 3 pemeriksaan dengan 835 tes, 4 dilewati. Pemeriksaan `scripts.build_arch_linux --check --all-platforms` dan `scripts.build_windows --check` lulus dari Linux, termasuk masukan pendamping dan ketersediaan Zig. Uji launcher Windows memakai direktori sementara. Batch ini belum menguji Windows native, feed publik atau paket rilis hasil ekstraksi.

### M15.1 Batch H — preset RSS pilihan pengguna, 1 Januari 2027

Di **Subscribe** dan **Settings → Automatic Downloads**, pengguna host memilih satu sumber untuk semua langganan. Pilihan awal pada profil baru kosong. Pengguna dapat memilih salah satu dari tiga [feed magnet SubsPlease](https://subsplease.org/rss-feeds/) tanpa menyalin URL atau melanjutkan dengan **Custom RSS**. URL kustom lama tetap terpilih setelah pembaruan dan tetap tersimpan ketika pengguna pindah ke preset.

- **Batas penggunaan.** Preset berlabel *preview* hanya untuk pengguna yang memiliki izin memeriksa feed secara berkala serta mengunduh dan membagikan rilis. Dokumentasi yang diperiksa belum mengonfirmasi izin dan interval polling untuk distribusi massal. Daftar `APPROVED` tetap kosong. Mode **Automatic** dan perpindahan otomatis tidak mencakup preset uji. Sebelum rilis publik, tinjau kembali ketentuan operator dan hasil pengamatan mingguan. [Pengujian Batch B](m15-1-batch-b-rss.md) mencatat batas kecocokan judul.
- **Pemilihan.** Server memetakan ID ke alamat tetap dan menolak URL pengganti dari klien. Sonarr membaca satu feed setelah aktivasi. Pilihan gabungan memberi kesempatan membandingkan resolusi, sedangkan pilihan 1080p atau 720p hanya mengikuti satu resolusi. Ketersediaan episode dan bahasa subtitle bergantung pada rilis.
- **Pengukuran.** Pada 1 Januari 2027 pukul 08.54 UTC, ketiga permintaan HTTPS mengembalikan XML dengan HTTP 200. Pemeriksaan ulang pukul 09.00 UTC menghasilkan SHA-256 yang sama untuk setiap XML. Tiap feed memuat 50 entri dengan GUID unik, tag ukuran dan 50 magnet berbeda dengan format BTIH yang valid. Rentang tanggal publikasi sekitar 2 hari 10 jam untuk gabungan dan 8 hari 17 jam untuk tiap resolusi. Sampel singkat ini belum mengukur ketersediaan peer atau kelengkapan seri.
- **Uji Linux.** Sonarr 4.0.20.3014 dan qBittorrent 5.3.1 berjalan dengan profil sementara di jaringan loopback. XML disajikan ulang secara lokal dengan GUID dan magnet sintetis. Ketiga konfigurasi diterima dengan pemeriksaan ukuran aktif. Pergantian sumber, Pause dan Resume mempertahankan satu ID indexer. Tidak ada seri atau transfer media selama uji. Peringatan `IndexerSearchCheck` tetap masuk hitungan kesehatan umum, tetapi tidak memicu peringatan RSS. Masalah indexer lain tetap ditampilkan.
- **Regresi.** Jalankan `python -m unittest tests.test_rss_sources tests.test_sonarr tests.test_sonarr_subscriptions tests.test_settings_paths`. Chromium memeriksa profil baru, URL kustom lama serta preset tersimpan di empat tema pada lebar 320, 390, 768, 1024 dan 1440 piksel.

### M15.1 Batch I — pencocokan rilis anime, 1 Januari 2027

Untuk tiga preset SubsPlease, Sonarr meminta RSS ke [adapter lokal AniBase](../anibase/desktop/rss_bridge.py) pada `127.0.0.1:18983`. Adapter berjalan di dalam AniBase selama Automatic Downloads aktif dan berhenti saat Pause atau Quit. Tidak ada jadwal polling tambahan. Custom RSS tetap langsung ke Sonarr, termasuk bila pengguna mengetik URL yang kebetulan sama dengan preset.

1. **Konfirmasi langganan.** AniBase menyimpan alias dari metadata halaman bertanda tangan bersama pilihan seri TVDB dan musim. Perubahan ini mempertahankan ID langganan. Profil aktif Batch H dengan preset diperbarui saat startup. Langganan lama tetap bisa memakai judul dari Sonarr. Jika alias tambahan diperlukan, buat ulang langganan dari halaman dengan metadata yang sesuai. Tanggal mulai pemantauan akan diperbarui.
2. **Baca satu sumber.** Jalur lokal diturunkan dari kunci profil dan ID preset. Setiap permintaan memeriksa host, aktivasi dan preset tersimpan. Hanya URL HTTPS tetap yang diambil. Batas respons 1 MiB dan 200 entri, tanpa pengalihan. Entri tervalidasi disimpan dalam memori selama lima menit. Kesalahan sumber memberi jeda satu menit, HTTP 429 minimal 15 menit atau lebih lama sesuai `Retry-After`. XML tidak valid menghasilkan galat. Feed valid tanpa kecocokan memberikan satu entri status tanpa magnet pada domain `.invalid` agar deteksi ukuran Sonarr tetap berfungsi sebelum langganan pertama.
3. **[Cocokkan secara lokal](../anibase/desktop/rss_matching.py).** Judul harus cocok persis setelah normalisasi. Alias bermusim mengikuti musim TVDB terkonfirmasi. Judul umum memakai nomor absolut unik di seluruh seri. Misalnya, `Ace of Diamond Act II S2 - 25` menjadi S04E25 dan `Black Clover - 183` menjadi S02E13. Paket, cour terpisah, konflik identitas, episode lama, episode dengan file dan episode di luar pemantauan dilewati.
4. **Periksa hasil.** Sonarr harus mengembalikan ID seri dan tepat satu ID episode yang sesuai saat membaca judul kanonis. GUID, magnet, tanggal, ukuran, resolusi dan checksum tetap mengikuti sumber. Dalam satu respons, adapter menyaring pengulangan GUID, info hash dan episode per resolusi. Sonarr tetap memilih kualitas dan menangani riwayat lintas sinkronisasi.

**Hasil Linux dari kode sumber.** Pengujian memakai Sonarr 4.0.20.3014, profil sementara dan jaringan loopback. Katalog, metadata AniList dan XML disajikan dari salinan lokal dengan magnet sintetis. Langganan uji mengasumsikan musim yang sudah dikonfirmasi sebelum minggu pengamatan.

| Sampel 25–31 Desember 2026 | Judul asli | Eksperimen Batch B | Batch I | Kontrol diteruskan | Paket diteruskan |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1080p | 5/13 | 11/13 | 13/13 | 0/14 | 0/11 |
| 720p | 5/13 | 11/13 | 13/13 | 0/14 | 0/11 |

Nama Romaji dari AniList melengkapi `Tantei wa Mou, Shindeiru. S2` dan `Zombie Sagashitemasu`. Sinonim AniList juga diperlukan untuk `Saikyosoubi` pada profil uji. Kedua resolusi memuat 13 target yang sama. Hasil ini mengukur kecocokan sampel tersebut saja.

Ketiga preset lolos setup dengan qBittorrent 5.3.1 tanpa langganan. Perpindahan preset dan Pause/Resume mempertahankan satu ID indexer. Uji terpisah dengan Torrent Blackhole dan dua kali RSS Sync menghasilkan satu pengambilan 1080p dari dua resolusi, duplikat, dan revisi v2. Batch I belum menguji transfer atau impor nama file asli. Batch J menguji tiga pola nama dengan video sintetis. Preset tetap *preview* dan memerlukan pilihan pengguna.

Regresi tanpa jaringan menggunakan `python -m unittest tests.test_rss_matching tests.test_rss_sources tests.test_sonarr tests.test_sonarr_subscriptions tests.test_m15_rss tests.test_m15_mapping`. [Tes pencocokan](../tests/test_rss_matching.py) menggunakan katalog dan respons API simulasi. Uji Sonarr asli di atas dijalankan terpisah.

### M15.1 Batch J — Subscribe hingga pemutaran di Linux, 1 Januari 2027

**Hasil.** Dua dari tiga skenario sintetis selesai otomatis. Skenario ketiga berhenti saat verifikasi impor. Ketiganya berhasil melewati pencocokan judul RSS dan transfer. Angka ini menguji tiga pola penamaan, bukan estimasi persentase keberhasilan di katalog publik.

| Nama asli video setelah label grup | Target Sonarr | Impor otomatis | Hasil di AniBase |
| --- | --- | --- | --- |
| `Asahi no Eki - 02` | S01E02 | Satu hardlink di `Season 01` | Play Episode 2, video berjalan dan bisa digeser |
| `Asahi no Eki - 14` | S02E02 | Satu hardlink di `Season 02` | Play Episode 2, video berjalan dan bisa digeser |
| `Asahi no Eki Act II S2 - 02` | S04E02 | Ditahan karena nama asli dibaca sebagai S01E02 | `blocked`, tidak ada berkas di library |

**Cara uji.** Linux menjalankan kode sumber AniBase, Sonarr 4.0.20.3014, qBittorrent-nox 5.3.1 dan Chromium 159 dengan profil sementara. Dua namespace jaringan hanya terhubung satu sama lain. FFmpeg menghasilkan MKV H.264/AAC 1280 × 720 berdurasi 24 menit. qBittorrent kedua menyediakan data uji melalui BitTorrent. Tidak ada koneksi ke penyedia RSS atau peer publik.

1. Gunakan katalog SkyHook sintetis berjudul `Sunrise Station`. Siapkan satu musim untuk kasus pertama, dua untuk kasus kedua dan empat untuk kasus ketiga, dengan 12 episode per musim terdahulu. Pada musim target, episode 1 sudah tayang dan episode 2–3 dijadwalkan setelah langganan dimulai. Simulasikan pemetaan ID AniList ke seri dan musim, serta metadata judul Romaji pada halaman detail.
2. Tampilkan komponen Subscribe asli dalam halaman uji. Pastikan aktivasi tanpa persetujuan ditolak. Di Chromium, klik **Subscribe**, pilih preset 720p, setujui pemberitahuan dan klik **Enable & Subscribe**. Konfirmasikan musim bila diminta. Periksa melalui API Sonarr bahwa hanya episode 2 dan 3 yang dipantau.
3. Ganti pengambilan HTTPS dengan XML lokal berisi magnet sintetis. Muat ulang cache RSS uji, jalankan `RssSync`, berikan alamat peer lokal dan picu `RefreshMonitoredDownloads` untuk mempercepat uji. Catat episode yang diambil, kemajuan transfer dan status impor. Periksa episode yang benar-benar memiliki file di Sonarr dan isi folder library secara terpisah.
4. Untuk impor yang berhasil, bandingkan seluruh byte dengan sumber dan periksa hardlink. Verifikasi hasil Watchdog di Spotlight, HTTP 206 untuk 1.024 byte pertama dan dekode penuh audio serta video dengan FFmpeg. Pastikan tidak ada riwayat tontonan sebelum menekan **Play Episode 2**. Di Chromium, verifikasi resolusi, pertambahan waktu dan frame yang didekode setelah melompat ke detik 70.
5. Jalankan **Pause** dan **Resume** setelah impor. Periksa ID konfigurasi, langganan dan episode yang tersedia. Sinkronisasi ulang tidak boleh menambah pengambilan. Jalankan **Unsubscribe** dua kali dan pastikan monitoring berhenti, kedua file tetap ada dan streaming tetap dapat diakses.

**Perbaikan status.** Saat magnet belum mendapatkan metadata, Sonarr bisa melaporkan ukuran dan sisa nol. AniBase kini mempertahankan status antrean sampai tersedia bukti transfer selesai atau Sonarr menandai impor tertunda. Tes `test_magnet_metadata_is_not_a_completed_transfer` pada [regresi langganan](../tests/test_sonarr_subscriptions.py) mereproduksi kesalahan sebelum perbaikan dan memeriksa transisi dari antrean ke pengunduhan lalu impor.

**Pemulihan sekuel di laboratorium.** Pada uji ulang, Sonarr kembali menolak impor S01E02 untuk target S04E02. Skrip uji memverifikasi kecocokan infohash dengan ID unduhan pada riwayat dan antrean, ID seri dan episode serta kategori `anibase`. Torrent sudah berhenti setelah selesai dan hanya berisi satu MKV di folder kerja. Nama, ukuran dan isi file cocok dengan sampel yang dibuat. Skrip meminta qBittorrent mengubah nama file ke judul kanonis dari riwayat Sonarr melalui `torrents/renameFile`. Setelah konfirmasi nama dan pemeriksaan ulang isi file, dua kali pembaruan antrean menghasilkan satu impor S04E02. Pemutaran dan seek berhasil tanpa mengunduh ulang.

**Batas hasil Batch J.** Saat itu skrip uji melakukan perubahan nama dalam profil sementara. Batch K menambahkan pemulihan otomatis untuk kasus satu file yang terverifikasi. Uji Batch J tidak mencakup sumber publik, penemuan peer di internet, Windows native atau paket rilis.

**Regresi.** `scripts/release_check.py --project-only` lulus 3/3 di Linux. Dari 847 tes yang dijalankan, 4 dilewati. Uji transfer native dan pemutaran Chromium di atas dijalankan terpisah.

### M15.1 Batch K — pemulihan impor otomatis, 1 Januari 2027

**Cakupan.** Saat pengguna mengaktifkan preset SubsPlease, AniBase dapat memperbaiki konflik penomoran satu episode MKV di folder kerja. Pemeriksaan berlangsung di latar belakang tanpa perlu membuka halaman anime. Sonarr tetap mengimpor file ke library. Custom RSS, Auto Import dan file di library tidak ikut diubah oleh pemulihan.

1. [Adapter RSS](../anibase/desktop/rss_bridge.py) mencatat hingga 512 kecocokan terbaru untuk preset dalam `rss-matches.json` di profil pendamping. Catatan lokal berisi infohash, nama rilis asli, judul kanonis, ID seri dan ID episode. Tidak ada URL magnet atau kredensial. Jika catatan tidak tersedia, AniBase membiarkan impor tertahan.
2. [Pemeriksaan antrean](../anibase/desktop/import_recovery.py) dijadwalkan setiap 30 detik selama layanan aktif. Hanya peringatan tunggal Sonarr tentang episode yang tidak ditemukan dalam rilis yang diambil yang memenuhi syarat. AniBase memeriksa satu baris antrean dan satu pengambilan untuk infohash tersebut, ID seri dan episode, klien, indexer, waktu berlangganan dan lokasi file. Pencocokan RSS dan pemeriksaan parser Sonarr dijalankan ulang terhadap langganan aktif. Episode harus masih dipantau dan belum memiliki file.
3. [Klien qBittorrent](../anibase/integrations/qbittorrent.py) memeriksa kategori `anibase`, status `stoppedUP`, penyelesaian 100%, satu file, ukuran, folder dan nama. Hanya nama aman di direktori `complete` yang diproses. Symlink, hardlink yang sudah ada, beberapa file, nama tujuan yang sudah terpakai dan konflik identitas tetap memerlukan pemeriksaan. Tidak ada pemindahan atau penghapusan langsung oleh AniBase.
4. AniBase meminta `torrents/renameFile`, membaca ulang daftar file, memeriksa identitas file pada disk dan meminta Sonarr memperbarui antrean. Jika konfirmasi terputus, pemeriksaan berikutnya melihat keadaan sebenarnya. File yang sudah berubah nama tidak diganti lagi. Tombol **Play Episode** baru tersedia sesudah Sonarr mencatat hasil impor yang valid dan file ditemukan di library.

**Uji Linux.** Gunakan langkah Batch J dengan dua peer lokal, video sintetis dan profil sementara. Setelah status pertama `blocked`, hentikan pemicu pembaruan antrean dari skrip uji. Pantau perubahan melalui API dan pemutar Chromium. Dalam pengujian S04E02, nama asli `Asahi no Eki Act II S2 - 02` sempat ditafsirkan sebagai S01E02. Pemulihan otomatis menghasilkan tepat satu file `Season 04/Sunrise Station - S04E02.mkv`. Byte sumber dan hasil impor identik, hardlink terverifikasi, Spotlight menemukan seri, dan video tetap berjalan sesudah seek ke detik 70. Sinkronisasi ulang tidak menambah unduhan.

| Skenario uji Linux | Hasil |
| --- | --- |
| Alias S01E02 dan nomor absolut 14 → S02E02 | Keduanya tetap diimpor langsung dan bisa diputar |
| S04E02 dengan konflik musim | Dipulihkan otomatis, satu impor dan satu pengambilan |
| Pause saat tertahan lalu Resume | Profil dan langganan tetap sama, impor S04E02 berhasil setelah layanan aktif kembali |
| Respons WebUI sengaja diputus sesudah perubahan nama | Satu permintaan ganti nama, pemindaian antrean Sonarr berikutnya menyelesaikan impor dan video bisa diputar |
| Nama tujuan sudah dipakai | Kedua file tetap utuh, library kosong dan status tetap `blocked` |

**Batas uji.** Pemeriksaan konflik bergantung pada format peringatan Sonarr 4.0.20.3014. Batch K hanya memeriksa antrean yang muat dalam 100 baris. Audit berikutnya memperluas batas ini. Pengujian ini memakai qBittorrent-nox 5.3.1 dan sumber simulasi. Windows native, paket rilis dan feed publik belum diuji.

**Regresi.** Pemeriksaan `scripts/release_check.py --project-only` lulus 3/3 dengan 857 tes dan 4 dilewati. [Tes pemulihan impor](../tests/test_import_recovery.py) mencakup kegagalan identitas, pemberhentian langganan, respons yang hilang, ukuran berkas, konflik tujuan, symlink, hardlink dan beberapa berkas. Jalankan `python -m unittest tests.test_import_recovery tests.test_rss_matching tests.test_sonarr_subscriptions tests.test_sonarr`.

### M15.1 Audit lanjutan — langganan dan status impor, 1 Januari 2027

**Temuan.** Menutup dialog saat Sonarr masih memindai seri baru dapat meninggalkan langganan di tahap `adding`. Pada uji lain, episode sudah ada di library tetapi dialog tetap menampilkan “Waiting for new episodes”. Langkah **Check Status** dalam uji sebelumnya menyamarkan masalah kedua.

- [Pemantau layanan](../anibase/desktop/companions.py) memeriksa perubahan yang tertunda saat layanan dimulai dan setelah pengguna mengonfirmasi tindakan. [Pemulihan langganan](../anibase/desktop/subscriptions.py) hanya melanjutkan perubahan dengan ID seri Sonarr yang sudah tersimpan, revisi konfigurasi yang sesuai, profil kualitas yang benar dan folder yang terverifikasi. Waktu awal langganan tetap dipakai. Pekerjaan latar belakang tidak pernah membuat seri baru. Jika identitas berubah atau ID belum tersimpan, gunakan **Check Status** untuk memeriksa ulang.
- [Dialog](../static/js/subscriptions.js) memeriksa status selama terbuka dan terlihat. Pemeriksaan berhenti saat pengguna mengonfirmasi pembatalan langganan. Respons lama tidak boleh menutup konfirmasi. Setelah gangguan koneksi, dialog mencoba lagi dengan jeda yang bertambah hingga 60 detik. Pembaruan otomatis hanya membaca status.
- [Pembacaan antrean](../anibase/integrations/sonarr.py) mencakup hingga 10 halaman berisi masing-masing 100 entri. Pemulihan impor dilewati jika jumlah entri berubah saat dibaca, halaman tidak lengkap, ID berulang antarhalaman, identitas unduhan ambigu atau antrean melebihi 1.000 entri. Dialog menampilkan nomor episode terbaru dalam season terpilih dan mempertahankan tautan episode sebelumnya yang sudah bisa diputar.

**Uji ulang Linux.** Gunakan profil sementara dan video sintetis seperti pada Batch J. Tutup dialog segera setelah memilih season, tunggu status aktif di profil tanpa membuka dialog, lalu buka kembali. Pada percobaan lain, biarkan dialog terbuka. Picu sinkronisasi RSS untuk mempercepat uji dan hentikan pemicu pembaruan antrean begitu impor tertahan. Tunggu **Play Episode 2** tanpa menekan **Check Status**. Nomor absolut 14 masuk sebagai S02E02 dan konflik S04E02 pulih otomatis. Keduanya dapat diputar di Chromium dan pemutaran berlanjut setelah berpindah ke detik 70. Pause, Resume dan Unsubscribe mempertahankan file. Simulasi gangguan koneksi dan respons terlambat pada dialog lulus di keempat tema pada lebar 390 dan 1440 piksel.

**Regresi.** Sebanyak 96 tes terarah lulus. Pemeriksaan `scripts/release_check.py --project-only` lulus 3/3 dengan 865 tes, termasuk 4 yang dilewati. Uji ini belum mencakup feed publik, paket rilis atau Windows native.

### M15.1 Audit feed publik dan pemulihan transfer, 1 Januari 2027

**Sampel publik.** AniBase membaca tiga preset SubsPlease satu kali per URL dengan pembaca RSS aplikasi. Ketiganya mengembalikan 50 entri valid. Pengujian mengganti GUID dan magnet dengan pengenal sintetis sebelum memutar ulang setiap feed di Sonarr 4.0.20.3014 dalam jaringan terisolasi. Katalog Sonarr memakai salinan metadata lokal. Status tayang dan alias diperiksa melalui AniList. Data uji mencakup 13 target dalam [sampel pekanan](../tests/m15_1_week.json) serta dua seri tambahan yang masih tayang. Waktu awal langganan uji ditetapkan pada 24 Desember 2026.

| Preset | Rentang tanggal RSS (UTC) | Cocok langsung di Sonarr | Cocok melalui AniBase | Episode lain dilewati | Paket dilewati |
| --- | --- | ---: | ---: | ---: | ---: |
| Semua resolusi | 29 Des – 1 Jan | 0 | 2 | 14 | 34 |
| 1080p | 23 Des – 1 Jan | 5 | 13 | 21 | 16 |
| 720p | 23 Des – 1 Jan | 5 | 13 | 21 | 16 |

Angka tiap baris menghitung entri dalam feed itu. Episode dapat muncul di beberapa feed. Keempat seri berstatus `RELEASING` yang memiliki target dalam sampel 720p dan 1080p cocok dengan season dan episode yang diharapkan. Hasilnya mencakup Detective Conan S34E39 (nomor absolut 1225), Rilakkuma S01E38, Star Detective Precure! S01E47 dan Dragon Ball Super: Beerus S01E12. Mengulangi pengujian dengan waktu langganan sesudah entri terbaru menghasilkan nol unduhan lama.

**Batas cakupan.** Nia Liston dan From Far Away tidak memiliki episode di sampel tersebut. Dalam uji terpisah, langganan mulai 1 Januari 2027 dengan entri sintetis berjudul `Kyouran Reijou Nia Liston` dan `Kanata Kara` menghasilkan S01E13 untuk masing-masing seri pada 720p dan 1080p. S01E12 dilewati. Simulasi ini menguji pencocokan judul dan batas waktu langganan. Ketersediaan episode pada feed publik belum dapat dipastikan.

**Perubahan.** Jika tanggal tayang belum tersedia, AniBase memeriksa tanggal publikasi RSS untuk mencegah episode lama ikut terambil. Tanggal langganan yang rusak hanya menghalangi langganan terkait. Dialog menampilkan jadwal Sonarr dalam zona waktu perangkat jika tersedia. Jadwal dapat berbeda dari AniList dan waktu rilis file. Kegagalan pemeriksaan preset dan pembatasan permintaan ditampilkan dari hasil pemeriksaan terakhir tanpa menghubungi penyedia setiap kali dialog diperbarui.

**Transfer Linux.** Dengan dua qBittorrent 5.3.1 dan video sintetis, hentikan transfer di tengah lalu lanjutkan. Pada uji ini transfer berhenti pada 28%, menunggu peer, lalu selesai dan dapat diputar. Simulasikan juga respons hilang setelah permintaan ganti nama diterima. AniBase memeriksa ulang daftar file serta identitas dan ukuran file di disk sebelum meminta Sonarr memperbarui antrean. Hanya satu permintaan ganti nama dikirim. Jika nama tujuan sudah dipakai, kedua file tetap utuh dan impor tetap tertahan.

**Putus koneksi.** Pada uji terpisah, antarmuka jaringan menuju satu-satunya peer lokal dimatikan selama empat detik. Percobaan awal melewati batas waktu skrip saat unduhan sudah berlanjut hingga 83%. Pada uji ulang dengan batas waktu lebih panjang, transfer tertahan pada 26% selama sekitar dua menit. Setelah peer tersambung kembali, unduhan selesai tanpa memulai ulang aplikasi. Pemulihan impor menghasilkan satu S04E02 yang identik dengan sumber. Tombol Play muncul otomatis dan video tetap berjalan setelah seek ke detik 70. Waktu sambung ulang bergantung pada ketersediaan peer.

**Regresi.** Sebanyak 101 tes terarah lulus dengan pengujian browser aktif. Pemeriksaan proyek lulus 3/3 dengan 870 tes, termasuk 5 yang dilewati pada konfigurasi standar. Untuk mengulangi tes dialog dengan Playwright, jalankan `ANIBASE_BROWSER_TESTS=1 python -m unittest tests.test_sonarr_subscriptions.SubscriptionBrowserTests`. Gunakan `PLAYWRIGHT_EXECUTABLE_PATH` untuk memilih Chromium yang sudah terpasang. Uji empat tema di lebar 390 dan 1440 piksel juga lulus, termasuk peringatan feed dan pemulihan setelah gangguan sementara.

### M15.1 Batch 2 — batas episode baru untuk semua RSS

Custom RSS sekarang diperiksa lewat adapter loopback yang sama dengan preset. AniBase meminta Sonarr mencocokkan judul Custom RSS ke satu episode reguler dari season aktif. Entri harus punya tanggal publikasi, ukuran, dan tautan torrent. Kedua jalur menahan rilis yang terbit sebelum Subscribe atau memiliki tanggal tayang sebelum Subscribe. Jika waktu tayang belum tercatat, waktu publikasi RSS menjadi acuan. Entri yang sudah memiliki file dan paket episode dilewati.

Saat profil lama diperbarui, AniBase menonaktifkan indexer langsung sebelum menyalakan klien unduhan, lalu mengubah URL indexer yang sama ke adapter lokal. Jika sumber lama tidak dapat diaktifkan dengan filter, unduhan dijeda dan konfigurasi disimpan untuk Retry.

Pada replay Linux dengan Sonarr 4.0.20.3014, dua sinkronisasi RSS menuju Torrent Blackhole mengambil episode 1 dan 2 pada konfigurasi langsung. Melalui adapter, preset, Custom RSS, dan upgrade indexer lama masing-masing hanya mengambil episode 2 satu kali. Episode 1 sudah dipantau di katalog sintetis, tetapi tanggal tayangnya lebih lama dari Subscribe. Pada replay Subscribe ulang, Sonarr mempertahankan ID seri dan hanya mengambil episode 3 setelah melewati dua episode sebelum batas baru.

### M15.1 Batch 3 — respons dialog dan pemulihan

Pembacaan status dan pencarian seri tidak lagi mengambil kunci operasi Subscribe, Unsubscribe, Pause, atau Setup. AniBase membatasi pembacaan serentak dan mengabaikan hasil yang sudah kedaluwarsa ketika konfigurasi atau langganan berubah selama pemeriksaan.

Dialog Subscribe dapat langsung dibuka. Pemeriksaan yang sudah tidak relevan dibatalkan saat dialog ditutup atau pengguna memulai tindakan lain. Pesan membedakan sumber rilis yang bermasalah, transfer yang tertahan, impor yang gagal, dan folder library yang tidak tersedia. Tindakan menuju Settings atau Library Folders muncul sesuai kondisi yang dilaporkan.

Tes konkurensi menahan respons Sonarr dan memverifikasi bahwa API Pause menerima permintaan dengan HTTP 202. Chromium memverifikasi respons terlambat, konfirmasi Unsubscribe, navigasi keyboard, dan tampilan status pada empat tema di lebar 320, 390, dan 1440 piksel.

### M15.1 Batch 4 — daftar langganan di Settings

**Settings → Automatic Downloads → Subscriptions** menampilkan judul, season, dan status langganan yang tersimpan. **Check Status** memeriksa satu entri dan menawarkan **Play Episode** setelah file terverifikasi di library. Daftar tetap terlihat ketika layanan dijeda. **Unsubscribe** meminta konfirmasi dan mempertahankan file serta riwayat tontonan.

Daftar dibaca dari profil lokal. Pemeriksaan Sonarr dilakukan saat pengguna memeriksa satu entri. Referensi bertanda tangan mengikat tindakan ke satu tautan sehingga dua langganan pada season yang sama dapat dikelola terpisah. Jika tautan dibuat ulang setelah Unsubscribe, referensi lama perlu diperbarui.

Uji Resume menemukan bahwa proses qBittorrent bisa berjalan sebelum WebUI mulai menerima koneksi. Setup kini memberi percobaan login ulang hingga 10 detik ketika WebUI belum dapat dijangkau. Penolakan login tetap langsung dilaporkan.

**Uji Linux.** Sonarr 4.0.20.3014 dan qBittorrent-nox 5.3.1 memakai profil sementara, RSS sintetis, dan web seed lokal di jaringan terisolasi. Satu episode 720p selesai ditransfer dan Sonarr mengimpor salinan yang identik dengan sumber. Chromium membuka file itu dari daftar Settings, memutar video setelah seek ke detik 70, dan menyimpan progres pada ID file yang tepat. Pause dan Resume mempertahankan ID seri dan indexer. Sesudah Unsubscribe, pemantauan berhenti dan file serta progres tetap tersimpan. Uji ini mencakup kode sumber Linux dengan feed simulasi.

**Regresi.** Sebanyak 152 tes terarah lulus dengan Chromium aktif. Pemeriksaan tampilan dan keyboard lulus pada empat tema di lebar 320, 390, dan 1440 piksel.

### M15.1 Batch 5 — pilihan subtitle dan pemulihan di Linux

Dialog Subscribe dan daftar Settings kini menunjukkan episode yang menurut Sonarr sudah tayang dan masih menunggu rilis. Status ini hanya ditampilkan untuk episode termonitor sejak langganan dimulai yang belum memiliki file, setelah antrean berhasil diperiksa. **Play Episode** untuk episode sebelumnya tetap tersedia. Tanggal tayang tidak membuktikan suatu rilis sempat tersedia di feed.

Untuk mengulang uji dari kode sumber, gunakan Sonarr 4.0.20.3014 dan qBittorrent-nox 5.3.1 dengan profil sementara dan jaringan terisolasi. Sajikan tiga label rilis dari Custom RSS sintetis dan transfer video buatan sendiri melalui web seed lokal. Sertakan satu episode lama dan satu entri duplikat. Mulai ulang pendamping saat pengunduhan masih berjalan. Periksa pilihan rilis, kecocokan byte hasil impor, subtitle Inggris yang tertanam, subtitle Indonesia yang menyusul, pilihan manual, dan progres tontonan. Untuk skenario rilis terlewat, terbitkan lalu keluarkan entri episode berikutnya dari feed selama pendamping berhenti.

**Hasil uji.** Sonarr memilih 720p Sub Indo dari tiga rilis yang memenuhi syarat. Adapter RSS melewati episode lama dan entri duplikat. Transfer berlanjut dari offset 1,25 MiB setelah kedua pendamping dimulai ulang. Sonarr mengimpor satu hardlink yang identik dengan sumber. Chromium memutar subtitle Inggris bawaan, memilih sidecar Indonesia setelah dimuat ulang, dan mengingat pilihan Inggris yang dibuat manual. Pemutaran berlanjut dari detik 70 pada ID file hasil impor.

Setelah episode 3 keluar dari feed uji dan melewati waktu tayang yang dilaporkan Sonarr, Settings menampilkan status menunggu rilis untuk episode 3 sambil mempertahankan **Play Episode 2**. Sinkronisasi ulang tidak mengambil unduhan tambahan. ID seri dan indexer, file impor, serta progres tontonan bertahan setelah restart.

**Regresi.** Sebanyak 373 tes terarah lulus dengan Chromium aktif, termasuk regresi ketika episode yang sudah tayang belum tersedia sementara episode sebelumnya bisa diputar. Status dan tombol Play lolos pemeriksaan keyboard dan tampilan di empat tema pada lebar 320 dan 1440 piksel.

<a id="m152"></a>

### M15.2 — Putaran 10, unduh episode yang dipilih

**Tujuan pengguna.** Jika Season 1 sudah tayang sampai episode 12 dan koleksi berisi 1–10, dialog **Subscribe** menampilkan episode yang hilang. Episode 11 dan 12 dapat dipilih jika sumber pencarian yang aktif mendukung keduanya. Pengguna dapat memilih salah satu atau keduanya. Langganan aktif menawarkan pilihan yang sama melalui **Download Missing Episodes** tanpa perlu berlangganan ulang.

#### Alur pengguna

1. Setelah identitas seri dan musim jelas, tampilkan episode yang sudah tayang dan belum dimiliki. Cocokkan musim TVDB, nomor episode, file lokal yang masih tersedia, data Sonarr dan antrean. Periksa juga celah di tengah musim. Tampilkan status pemeriksaan bila identitas, tanggal tayang atau akses disk belum pasti.
2. Mulai dengan pilihan kosong. **Subscribe** tetap memantau episode mendatang. Jika ada pilihan, tampilkan **Subscribe & Download (2)** sesuai jumlahnya. Pada langganan aktif gunakan **Download Selected (2)**. Sediakan pilihan per episode dan **Select All** untuk episode yang memenuhi syarat.
3. Saat dikonfirmasi, segera cari rilis untuk setiap episode terpilih. Tampilkan hasil per episode, termasuk **Searching**, **Queued**, **Downloading**, **Importing**, **Ready to Play**, **No matching release**, **Search unavailable** atau **Retry**. Konfirmasi antrean dari Sonarr sebelum menampilkan **Queued**. Tampilkan kegagalan sebagian secara terpisah dari status langganan.
4. Membuka ulang dialog menampilkan progres terbaru. Retry memeriksa kembali file dan antrean. Episode yang sudah selesai tetap bisa diputar selama episode lain diproses.

#### Urutan implementasi

| Tahap | Penanggung jawab | Hasil yang harus dibuktikan |
| --- | --- | --- |
| A. Sumber dan katalog | Backend + Lead | Uji dua kasus dengan media sintetis. Episode 11 masih ada di RSS, episode 12 hanya ada di arsip pencarian. Buktikan satu rilis dapat diambil atas permintaan dan diimpor oleh Sonarr. Catat dukungan pencarian, kredensial, batas permintaan dan hasil jika sumber kosong. |
| B. Kontrak episode | Backend + Frontend | Sepakati daftar episode sebelum Subscribe dan saat langganan aktif, termasuk sumber data sebelum seri dikenal Sonarr. Bedakan episode tersedia lokal, sedang diproses, belum tayang, hilang dan belum terverifikasi. Membuka dialog hanya membaca data. |
| C. Permintaan unduhan | Backend | Gunakan rute POST khusus host dengan action token. Ikat pilihan ke seri, musim, episode dan revisi konfigurasi. Validasi ulang saat konfirmasi. Simpan hasil per episode agar klik ganda, timeout, dua tab dan restart dapat dipulihkan tanpa transfer ganda. |
| D. Dialog | Frontend | Gunakan dialog bersama pada detail lokal dan eksternal. Pertahankan pilihan saat status diperbarui untuk seri dan musim yang sama. Kosongkan pilihan saat identitas berubah. Dukung keyboard, empat tema dan lebar 320–1440 piksel. |
| E. Verifikasi | Lead | Uji dari pemilihan sampai playback, termasuk restart, pause, unsubscribe, kegagalan sebagian dan perlindungan file lama. Catat hasil Linux dan Windows secara terpisah. |

**Sumber dan konfigurasi.** Pemantauan rutin tetap memakai RSS. Uji Linux membuktikan unduhan atas permintaan melalui adaptor Torznab loopback yang sudah disiapkan untuk snapshot RSS dan arsip sintetis. Snapshot RSS hanya mencakup entri yang masih tersedia. Dialog membedakan episode di luar feed, belum diperiksa, dan kegagalan sumber. Pemilihan penyedia produksi dan konfigurasi **Archive Search** lewat Settings masih terbuka.

**Batas unduhan.** Pertahankan waktu mulai langganan dan filter episode mendatang untuk pemantauan rutin. Permintaan eksplisit hanya berlaku untuk nomor yang dipilih pada musim terkonfirmasi. Hindari pencarian seluruh musim, paket multi-episode, dan penggantian file lama. Gunakan aturan kualitas dan preferensi subtitle yang sudah ada. Sonarr mengimpor ke folder seri yang tervalidasi. Watchdog mengindeks file sebelum tombol Play tersedia.

#### Hasil review Putaran 10.1

Sebanyak 138 tes terarah lulus, termasuk Chromium. Pada uji Linux terisolasi, pilihan episode 12 diperiksa hingga impor dan pemutaran. Dua permintaan merujuk ke satu pekerjaan. Setelah file hilang, AniBase mencabut Play, memverifikasi ulang penyimpanan dan mengizinkan satu unduhan baru. Saat penyimpanan tidak tersedia, Play dan unduhan ulang ditangguhkan. Episode dari halaman RSS lanjutan bisa dipilih. Player menyimpan progres baru pada ID file hasil impor dan mempertahankan progres episode lama.

**Tindak lanjut Retry.** Implementasi Frontend mengirim konteks bertanda tangan dari preview yang sedang ditampilkan. Regresi API dan Chromium memulai unduhan episode 12 dari halaman kedua RSS, memulihkan kegagalan sementara, lalu memastikan Retry mengirim episode 12 saja dengan konteks halaman kedua. Worker mengirim satu grab.

**Verifikasi source, 3 Januari 2027.** Sebanyak 167 tes terarah lulus di Linux, termasuk Chromium dengan empat tema, penolakan pilihan dari seri yang diganti, dan pemilihan celah episode. Uji preflight memakai profil sementara agar hasilnya tidak bergantung pada folder unduhan instalasi lokal.

**Tindak lanjut sebelum rilis.** Instalasi dengan indexer AniBase RSS biasa memantau feed, sedangkan pencarian atas permintaan memerlukan adaptor Torznab. Verifikasi Linux memakai adaptor loopback dan profil sementara. Validasi sumber produksi, cakupan katalog anime, dan konfigurasi Archive Search dari Settings dicatat di [M17](m17-archive-search-plan.md). Verifikasi native Windows masih terbuka.

#### Kriteria penerimaan

- [x] Preview dengan sumber arsip uji menawarkan episode 11 dan 12 untuk koleksi 1–10. Uji snapshot mengunduh hanya 11. Dialog dengan pilihan kosong menjalankan langganan biasa.
- [x] Jika episode 6 juga hilang dan 12 belum tayang, pilihan menjadi 6 dan 11. Dialog menampilkan progres untuk episode yang sudah diproses.
- [x] Pengujian Linux pada langganan aktif mengunduh 11 dari snapshot dan 12 dari arsip dalam dua skenario terisolasi. Identitas langganan dan waktu mulai bertahan, dan episode 13 tetap dipantau.
- [x] Fixture Chromium mempertahankan Play untuk episode 11 ketika 12 gagal dan Retry mengirim hanya 12. Uji Linux menemukan dan mengimpor episode 12 dari arsip sintetis saat snapshot RSS hanya menawarkan episode 11.
- [x] Regresi mencakup folder bertingkat dengan episode lepas, file bernomor absolut, musim ambigu, penyimpanan terputus dan file yang muncul setelah dialog dibuka. Uji terisolasi membuktikan unduhan ulang satu kali setelah file dihapus.
- [x] Dua tab, timeout sesudah permintaan diterima dan restart worker menghasilkan satu transfer per episode pada uji Linux. API menolak konteks pilihan lama setelah seri diganti atau langganan dibatalkan.
- [x] Uji Linux terisolasi membuktikan hasil impor bisa diputar, progres tontonan lama terjaga dan episode lain tidak ikut diunduh.
- [ ] Verifikasi native Windows dari pilihan episode hingga playback, termasuk restart dan pemulihan status.

## 5. Proses lokal yang dikelola AniBase

### Paket pendamping

- **Sonarr v4.** Paket AniBase menyediakan runtime di `tools/companions/sonarr/`. AniBase menjalankannya dengan profil khusus, API loopback, dan browser pendamping dinonaktifkan. Dependensi dan autentikasi awal pada mesin bersih masuk validasi Batch F. [Distribusi Sonarr](https://sonarr.tv/) · [Direktori data](https://wiki.servarr.com/sonarr/appdata-directory)
- **qBittorrent.** Paket AniBase menjalankan `qbittorrent-nox` atau `qbittorrent-nox.exe` dari `tools/companions/qbittorrent/` dengan WebUI loopback. Aktivasi memerlukan persetujuan pengguna di AniBase. Artefak headless Windows dan izin distribusinya masih perlu diverifikasi untuk kandidat rilis. [Paket resmi](https://www.qbittorrent.org/download) · [WebUI API](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29)

### Startup, isolasi dan shutdown

1. [Pengelola pendamping](../anibase/desktop/companions.py) dipanggil dari jalur worker utama [main.py](../main.py) dan [tray_ui.py](../tray_ui.py). Lock lintas proses membatasi satu pemilik profil. Layanan berjalan setelah berkas pendamping dan persetujuan aktivasi terdeteksi.
2. Biner berada di direktori instalasi. Profil, log, status dan kredensial disimpan di `USER_DATA_DIR/automatic-downloads/`. Profil lama tetap dibaca di `USER_DATA_DIR/complete/` agar path dan kredensial tidak berubah. Rahasia yang dibuat oleh AniBase ditulis secara atomik dalam bentuk terenkripsi. Profil pendamping berada di luar backup Settings dan paket distribusi. [Lokasi data](../anibase/constants.py)
3. API administrasi memakai `127.0.0.1:18982` untuk Sonarr dan `127.0.0.1:18981` untuk qBittorrent. AniBase membuat kredensial per profil, memeriksa apakah port tersedia, dan memverifikasi identitas Sonarr sebelum konfigurasi. Trafik peer BitTorrent memakai koneksi terpisah.
4. Setup berjalan di latar belakang. AniBase mengonfigurasi qBittorrent, lalu memeriksa skema Sonarr dan menyiapkan root, profil kualitas, penamaan, klien dan RSS. Hasil yang terkonfirmasi disimpan agar **Retry** dapat melanjutkan konfigurasi parsial. [Konfigurasi Automatic Downloads](../anibase/desktop/download_configuration.py)
5. Monitor mencoba menjalankan kembali proses kelolaan yang berhenti dengan jeda bertahap. Saat Quit, AniBase menghentikan Sonarr lalu qBittorrent dengan waktu tunggu terbatas. Pengujian pemulihan paket saat ada impor tertunda, file terkunci atau update gagal masuk Batch F.

## 6. Langganan dan kontrak API

### Identitas seri

- Gunakan kunci sumber ber-namespace AniList atau MAL, identitas musim bila ada dan pemetaan yang sudah dikonfirmasi pengguna. Evaluasi snapshot [Kometa Anime IDs](https://github.com/Kometa-Team/Anime-IDs) untuk menjembatani ID AniList/MAL ke TVDB. Verifikasi hak distribusi data, tanggal snapshot dan cakupan judul baru. TVDB ID ini mengidentifikasi seri. Beberapa musim bisa berbagi ID yang sama.
- Validasi kandidat terhadap lookup Sonarr dan metadata judul, tahun serta musim. Kecocokan ID tunggal yang konsisten atau pilihan lama yang tervalidasi mengaktifkan satu klik. Judul fuzzy, remake, split cour, data hilang atau perbedaan tahun yang belum terjelaskan memerlukan konfirmasi di AniBase. Simpan keputusan untuk pemakaian berikutnya.
- Simpan relasi sumber, `tvdbId`, `seriesId`, folder dan revisi profil di penyimpanan privat terpisah dari pemetaan metadata dan antrean MAL. Sonarr menjadi acuan monitoring. Saat tautan terakhir dihapus, hentikan monitoring seri. Jika ada tautan lain yang masih aktif, jelaskan bahwa seri masih dipantau melalui tautan tersebut.
- Untuk serial lokal, gunakan folder seri yang ditemukan pemindai di bawah root terpilih, termasuk folder bertingkat seperti `Onggoing/Example`. Pertahankan episode lepas di tempatnya dan impor episode baru ke `Season NN`. Verifikasi lokasi kanonis, identitas seri dan kompatibilitas folder musim. Tolak pengalihan lewat symlink dan konflik tujuan.

### Rute yang terdaftar

Gunakan modul `anibase/integrations/sonarr.py`, adapter klien dan `anibase/web/api/subscription_routes.py` yang didaftarkan melalui [routes_api.py](../anibase/web/routes_api.py). Semua operasi UI lewat `POST /api/subscriptions/...`, dibatasi `@host_only`, `@require_action_token`, JSON dan `Cache-Control: no-store`. Flask memakai `requests` dengan tujuan lokal tetap, `trust_env=False`, tanpa redirect, header `X-Api-Key` untuk Sonarr serta daftar operasi terbatas. Klien LAN tidak mendapat kontrol atau rahasia pendamping.

| Operasi AniBase | Perilaku | Jalur Sonarr relatif ke `/api/v3` |
| --- | --- | --- |
| `enable`, `retry` | Aktifkan atau perbaiki konfigurasi kelolaan, termasuk prioritas subtitle di profil kualitas. Baca skema versi terpasang dan validasi respons. | `/system/status`, `/rootfolder`, `/customformat`, `/qualityprofile`, `/config/naming`, `/config/mediamanagement`, `/downloadclient`, `/indexer`, `/health` |
| `lookup` | Temukan seri atau tampilkan kandidat bila perlu. | `GET /series/lookup?term=…` |
| `preflight` | Periksa paket, konfigurasi dan jalur penyimpanan yang dipilih sebelum aktivasi. | Pemeriksaan lokal. |
| `episodes` | Tampilkan katalog dan status episode pada pilihan seri dan musim, termasuk konteks pilihan bertanda tangan. | Baca seri, episode, antrean dan file yang relevan bila seri sudah ada. |
| `episode-downloads` | Simpan permintaan per episode. Worker memeriksa ulang bukti penyimpanan, sumber, identitas dan kelayakan sebelum grab. | `GET /release?episodeId=…`, lalu `POST /release` jika ada kandidat sah. |
| `episode-downloads/status`, `episode-downloads/retry` | Baca progres per episode atau coba ulang episode gagal setelah validasi ulang. | Baca antrean, riwayat dan hasil impor melalui worker sesuai tahap pekerjaan. |
| `subscribe` | Pastikan seri ada sekali dan pantau episode mendatang. | `GET /series?tvdbId=…`, `POST /series` untuk seri baru, baca ulang. |
| `list` | Tampilkan tautan langganan dari profil lokal, 30 entri per halaman. | Profil lokal. |
| `status` | Periksa monitoring. Dialog mengirim `include_import: true` untuk membaca antrean dan mencocokkan file lokal. | `GET /series?tvdbId=…`, `/queue`, `/episode`, `/episodefile` sesuai kebutuhan. |
| `unsubscribe` | Hentikan pemantauan musim saat tautan aktif terakhir pada musim itu dilepas. Hentikan pemantauan seri saat seluruh musim dilepas. | `PUT /series/{id}` dan `PUT /episode/monitor`, lalu baca ulang. |
| `disable` | Jeda pendamping dan pertahankan profil. | Penghentian proses kelolaan secara tertib. |

Verifikasi skema dan status respons pada versi yang dipaketkan, termasuk perbedaan antara API v3 dan versi aplikasi v4. [OpenAPI](https://github.com/Sonarr/Sonarr/blob/main/src/Sonarr.Api.V3/openapi.json) · [Series editor](https://github.com/Sonarr/Sonarr/blob/main/src/Sonarr.Api.V3/Series/SeriesEditorController.cs)

**Pembuatan seri.** Backend memverifikasi kandidat terpilih terhadap hasil lookup dan revisi konfigurasi. Payload berikut dipakai oleh implementasi langganan yang diverifikasi pada Batch D dan E.

| Tingkat payload | Field dan nilai |
| --- | --- |
| Seri | `title` dan `tvdbId` dari lookup, `rootFolderPath` dan `qualityProfileId` dari pilihan yang divalidasi. |
| Pemantauan seri | `seriesType=anime`, `seasonFolder=true`, `monitored=false`, `monitorNewItems=none`. Aktifkan pemantauan untuk musim terpilih setelah scan awal selesai. |
| Objek `addOptions` | `monitor=none`, `searchForMissingEpisodes=false`, `searchForCutoffUnmetEpisodes=false`. Pastikan Sonarr sudah mengosongkan `addOptions` sebelum menerapkan pemantauan. |

AniBase menerapkan pemantauan episode reguler pada musim terpilih. Saat Subscribe, episode yang sudah tayang tidak dipantau. Episode mendatang dan episode tanpa tanggal tetap dipantau pada musim tersebut. Sonarr menjalankan pengaturan awal lagi setelah disk scan dan baru kemudian mengosongkan `addOptions`. [Kebijakan monitoring](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Tv/EpisodeMonitoredService.cs) · [Penanganan scan awal](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Tv/SeriesScannedHandler.cs)

**Berlangganan kembali.** Cocokkan identitas seri yang sudah ada dan cek status tiap musim. Mengaktifkan kembali flag seri saja belum membuktikan kebijakan future untuk episode baru. Uji pembaruan monitoring dengan API versi yang dipin. Pastikan episode yang terlewat saat berhenti tidak otomatis menjadi backlog.

**Konkurensi dan pemulihan.** Operasi langganan diserialkan dengan setup dan Pause. Sesi API seri memiliki batas 25 detik dan respons hingga 2 MiB. Setiap request memakai batas koneksi hingga 2 detik dan baca hingga 8 detik sesuai sisa waktu sesi. Pilihan seri terikat ke revisi konfigurasi. Jika respons POST hilang, backend mencari ulang berdasarkan TVDB ID. **Check Status** melanjutkan rekonsiliasi tautan yang masih tertunda. [Adapter Sonarr](../anibase/integrations/sonarr.py) · [Langganan](../anibase/desktop/subscriptions.py)

**Status lokal.** Validasi lokasi seri terhadap root yang dipilih sebelum memeriksa disk. Folder kosong dan berkas sementara belum siap diputar. Bedakan episode lama yang sudah tersedia dari episode baru yang masih ditunggu. Klaim episode tertentu selesai memerlukan pencocokan episode dan file lokal. Jika belum ada bukti cukup, tampilkan status monitoring saja. Uji kasus Sonarr menyalin file besar, impor ulang dengan nama berubah, dan subtitle menyusul video.

### Antarmuka

AniBase memakai bagian **Automatic Downloads** di Settings dan satu partial dialog pada Anime Detail serta External Anime. Schedule tetap membuka halaman detail yang sesuai. Perubahan UI mengikuti [aturan v2](../AGENTS.md), termasuk bahasa Inggris, keyboard, empat tema dan cache-buster aset.

## 7. Build, distribusi dan pembaruan

**Satu paket per platform.** Builder memeriksa manifest dan sumber pendamping di `.cache/v<version>-companion-inputs/`. Gunakan `linux-x64.json` dan direktori `linux-x64/` untuk Linux, serta `win-x64.json` dan `win-x64/` untuk Windows. Untuk path khusus, jalankan perintah berikut dengan masukan lokal. Tambahkan `--check` untuk memeriksa masukan tanpa membuat paket.

```bash
python -m scripts.build_arch_linux --exe-only \
  --companion-manifest /path/to/linux-manifest.json \
  --companion-source /path/to/linux-companions

python -m scripts.build_windows \
  --companion-manifest /path/to/windows-manifest.json \
  --companion-source /path/to/windows-companions
```

Nama ZIP rilis adalah `AniBase-v<version>-linux-x86_64.zip` dan `AniBase-v<version>-windows-x86_64.zip`.

| Area | Implementasi dan pekerjaan Batch F |
| --- | --- |
| Masukan build | Kedua builder memverifikasi manifest `linux-x64` atau `win-x64`, checksum, executable serta berkas lisensi pendamping sebelum staging. Bagian `files` memetakan path relatif ke SHA-256 dan `components` mencatat asal serta resep build. |
| Aset | Partial, CSS dan JS langganan tercantum di `REQUIRED_ASSETS`. Paket AniBase menempatkan manifest dan biner di `tools/companions/`. Periksa atribusi dan izin distribusi untuk biner yang benar-benar dibundel. [Third-Party Notices](../THIRD_PARTY_NOTICES.md) |
| Linux | [build_arch_linux.py](../scripts/build_arch_linux.py) memakai PyInstaller onedir dengan aset di `_internal/` dan pendamping di luar direktori internal. Batch F memeriksa executable bit, dependensi native, Chromium App dan WebKit2GTK pada paket hasil ekstraksi. |
| Windows | [build_windows.py](../scripts/build_windows.py) membuat paket portable dari Linux dengan launcher native dan Python 3.12 embeddable. `--check` memeriksa prasyarat umum dan cross-compiler. Manifest pendamping juga diperiksa saat preflight. Batch F memeriksa DLL, runtime, WebView2 dan perilaku filesystem pada Windows native. |
| Validasi | [release_check.py](../scripts/release_check.py) memeriksa manifest pendamping pada folder rilis terbaru. Pemeriksaan `SHA256SUMS.txt` mencakup daftar nama arsip. Pada Batch F, hitung ulang hash setiap ZIP, periksa isi serta ketiadaan data privat, dan verifikasi ekstraksi updater per platform. |

**Updater.** [Updater](../anibase/desktop/updater.py) memilih ZIP sesuai platform, mengabaikan cache varian lama dan memeriksa manifest beserta checksum pendamping saat ekstraksi. Pengguna kandidat lama yang memfilter nama ZIP berdasarkan varian perlu memasang paket baru secara manual satu kali. Profil dan ID seri dipertahankan.

**Izin Linux setelah update.** `safe_extract_update_zip()` memulihkan izin eksekusi untuk AniBase dan alat media. Fungsi ini juga memulihkan izin `Sonarr` dan `qbittorrent-nox` setelah validasi manifest. Uji peluncuran dari paket hasil update masuk Batch F.

**Ukuran dan rollback.** Ukur ukuran ZIP, total hasil ekstraksi, jumlah entri, kebutuhan ruang sementara dan RAM ketika idle serta saat transfer. Batas updater saat ini 650 MiB terkompresi, 1.500 MiB hasil ekstraksi dan 25.000 entri. Jika paket melewati batas, evaluasi ukuran dan jalur update sebelum publikasi. Simpan snapshot konsisten profil pendamping setelah proses berhenti, lalu uji pemulihan biner beserta profil jika versi baru memigrasikan database. Pertahankan media dan riwayat pengguna.

## 8. Urutan implementasi setelah persetujuan

Bagian ini menyimpan urutan kerja awal dan hasil per batch. Pemakaian saat ini diringkas di bagian pertama.

| Batch | Pekerjaan | Kriteria selesai |
| --- | --- | --- |
| A — Kelayakan | Uji feed publik dan pemetaan seri. Buktikan Sonarr dan klien headless dapat dijalankan terisolasi pada mesin bersih Linux dan Windows. | Pilih klien dan minimal satu preset yang lolos §2. Buktikan setup tanpa instalasi manual, API key pengguna atau dashboard eksternal. |
| B — Paket dan proses | Manifest pendamping, staging, profil, startup, shutdown, isolasi dan pemulihan. | Library berfungsi mandiri. Layanan pulih setelah benturan port, restart dan crash tanpa menyentuh instalasi lain. |
| C — Konfigurasi | Persiapan otomatis, profil kualitas, RSS, klien, folder dan diagnosis. | Ulangi setelah kegagalan parsial tanpa duplikasi. Verifikasi pemisahan folder, penggunaan disk dan kebijakan seeding. |
| D — Langganan | Pemetaan ID, subscribe, status, unsubscribe, pemulihan dan kontrol v2. | Satu klik pada identitas pasti. Kasus ambigu meminta pilihan. Uji dua tab, respons hilang, monitoring ulang dan judul lokal. |
| E — Library | Watchdog, Auto Import, status impor, prioritas subtitle Indonesia lalu Inggris, play dan resume. | Satu episode pada seri dan musim yang tepat. Verifikasi ranking rilis, Spotlight, subtitle yang tersedia, playback, resume dan impor setelah restart. |
| F — Rilis | Build dari commit dan versi kandidat yang sama, dokumentasi pengguna, validasi updater per platform dan pengujian native. | Catat versi, checksum, hasil pengujian per OS dan bukti pemulihan. Publikasi memerlukan keputusan tersendiri. |

**Batch F ditunda.** Checklist paket di bawah menjadi acuan saat persiapan rilis dilanjutkan. Pekerjaan dokumentasi dapat berjalan tanpa build atau uji paket.

### Status implementasi Batch B, 22 Desember 2026

- Builder Linux dan Windows memerlukan berkas pendamping yang cocok dengan platform. Manifest memuat `schema: 1`, `platform` (`linux-x64` atau `win-x64`), `files` berupa path relatif dan SHA-256, serta `components` untuk Sonarr dan qBittorrent. Tiap komponen mencantumkan `version`, `source`, `build_recipe` dan `license_file`. Semua berkas dan lisensi wajib tersedia di sumber lokal dan cocok dengan checksum sebelum staging. Builder tidak mengunduh versi pendamping secara dinamis.
- Paket AniBase menaruh biner pada `tools/companions/` bersama manifest. Profil, log, kunci terenkripsi dan persetujuan penggunaan pertama berada di profil pengguna. Startup berjalan hanya setelah aktivasi eksplisit. API administrasi diarahkan ke loopback. Proses yang diluncurkan AniBase dihentikan pada Quit. Monitor mencoba ulang setelah crash atau benturan port tanpa menghentikan proses lain.
- Pengujian kode memakai biner sintetis untuk staging, pemulihan proses, benturan port dan ekstraksi ZIP. Verifikasi paket baru di kedua OS tetap diperlukan sebelum rilis.

### Status implementasi Batch C, 1 Januari 2027

- **Settings → Automatic Downloads** tersedia di AniBase. Pilih root anime yang sudah terdaftar, folder kerja yang terpisah, dan satu feed torrent RSS publik lewat HTTPS. Konfirmasi pemberitahuan qBittorrent untuk memulai. Settings menampilkan tahap setup, penyebab kegagalan dan opsi retry. **Pause** menghentikan kedua proses kelolaan sambil mempertahankan konfigurasi dan file.
- qBittorrent memakai WebUI loopback dengan kredensial yang dibuat AniBase, kategori `anibase`, serta subfolder `incomplete` dan `complete`. Batas rasio seeding ditetapkan ke 0 dengan aksi Pause dan file dipertahankan. Port forwarding otomatis dinonaktifkan. [API qBittorrent 5](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29)
- Sonarr memakai profil **AniBase 1080p / 720p** tanpa upgrade otomatis. Sonarr mengimpor dengan hardlink jika folder ada pada volume yang sama dan hardlink didukung. Folder musim, penamaan `SxxEyy` dan impor subtitle `srt,ass,ssa` dikonfigurasi. Preferences dan restore mencegah folder kerja bertumpang tindih dengan library, Movie atau Auto Import. Pemeriksaan startup memvalidasi kembali folder aktif. [API Sonarr v4.0.20.3014](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Api.V3/openapi.json)
- Sonarr memvalidasi satu feed RSS saat konfigurasi dan retry. Pencarian otomatis dan interaktif dinonaktifkan untuk indexer ini. Feed diisi pengguna karena kandidat dari Batch A masih memerlukan penerimaan rilis. Konfigurasi yang terkonfirmasi disimpan per langkah sehingga retry dapat memakai root, profil, klien dan indexer yang sudah ada.
- Rute `POST /api/subscriptions/{status,preflight,enable,retry,disable}` memerlukan JSON, host lokal dan action token, serta mengirim `Cache-Control: no-store`. Preflight memeriksa akses tulis, hubungan folder setelah resolusi path, ruang tersedia, dan kesamaan volume. Setup berjalan di background.
- Uji native Linux dengan Sonarr 4.0.20.3014 dan qBittorrent 5.3.1 memakai profil sementara dan RSS sintetis di jaringan loopback terisolasi. RSS yang gagal bisa diperbaiki lewat retry. ID konfigurasi tetap sama ketika retry dan ketika aktif kembali setelah Pause. qBittorrent menghentikan torrent uji yang sudah lengkap dan mempertahankan file sintetisnya. Chromium memeriksa form, persetujuan, kegagalan feed, retry, status dan Pause pada empat tema dengan lebar 390 dan 1.440 piksel.
- Di Linux, 352 tes regresi lulus dalam proses utama dan 40 tes sinkronisasi, backup serta shutdown lulus dalam proses terpisah. Jika digabung, tes shutdown Batch B3 terkena mock `DeferredThread` dari modul riwayat yang tertinggal di antrean. Kegagalan yang sama muncul di commit awal `b3fa19a`.
- Uji native Windows dan penerimaan ZIP masuk Batch F. Langganan seri dan pengujian transfer hingga impor dari paket tetap menjadi bagian Batch D sampai F.

### Status implementasi Batch D, 1 Januari 2027

- Detail anime lokal dan eksternal menampilkan **Subscribe** di AniBase pada perangkat host. Halaman memakai ID AniList dan MAL dari metadata serta daftar pemetaan Kometa yang dibaca saat diperlukan dan disimpan sementara di memori. Sonarr memverifikasi seri dan musim. Pemetaan tunggal dengan judul dan metadata yang cocok bisa dipakai langsung. Jika hasil meragukan, pengguna mengonfirmasi seri serta musim dan dapat mencari lewat judul atau TVDB ID. Split cour dipantau pada cakupan musim TVDB yang dipilih. [Kometa Anime IDs](https://github.com/Kometa-Team/Anime-IDs)
- Tautan disimpan secara atomik di profil privat AniBase. Retry membaca seri yang telah dibuat melalui TVDB ID. Status **Subscribed** memakai hasil baca ulang Sonarr. Untuk perubahan yang belum terkonfirmasi, **Check Status** melanjutkan rekonsiliasi. Sonarr memakai folder lokal yang sudah ada jika berada langsung di root yang dikelola dan memakai struktur `Season 01` serta nama episode `SxxEyy`. File lama dipertahankan.
- **Unsubscribe** melepas satu tautan pada musim. Tautan lain pada musim yang sama tetap berlaku. Resubscribe memilih episode mendatang berdasarkan waktu mulai monitoring yang baru. Aksi langganan tidak mengubah progres tontonan.
- Sebanyak 326 tes regresi terarah lulus. Uji Sonarr 4.0.20.3014 di Linux memakai SkyHook sintetis dengan jaringan terisolasi. Verifikasi mencakup folder lokal, dua musim, dua tautan pada satu musim, Unsubscribe, Subscribe ulang, dan isi file lama. Chromium memeriksa dialog detail lokal dan eksternal pada empat tema di lebar 390 dan 1.440 piksel, serta konfirmasi musim dan pengembalian fokus lewat Escape.
- Pengujian transfer, status impor dan playback masuk Batch E. Validasi paket Windows dan Linux masuk Batch F.

### Implementasi Batch E

- Profil **AniBase 1080p / 720p** menyetarakan kedua resolusi dan mematikan prioritas terpisah untuk Proper dan Repack. Judul rilis dengan penanda eksplisit seperti `Sub Indo` mendapat 100 poin, dan `English Subs` mendapat 10. Resolusi 1080p mendapat 1 poin sebagai pembanding terakhir untuk skor bahasa yang sama. Rilis tanpa penanda tetap memenuhi syarat. Preferensi berlaku untuk kandidat yang tersedia bersama. Upgrade otomatis tetap mati. Penanda judul hanya petunjuk. [Pengaturan Custom Format Sonarr](https://wiki.servarr.com/sonarr/settings#custom-formats-2)
- Profil AniBase yang sudah dikonfigurasi diperbarui di latar belakang menggunakan ID profil yang sudah dipakai seri. Setup baru dan **Retry** menerapkan aturan yang sama. Perubahan memelihara entri Sonarr milik profil AniBase.
- **Check Status** memeriksa antrean Sonarr dan mencocokkan episode baru ke seri, musim, root, path, serta ukuran berkas. **Play Episode** muncul setelah file lokal lengkap dan bisa ditemukan oleh AniBase. Watchdog dan sinkronisasi awal memperbarui katalog serta Spotlight. Folder kerja Automatic Downloads tetap terpisah dari sumber Auto Import.
- Player memilih subtitle dialog Indonesia lalu Inggris untuk episode pada musim yang terhubung ke langganan. Pemilihan mencakup subtitle embedded dan sidecar nama episode yang sama. Pemilihan manual dan pengaturan untuk mematikan subtitle tetap tersedia. Subtitle yang menyusul video dapat ditemukan pada pemuatan ulang player.
- Uji native Linux memakai Sonarr `4.0.20.3014`, qBittorrent-nox `5.3.1`, SkyHook dan RSS sintetis, serta peer di jaringan terisolasi. Dari tiga kandidat dalam satu sinkronisasi, Sonarr memilih **720p Sub Indo** di atas **1080p English Subs** dan **1080p** tanpa penanda. qBittorrent menyelesaikan transfer, lalu Sonarr mengimpor satu video dengan hardlink beserta sidecar `.id.srt` dan `.en.srt`. AniBase memilih `.id.srt`, mengindeks episode di Spotlight, dan masih melihat file yang sama setelah Sonarr dimulai ulang.
- Tes integrasi AniBase memverifikasi streaming, fallback Inggris, subtitle Indonesia yang datang belakangan, resume setelah restart, dan ketiadaan scrobble saat impor. Chromium memeriksa dialog di empat tema pada lebar 390 dan 1.440 piksel. Penerimaan dari paket Linux dan pengujian native Windows tetap dicatat di Batch F.

### Pengujian otomatis

- Tambah `tests/test_sonarr.py` untuk adapter dan route menggunakan server loopback tiruan, runtime sementara, kredensial sintetis dan permintaan bersamaan. Uji 401/403, 409, 429, 5xx, JSON tak valid, timeout, respons terlalu besar, retry aman dan kegagalan tulis.
- Perluas pengujian terkait di `test_settings_paths`, `test_external_anime`, `test_season_matching`, `test_data_sync_b3`, `test_watch_history`, `test_ass_subtitles` dan `test_subtitle_improvements`. Simulasikan rename atomik, hardlink, copy antardrive, subtitle yang tiba terlambat, event hilang, root dilepas, restart dan folder ganda. Pastikan subscribe dan impor tidak mengubah progres atau memicu scrobble.
- Periksa `test_arch_linux_build_m6`, `test_windows_build_m7`, `test_updater_build_b7`, `test_build` dan `test_desktop`. Buat fixture ZIP yang sengaja memuat berkas rahasia sintetis untuk membuktikan validator menolaknya. Jalankan pemeriksaan JS per file, keseimbangan kurung CSS dan tes browser yang relevan.
- Uji lifecycle pada tray, server dan helper. Simulasikan proses ganda, port dipakai aplikasi lain, profil terkunci, penghentian saat impor, secret di log dan konfigurasi rusak. Uji pemilihan ZIP dengan urutan aset dibalik dan cache update dari versi lama.
- Pada batch F gunakan Python 3.12.x, pemeriksaan `scripts/release_check.py --project-only`, preflight kedua builder, build executable kedua platform di checkout terisolasi, lalu validasi per platform. Lingkungan studi memakai Python 3.14.10. Catat hasil cross-build terpisah dari hasil eksekusi native.

### Uji alur lengkap pada paket hasil ekstraksi

1. Mulai dari profil OS bersih tanpa instalasi Sonarr atau klien. Aktifkan fitur sekali dengan root lokal dan jalankan semua aksi dari AniBase. Uji ulang pada profil dengan aplikasi pendamping pribadi yang sudah berjalan.
2. Verifikasi metadata dari preset yang dipilih. Untuk transfer yang dapat diulang, pakai feed uji terisolasi dengan bentuk serupa, klip buatan sendiri, nomor episode yang dikenal Sonarr dan satu rilis kontrol di luar profil. Catat hasil sumber publik dan simulasi secara terpisah.
3. Klik **Subscribe** sekali, tunggu refresh awal, lalu terbitkan rilis uji baru. Ikuti jejak RSS, antrean, transfer, impor, pemindaian, subtitle dan playback tanpa pencarian manual atau menyalin file sendiri. Ulangi saat aplikasi diminimalkan ke tray.
4. Uji kehilangan jaringan, feed berhenti memperbarui, disk penuh, sleep, Quit, restart dan episode di luar jendela RSS. Catat tahap terakhir yang berhasil. Uji **Unsubscribe** sebelum rilis berikutnya.
5. Uji alur lengkap pada kedua OS dengan sumber yang disetujui untuk distribusi dan media yang boleh digunakan. Catat batas cakupan sumber serta bahasa subtitle yang benar-benar terverifikasi.

| Skenario paket | Linux x86_64 | Windows x64 |
| --- | --- | --- |
| Automatic Downloads nonaktif, library lokal offline | Belum diuji | Belum diuji |
| Instalasi bersih, proses terisolasi, aktivasi tanpa key manual | Belum diuji | Belum diuji |
| Feed publik kompatibel, pemetaan judul dan penanganan gangguan | Belum diuji | Belum diuji |
| Subscribe satu klik, seri lama, season ambigu, unsubscribe dan subscribe ulang | Belum diuji | Belum diuji |
| Transfer, seeding sesuai pilihan, impor satu kali, episode dapat diputar | Belum diuji | Belum diuji |
| ASS embedded, sidecar Indonesia, subtitle terlambat, video tanpa subtitle, resume | Belum diuji | Belum diuji |
| Tray, Quit, restart, feed terlewat, drive dilepas dan pemulihan | Belum diuji | Belum diuji |
| Update sesuai platform, izin executable, perlindungan data dan rollback | Belum diuji | Belum diuji |

**Kriteria rilis.** AniBase layak disebut siap pakai bila pengguna baru pada kedua OS bisa menyelesaikan setup sekali dan mengikuti seri yang didukung tanpa memasang alat tambahan, mengisi API key, atau membuka dashboard lain. Lampirkan bukti pengujian dan hasil tinjauan visual sebelum mengubah status M15.

## 9. Hasil Batch A

**21 Desember 2026 — lulus sebagian.** Sonarr dan qBittorrent dapat dijalankan dari hasil ekstraksi pada dua lingkungan uji. Pertahankan qBittorrent sebagai kandidat. Pencocokan langsung dari RSS masih terbatas. Normalisasi tambahan di laboratorium berhasil untuk sepuluh seri. Saat studi ini dilakukan, integrasi belum dikemas.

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
