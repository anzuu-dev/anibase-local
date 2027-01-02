---
type: plan
status: planned
date: 2027-01-03
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
depends_on: M15.2
research_date: 2027-01-03
baseline: 5141a7b
platforms: [linux-x86_64, windows-x86_64]
---

# M17 — Automatic Downloads, prioritas subtitle dan resolusi HD, serta pencarian episode lama

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `plan` | `planned` | 2027-01-03 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

| Area | Kode saat ini | Cakupan M17 |
| --- | --- | --- |
| Monitoring | `AniBase RSS` mengikuti feed aktif. Preset membatasi judul ke 720p/1080p dan Custom RSS memeriksa pemetaan episode. | Pemeriksaan resolusi dan ukuran seragam pada seluruh sumber. |
| Profil | Revisi 2 menyetarakan kualitas HD. Skor Indonesia +100, Inggris +10, 1080p +1. | Revisi 3 mempertahankan bahasa sebagai prioritas utama, memperkuat urutan resolusi dan menerapkan preferensi ukuran. |
| Episode lama | Dialog dan worker M15.2 memakai adaptor Torznab loopback yang dikonfigurasi eksplisit, termasuk untuk uji snapshot RSS. | Sediakan adaptor snapshot dan konfigurasi arsip di aplikasi setelah sumber lolos validasi. |
| Pemilihan file | Sonarr memeriksa kelayakan melalui profil. Worker manual juga memeriksa persetujuan Sonarr dan identitas rilis. | Tolak kandidat 480p dan ukuran terverifikasi ≥1,4 GB sebelum grab di semua jalur, termasuk Retry. |

Rencana di bawah menggunakan profil revisi 2 sebagai baseline. Contoh skor dan hasil simulasi berlaku untuk rancangan revisi 3. [Profil](../anibase/integrations/sonarr.py) · [Adaptor saat ini](../anibase/desktop/episode_sources.py) · [M15.2](m15-sonarr-integration-plan.md#m152)

## Aturan yang akan diterapkan di M17

Tolak 480p di semua jalur, termasuk **Missing Episodes** dan **Retry**. Hanya rilis 1080p atau 720p dengan ukuran terverifikasi di bawah 1,4 GB yang boleh bersaing. Jika belum ada yang lolos, jangan mulai transfer.

| Urutan | Subtitle | Resolusi |
| ---: | --- | --- |
| 1 | Indonesia | 1080p |
| 2 | Indonesia | 720p |
| 3 | Inggris | 1080p |
| 4 | Inggris | 720p |
| 5–6 | Bahasa belum diketahui | 1080p, lalu 720p |

**720p Indonesia menang atas 1080p Inggris.** Dalam bahasa yang sama, 1080p menang atas 720p. Di antara rilis dengan bahasa dan resolusi setara, utamakan 200–500 MB, lalu codec hemat dan grup mini-encode. Pertahankan cadangan tanpa label bahasa dari profil saat ini setelah Inggris. Label `Multi-Sub` saja tidak membuktikan adanya subtitle Indonesia.

Pengguna memilih sumber di **Settings → Automatic Downloads** atau saat **Subscribe**, lalu mengonfirmasi anime dan musimnya. Setelah aktivasi, AniBase menjalankan Sonarr dan qBittorrent di latar belakang. Sonarr memantau episode baru. Untuk episode lama, **Missing Episodes** meminta persetujuan per episode.

**Keputusan arsitektur.** Gunakan satu **Torrent RSS Feed** bawaan Sonarr untuk pemantauan. Sumbernya berasal dari feed pilihan pengguna melalui jembatan RSS lokal AniBase. Pencarian interaktif bersifat opsional dan menggunakan adaptor Torznab di dalam AniBase. Untuk Automatic Downloads, paket Linux dan Windows membawa Sonarr dan qBittorrent tanpa Prowlarr atau Jackett. M17 memilih ukuran file sebelum transfer. Tracker privat, klien Usenet, kompresi ulang lewat Tdarr atau Unmanic, serta integrasi situs streaming berada di luar cakupan.

**Urutan kerja.** Dahulukan kebijakan file yang berlaku pada RSS dan unduhan manual. Lanjutkan dengan pencarian di antara entri yang masih ada di feed. Aktifkan **Archive Search** untuk rilis di luar feed hanya setelah ada sumber yang lulus uji cakupan, penggunaan API dan pencocokan. Pengembangan RSS dapat berjalan selama riset sumber arsip berlangsung.

## 1. Temuan riset

Acuan audit adalah kode AniBase `5141a7b` dan manifest paket Linux v2.0.5 dengan **Sonarr 4.0.20.3014** serta **qBittorrent-nox 5.3.1**. Profil revisi 2 memberi +100 untuk subtitle Indonesia, +10 untuk Inggris, +1 untuk 1080p dan −1.000 untuk paket. [Tes profil](../tests/test_sonarr.py) sudah menegaskan bahwa 720p Indonesia menang atas 1080p Inggris. Revisi 3 harus menjaga urutan itu ketika bonus ukuran, codec dan grup ditambahkan. [Sonarr v4][version]

### Perlindungan di kode saat ini

| Jalur | Hasil audit pada revisi 2 | Perubahan M17 |
| --- | --- | --- |
| [Profil Sonarr](../anibase/integrations/sonarr.py) | `_quality_profile` mengizinkan 720p dan 1080p dalam satu grup. `_configuration_matches` membandingkan ID dan status aktif tiap kualitas tanpa memeriksa nilai resolusinya. | Baca ulang seluruh isi grup dan profil seri setelah konfigurasi. Tahan unduhan baru jika profil berubah atau belum terverifikasi. |
| [Preset SubsPlease](../anibase/desktop/rss_matching.py) | Pola judul dan pilihan feed membatasi resolusi. `_releases` bisa membuang pesaing yang berbeda terlalu dini bila seri, musim, episode dan resolusinya sama. | Cocokkan hasil parser Sonarr dengan judul. Pertahankan semua versi yang benar-benar berbeda sampai pemeringkatan. |
| [Custom RSS](../anibase/desktop/custom_rss.py) | `_single_episode` memeriksa pemetaan episode. `_matching_releases` belum menyaring resolusi. | Gunakan pemeriksaan HD yang sama dengan preset sebelum menerbitkan XML. |
| [Pencarian](../anibase/desktop/episode_sources.py) dan [preview](../anibase/desktop/subscription_episodes.py) | Pencarian mengembalikan pasangan GUID dan hash. `_rss_coverage` menganggap adanya hasil cukup untuk menandai ketersediaan. | Sertakan bukti resolusi, ukuran dan alasan penolakan. Bedakan episode di luar feed dari episode yang hanya tersedia dalam SD. |
| [Unduhan pilihan dan Retry](../anibase/desktop/episode_downloads.py) | `_candidate` memeriksa identitas, asal, `approved` dan `downloadAllowed` tanpa memeriksa resolusi atau ukuran sendiri. `_process` mengutamakan hash yang berbeda dari impor terdahulu. | Periksa kelayakan pada hasil pencarian dan sebelum grab. Gunakan riwayat hash hanya jika beberapa kandidat terbaik memiliki skor sama. |

**Uji sintetis pada baseline.** Dari masukan 480p, 720p dan 1080p, preset hanya meneruskan dua versi HD. Custom RSS juga meneruskan 480p dan entri tanpa resolusi. Dengan persetujuan Sonarr tiruan, `_candidate` menerima kedua kasus tersebut. Uji ini berhenti di pemilihan kandidat AniBase. Keputusan Sonarr asli dan jumlah transfer perlu dibuktikan terpisah.

### Kemampuan dan batas sumber

| Sumber | Temuan | Keputusan M17 |
| --- | --- | --- |
| Torrent RSS bawaan Sonarr | Versi 4.0.20.3014 menyatakan `SupportsSearch = false` dan `PageSize = 0`. Sonarr membandingkan entri yang ditemukan saat sinkronisasi dengan episode yang dipantau. [Kode indexer][rss] · [FAQ Sonarr][faq] | Monitoring episode mendatang. Bila entri hilang dari feed, sinkronisasi berikutnya belum tentu melihatnya lagi. |
| SubsPlease | Operator menyediakan feed per resolusi dan gabungan. Fokus yang dinyatakan adalah subtitle Inggris. [Feed resmi][sp] · [Keterangan operator][splang] | Pertahankan preset *preview* yang dipilih host. Feed gabungan memberi Sonarr kesempatan membandingkan 720p dan 1080p. Preset 1080p saja membatasi pilihan ketika semua file melewati batas. |
| Custom RSS, termasuk Nyaa.si | Situs indeks dapat memuat banyak grup dan ukuran berbeda. Servarr mencatat masalah parsing dan pembatasan otomasi Nyaa. [Catatan Servarr][supported] | Terima feed HTTPS pilihan pengguna bila format dan aturan penggunaannya sesuai. Uji metadata, tanggal, ukuran dan identitas unduhan. Pertahankan pilihan manual dan patuhi batas permintaan operator. |
| Erai-raws, Tokyo Toshokan, AniDex | Erai-raws adalah grup rilis. Dua situs lainnya adalah kandidat sumber indeks. Cakupan Indonesia, batas akses otomatis dan format feed masing-masing belum terverifikasi. | Evaluasi satu per satu. Nama grup, label `Multi-Sub` dan situs asal saja belum mengidentifikasi bahasa trek. |
| Arsip pencarian | Sonarr v4 masih memuat definisi AnimeTosho lama. Operator mengumumkan penghentian penambahan torrent pada 9 Mei 2026. [Definisi Sonarr][torznab] · [Pengumuman operator][tosho] | Keluarkan endpoint lama dari kandidat bawaan. Ketersediaan definisi di Sonarr perlu diikuti uji layanan dan izin aktual. |

Pisahkan situs indeks, grup yang menyiapkan rilis, dan tracker yang mempertemukan peer. Sumber katalog episode seperti TVDB, AniList dan TVmaze digunakan untuk identitas dan jadwal. Ketersediaan file harus diperiksa pada sumber rilis. [Protokol BitTorrent][bep3]

### Pengukuran ukuran rilis

Pengukuran pada **3 Januari 2027 pukul 01.54 WITA** memakai satu permintaan HTTPS ke preset 720p dan satu ke preset 1080p. Masing-masing memberikan 50 entri dari 23 Desember 2026 sampai 2 Januari 2027 UTC. Setelah validasi magnet, GUID, tanggal, ukuran dan pola judul episode tunggal, 34 entri per feed cocok dengan parser AniBase. Entri di luar pola dikeluarkan dari statistik. [Preset AniBase](../anibase/desktop/rss_sources.py) · [Parser episode](../anibase/desktop/rss_matching.py) · [Feed SubsPlease][sp]

| Resolusi | Sampel | Median | Rentang | 200–500 MB | ≥ 1,4 GB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 720p | 34 | 450,4 MB | 35,8–871,0 MB | 26 (76,5%) | 0 |
| 1080p | 34 | 1.014,6 MB | 66,1–2.233,4 MB | 2 (5,9%) | 8 (23,5%) |

Angka berasal dari tag ukuran RSS dalam MiB atau GiB yang dikonversi ke MB desimal. Tidak satu pun dari 68 judul lolos pola subtitle Indonesia atau Inggris revisi 2 maupun memuat penanda `x265`, `HEVC` atau `AV1` yang diperiksa. Riset hanya membaca metadata. Ukuran payload sebenarnya, trek, kualitas gambar dan ketersediaan peer memerlukan pengujian tersendiri. Sampel ini hanya mewakili SubsPlease pada periode tersebut. Perbandingan awal tentang cakupan judul ada di [audit feed M15.1](m15-1-batch-b-rss.md).

**Implikasi.** Untuk subtitle yang sama, pilih 1080p sebesar 1.200 MB meskipun tersedia 720p sebesar 450 MB. Jika versi 1080p mencapai 1.400 MB, pilih 720p yang memenuhi syarat. Feed gabungan `subsplease-all` memungkinkan perbandingan itu setelah penyaringan HD. Hormati batas preset `subsplease-1080p` atau `subsplease-720p` yang dipilih pengguna. Jika tidak ada yang lolos, tunggu rilis berikutnya tanpa mengganti sumber. Rilis mini-encode dari grup lain hanya bisa bersaing bila tercantum di sumber aktif. [Daftar preset](../anibase/desktop/rss_sources.py)

### Bukti untuk episode lama

Pada pemeriksaan Linux tanggal 2 Januari, *The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life* S1 berlangganan aktif. Episode 10 dimiliki, 11 dan 12 hilang. Katalog lengkap, tetapi `source_scope: none` dan `selectable: false`. Sonarr hanya memiliki **AniBase RSS**. Pencarian interaktif menghasilkan nol rilis untuk 11 dan 12 pada konfigurasi tersebut. [Riwayat M15.2](m15-sonarr-integration-plan.md#m152)

Sebagai kontrol terpisah, pengujian metadata publik tanggal 3 Januari memakai Internet Archive Advanced Search, `mediatype:movies`, maksimal 10 hasil per kueri. Hasil berikut terbatas pada indeks dan kueri yang dicantumkan. [Advanced Search][ia] · [API metadata][iameta]

| Filter judul | Hasil | Kesimpulan |
| --- | --- | --- |
| `title:"The Laid-Off Cheat-Granting Mage"` | Tiga hasil, yaitu satu video musik buatan penggemar dan episode 1 serta 2. | S1E11 kosong, S1E12 kosong. Ketiga hasil ditolak untuk pilihan tersebut. |
| `title:"Ranma" AND title:"Season 3"` | Nol hasil. | Kueri ini belum memberi bukti tentang episode 11 atau 12 dari versi 2024. Uji ulang dengan identitas seri dan alias yang dikonfirmasi. |
| `title:"Caminandes" AND licenseurl:*` | Lima hasil. Metadata `CaminandesLlamigos` mencantumkan CC BY 3.0 dan satu entri Archive BitTorrent. | Kontrol positif untuk membaca metadata karya berlisensi. Cakupan anime, kesesuaian satu episode dan kompatibilitas Torznab masih perlu dibuktikan. [Metadata item][control] |

**Status sumber produksi.** Belum ada kandidat arsip yang memenuhi kriteria M17. Simpan hasil per judul, musim, episode, waktu, kueri dan alasan penolakan. Gunakan media sintetis untuk pengujian transfer. Sebelum menambahkan sumber bawaan, verifikasi ketentuan akses API, batas polling, kredensial dan hak penggunaan materi.

## 2. Alur layanan dan identitas

1. **AniBase** memeriksa akses host, action token, persetujuan BitTorrent, library dan ruang disk. Instalasi baru menunggu opt-in. Setelah aktivasi, AniBase memulai layanan bersama aplikasi, memulihkannya setelah crash dan menghentikannya saat **Pause** atau **Quit**. **Resume** memakai kembali profil yang sama. Layanan tetap berjalan saat jendela disembunyikan ke tray. [Pengelola layanan](../anibase/desktop/companions.py)
2. **Subscribe** memetakan AniList ID ke pasangan TVDB ID dan musim dengan data Kometa, memeriksa MAL ID bila tersedia, lalu memverifikasi hasil melalui `GET /api/v3/series/lookup?term=tvdb:<id>`. Untuk remake, split cour, konflik ID atau alias ambigu, minta pilihan pengguna. Simpan keputusan bersama folder kanonis dan waktu mulai langganan. [Pemetaan ID](../anibase/integrations/anime_ids.py) · [Pencocokan](../anibase/desktop/subscription_matching.py) · [Kometa][kometa]
3. **Sonarr** menerima atau menggunakan kembali seri dengan `seriesType: "anime"`, `seasonFolder: true` dan profil HD milik AniBase. Pada pembuatan gunakan `monitor: "none"` dan `searchForMissingEpisodes: false`. Setelah verifikasi, aktifkan monitoring episode mendatang pada musim terpilih. Cocokkan nomor absolut dan `SxxExx` dengan tepat satu episode lewat parser Sonarr. Tahan rilis bila pemetaan bertentangan. [Langganan](../anibase/desktop/subscriptions.py) · [Penomoran TheXEM][xem]
4. **RSS** mengikuti jadwal Sonarr. Jembatan AniBase membaca satu feed, memeriksa identitas, tanggal langganan, episode tunggal, resolusi dan ukuran. Singkirkan duplikat berdasarkan GUID, hash atau entri yang benar-benar setara. Tahan konflik identitas. Pertahankan kandidat berbeda meski resolusinya sama. Simpan judul asli dan jaga agar penanda bahasa, codec, grup serta resolusi tetap terbaca setelah normalisasi. [Jembatan RSS](../anibase/desktop/rss_bridge.py)
5. **qBittorrent** menerima pilihan Sonarr melalui WebUI API v2, kategori `anibase`. Simpan transfer di `AniBase Downloads/incomplete` lalu `complete`. Letak bawaan folder kerja di sebelah root library. Validasi pemisahan dari library, Movies dan Auto Import. [Konfigurasi qBittorrent](../anibase/integrations/qbittorrent.py) · [Folder kerja](../anibase/desktop/download_setup.py) · [WebUI API][qapi]
6. **Sonarr** menjalankan Completed Download Handling, menamai episode dan mengimpor ke `<folder seri>/Season NN/<judul> - SxxExx`. Gunakan hardlink bila didukung pada volume yang sama atau salinan bila perlu. Pertahankan file sumber selama dibutuhkan untuk seeding. Watchdog mengindeks hasil. Tampilkan **Play** setelah file dan `file_id` terverifikasi. Pertahankan progres, episode lama dan pilihan subtitle manual. [Impor torrent][faq] · [Konfigurasi impor](../anibase/integrations/sonarr.py)

## 3. Kebijakan rilis Sonarr

### Syarat sebelum mengunduh

- Terapkan satu aturan kelayakan pada preset, Custom RSS, snapshot feed, arsip dan Retry. Cocokkan seri, musim, satu nomor episode dan folder. Tolak paket, rentang episode serta pemetaan ambigu. Periksa file lokal, antrean, riwayat dan ruang disk.
- Izinkan hanya **1080p atau 720p** yang jelas dari judul asli atau metadata sumber tepercaya dan sesuai hasil parser Sonarr. Tolak semua resolusi lain, termasuk `480p`, `480i`, `640x480` dan `848x480`. Tahan rilis dengan penanda yang bertentangan atau resolusi yang tidak dapat diverifikasi. Jangan menyimpulkan HD dari nama feed, grup, codec atau ukuran. Parser Sonarr dapat mengelompokkan `960p` sebagai 720 dan `1440p` sebagai 1080. Periksa penanda asli sebelum normalisasi. [Parser kualitas Sonarr][qparse]
- Untuk RSS, periksa `parsedEpisodeInfo.quality.quality.resolution` dari `GET /api/v3/parse` sebelum menerbitkan item. Untuk pencarian, cocokkan bukti sumber dengan `quality.quality.resolution` dari `GET /api/v3/release`. Uji bentuk JSON pada versi paket. Jika data hilang atau bertentangan, tahan kandidat meskipun Sonarr menyetujuinya. [Hasil parse][parseapi] · [Hasil pencarian][releaseapi]
- Gunakan byte sebagai satuan internal. Sasaran **200.000.000–500.000.000 byte** inklusif. Batas penolakan **≥ 1.400.000.000 byte** per rilis. Angka desimal mengikuti MB dan GB pada permintaan. Di bawah batas tersebut, ukuran baru menentukan pilihan setelah bahasa dan resolusi. [Definisi MB dan MiB][nist]
- Validasi ukuran di jembatan RSS sebelum membuat XML dan di jalur interaktif sebelum `POST /api/v3/release`. Ukuran nol, hilang, tidak valid atau saling bertentangan menahan kandidat. Pertahankan `allowZeroSize: false`. Periksa nilai byte yang diterima Sonarr setelah normalisasi.
- Bedakan panjang berkas `.torrent` dari total isi torrent. Gunakan ukuran payload dari metadata yang dipahami adaptor. Periksa kesesuaian dengan `size` dari Sonarr. Saat hanya tersedia ukuran tampilan yang dibulatkan dekat batas, minta bukti lebih presisi atau tahan kandidat. [RSS enclosure][enclosure] · [Struktur torrent][bep3]
- Magnet bisa memperoleh metadata sebenarnya dari peer setelah dikirim. Saat metadata tersedia, cocokkan `total_size` dan daftar file dengan rilis yang disetujui. Bila melampaui batas, berisi paket atau menunjukkan resolusi terlarang, hentikan hanya transfer terkelola yang cocok, tahan impor dan tampilkan alasan. Uji apakah pemeriksaan selesai sebelum Sonarr memulai impor otomatis. Jika kontrol ini belum bisa dijamin, batasi jalur tersebut ke kandidat dengan metadata terverifikasi sebelum grab. [Metadata magnet][bep9] · [Ukuran qBittorrent][qapi]

**Batas verifikasi.** Metadata HD bisa keliru. Resolusi video sebenarnya baru dapat diperiksa saat data video tersedia. Uji rilis berlabel 1080p dengan video 480p dan laporkan ketidaksesuaian saat terdeteksi. Lindungi file lokal pengguna, termasuk koleksi SD yang sudah ada.

**Temuan parser.** Pada baseline ini `_size_bytes("500 MB")` dan `_size_bytes("500 MiB")` sama-sama menghasilkan `524288000`. Teks `1.31 GB` terbaca `1406601789` byte sehingga bisa salah ditolak. Pisahkan MB/GB desimal dari MiB/GiB biner, uji format lama per penyedia, dan pertahankan angka byte yang sudah eksplisit. Periksa konsistensi jalur preset, Custom RSS dan Torznab. [Parser Custom RSS](../anibase/desktop/custom_rss.py) · [Parser Torznab Sonarr][torparse]

### Quality Profile dan Custom Formats revisi 3

Sonarr membandingkan kualitas sebelum skor Custom Format. Pertahankan satu grup **AniBase HD** yang menyetarakan 720p dan 1080p agar subtitle Indonesia dapat mengalahkan perbedaan resolusi. Nonaktifkan semua kualitas di luar grup. Pertahankan `minFormatScore: 0`, `upgradeAllowed: false` dan `downloadPropersAndRepacks: "doNotPrefer"`. Pemblokiran 480p berlaku pada profil dan pemeriksaan kandidat sebelum skor dihitung. [Urutan pembanding][compare] · [Pengelompokan kualitas][quality] · [Kualitas yang diizinkan][allowed] · [Batas skor][cfmin]

Usulan skor revisi 3 memberi satu bonus bahasa per rilis. 720p mendapat 0 poin resolusi. Dua bonus ukuran sengaja bertumpuk. Setiap format lain hanya dihitung sekali. Nilai 800 MB adalah ambang preferensi tambahan yang perlu dievaluasi dengan sampel produksi.

| Custom Format | Skor | Syarat |
| --- | ---: | --- |
| Indonesian Subtitles | +400 | `Sub Indo`, `Indonesian Subs`, `Bahasa Indonesia` dalam konteks subtitle, `[Subs: ID, EN]` atau daftar bahasa subtitle yang menyebut Indonesia. |
| English Subtitles | +200 | Penanda subtitle Inggris eksplisit tanpa penanda Indonesia. Rilis dwibahasa Indonesia dan Inggris mendapat skor Indonesia saja. |
| 1080p | +100 | `ResolutionSpecification` bernilai 1080. [Pemeriksaan resolusi][rescf] |
| Target Size | +32 | 200–500 MB inklusif. |
| Compact Size | +16 | Ukuran positif hingga 800 MB inklusif. |
| Efficient Codec | +8 | Token HEVC, H.265, x265 atau AV1. Dua variasi penulisan codec pada satu judul mendapat satu bonus. |
| Mini Encode Group | +4 | Grup teridentifikasi sebagai Judas, ASW (AkihitoSubsWeeklies), Ember, Cleo atau DKB. Cocokkan nama atau alias secara utuh. |
| Multi-Sub | +2 | Penanda multi-subtitle. Tanpa daftar bahasa, label ini tetap berstatus bahasa belum diketahui. |
| Episode Packs | −1.000 | Paket terdeteksi, termasuk batch, satu musim penuh atau beberapa nomor episode. |
| Invalid Size | −1.000 | Negasi kondisi `0 < ukuran ≤ 1.399.999.999` byte. |

Gunakan `ReleaseTitleSpecification` untuk penanda judul, `ReleaseGroupSpecification` untuk grup, `ResolutionSpecification` untuk resolusi dan `SizeSpecification` untuk ukuran. Terapkan syarat Inggris dan negasi Indonesia sebagai kondisi wajib di format Inggris. Cek pola dengan mesin regex .NET. Uji tanda kurung, garis bawah, pemisah bahasa dan variasi kapitalisasi. Abaikan `Dual Audio`, `English Dub`, kode `ID` di tengah judul, dan kata `Indo` yang hanya bagian nama seri. [Pencocokan judul][title] · [Identitas grup][group] · [Kondisi wajib][required]

Jika sumber memberi keterangan subtitle terstruktur di luar judul, adaptor boleh menambahkan penanda terkontrol seperti `[Sub Indo]` setelah validasi bahasa. Hindari menyalin deskripsi bebas ke judul. Verifikasi ulang seri dan nomor episode setelah normalisasi. Saat playback, periksa trek dalam video dan sidecar. Pilih subtitle dialog Indonesia, lalu Inggris, dan dahulukan pilihan manual yang tersimpan.

**Konversi ke Sonarr v4.** `SizeSpecification` menguji `size > min` dan `size <= max`. Sonarr mengalikan nilai berlabel GB dengan `2^30`. Untuk rentang byte inklusif `[L, U]`, kirim `min = (L − 1) / 2^30` dan `max = U / 2^30`. Untuk **Invalid Size**, gunakan `min = 0`, `max = 1399999999 / 2^30`, `negate = true`. Pertahankan presisi saat mengirim JSON. Baca kembali nilai dan uji batas di Sonarr. Pengaturan kualitas berbasis durasi dan batas global MiB tetap perlu diperiksa karena keduanya dapat memengaruhi hasil secara terpisah. [SizeSpecification][size] · [Konversi satuan][bytes] · [Batas per durasi][duration] · [Batas global][maximum]

**Waktu rilis.** Skor membandingkan kandidat yang tersedia saat keputusan dibuat. Uji Delay Profile torrent selama 30 menit terhadap kontrol 0 menit. Sonarr menghitung dari waktu unggah dan melewati jeda saat pencarian dipicu pengguna. Matikan bypass kualitas tertinggi selama eksperimen karena kedua resolusi berada di grup yang sama. Bila 1080p muncul sebelum keputusan dan bahasanya sama, pilih 1080p. Setelah 720p diterima, kedatangan 1080p tidak memicu unduhan kedua. Ukur juga kedatangan subtitle Indonesia dan mini-encode selama jeda. [Perilaku jeda][delay] · [Pengaturan Sonarr][settings]

### Hasil simulasi kebijakan

Bonus ukuran, codec, grup dan multi-subtitle berjumlah paling tinggi **62**. Bonus 1080p sebesar **100** selalu lebih besar. Selisih antarbahasa sebesar **200** mengalahkan gabungan resolusi dan semua bonus lain (162). Satu penalti −1.000 menjatuhkan skor di bawah nol.

| Subtitle | Rentang skor 1080p | Rentang skor 720p |
| --- | ---: | ---: |
| Indonesia | 500–562 | 400–462 |
| Inggris | 300–362 | 200–262 |
| Belum diketahui | 100–162 | 0–62 |

Simulasi aritmetika mencakup **1.584 kombinasi** dari tiga kelas bahasa, enam kondisi resolusi (480p, 720p, 1080p, 2160p, kosong, konflik), sebelas ukuran dan delapan kombinasi codec, grup serta multi-subtitle. Sebanyak 384 lolos dan 1.200 ditolak, termasuk seluruh 264 kasus 480p. Keenam rentang skor tidak tumpang tindih. Hasil ini menguji rancangan skor. Keputusan Sonarr asli masih harus diuji.

| Kandidat untuk episode yang sama | Hasil yang diharapkan |
| --- | --- |
| 720p Sub Indo 450 MB melawan 1080p English Subs HEVC 350 MB | 720p Indonesia menang 448 lawan 356. |
| 1080p Sub Indo 1.200 MB melawan 720p Sub Indo Multi-Sub AV1 dari ASW 380 MB | 1080p Indonesia menang 500 lawan 462. |
| 1080p English Subs 1.200 MB melawan 720p English Subs Multi-Sub AV1 dari ASW 380 MB | 1080p Inggris menang 300 lawan 262. |
| 1080p Sub Indo 1.400 MB melawan 720p English Subs 410 MB | Tolak 1080p karena ukuran. Pilih 720p Inggris dengan skor 248. |
| 1080p Multi-Sub AV1 320 MB tanpa daftar bahasa melawan 720p English Subs 620 MB | 720p Inggris menang 216 lawan 158. |
| 1080p Sub Indo HEVC dari ASW 380 MB melawan 1080p Sub Indo 1.200 MB | Versi hemat menang 560 lawan 500. |
| 480p Sub Indo 200 MB melawan 720p English Subs 620 MB | Singkirkan 480p sebelum pemeringkatan. Pilih 720p Inggris. |
| Hanya tersedia 480p, termasuk saat Retry | **No HD release available**. Nol transfer. |
| Judul 1080p dengan hasil parse 480, atau resolusi kosong | **Could not verify resolution**. Nol transfer. |
| Satu-satunya kandidat 1080p berukuran 1,5 GB | **No release within size limit**. Nol transfer. |

### Migrasi dan pemulihan

1. Tingkatkan `RELEASE_PROFILE_REVISION` dari 2 ke 3 melalui `resume_pending_setup`. Perbarui profil terkelola dengan ID yang sama. Pertahankan langganan, folder, `since`, pilihan feed dan antrean yang sudah terkonfirmasi. [Pemulihan setup](../anibase/desktop/download_configuration.py)
2. Sebelum membuka kembali RSS dan grab manual, baca ulang profil, skor, aturan dan `qualityProfileId` tiap seri terkelola. Telusuri juga kualitas di dalam grup. Himpunan resolusi aktif harus tepat `{720, 1080}` dalam satu grup. Ulangi saat Resume, restart atau pemulihan dari kegagalan sebagian. Jika verifikasi gagal, tahan permintaan baru dan tawarkan perbaikan.
3. Revisi profil `release_profile_revision` terpisah dari `config["revision"]` yang mengikat sumber. Ikat cache, cursor, pilihan bertanda tangan dan pekerjaan tertunda ke keduanya. Setelah migrasi, periksa ulang permintaan lama sebelum grab. Rekonsiliasi permintaan dengan status pengiriman belum pasti sebelum mencoba lagi. Uji migrasi berulang tanpa duplikasi profil maupun transfer.

## 4. Pencarian episode lama

Pertahankan satu indexer **AniBase RSS** untuk monitoring. Bila pengguna mengaktifkan pencarian, kelola paling banyak satu **AniBase Episode Search** interaktif di Sonarr, dengan RSS dan pencarian otomatis pada indexer kedua dinonaktifkan. Adaptor berjalan di loopback sebagai bagian dari AniBase. [Implementasi sumber episode](../anibase/desktop/episode_sources.py)

| Mode | Perilaku |
| --- | --- |
| `none` | Tampilkan episode yang hilang serta **Source not configured**. **Subscribe** biasa tetap tersedia. |
| `rss_window` | Gunakan snapshot feed pilihan **sebelum** penyaringan tanggal langganan. Periksa identitas, tanggal tayang, file lokal, resolusi dan ukuran. Hanya episode dengan kandidat yang lolos dapat dipilih. Tampilkan **Outside the current feed** hanya jika pemeriksaan berhasil dan episode tidak ditemukan. |
| `archives` | Satu sumber arsip tervalidasi melayani kueri per episode. Pengguna boleh meminta pencarian episode yang sudah tayang dan belum dimiliki. Periksa hasil dengan aturan HD dan ukuran yang sama sebelum mengizinkan transfer. |

### Kontrak adaptor dan Settings

- Di **Settings → Automatic Downloads → Archive Search**, sediakan **Test**, **Save**, **Replace** dan **Remove** dari host dengan action token. Aktifkan opsi sesuai kemampuan yang sudah terbukti. Dialog **Missing Episodes** mengarah ke bagian yang bisa dipakai. Hilangkan kebutuhan mengedit `episode-source.json` atau membuka panel Sonarr.
- Uji `t=caps`, kategori anime 5070, `t=tvsearch` dengan `q/season/ep` serta `t=search` dengan alias dan nomor absolut. Sonarr memakai generator Newznab untuk Torznab. Pada seri Anime, kueri absolut dapat berbeda dari pemeriksaan awal AniBase. Cocokkan hasil keduanya ke TVDB, musim, ID episode Sonarr, GUID dan infohash yang sama. [Torznab][torznab] · [Generator kueri anime][query]
- Kontrak sekarang menerima adaptor HTTP di `127.0.0.1` tanpa kredensial dan `downloadUrl` dari origin yang sama. Pertahankan pembatasan tersebut. Jika sumber memerlukan kunci, simpan di server dan gunakan referensi lokal berumur pendek untuk rilis yang lolos. Uji magnet secara khusus karena Sonarr dapat memilih `magnetUrl` terpisah. Tolak jalur yang melewati validasi tujuan atau mengganti hash. [Klien torrent Sonarr][torrent] · [Pemeriksaan kandidat](../anibase/desktop/episode_downloads.py)
- Pertahankan cache dan jeda RSS. Untuk preview `rss_window`, periksa maksimal delapan episode per halaman dengan cursor bertanda tangan selama 120 detik. Gunakan hasil cache untuk status. Bedakan **Source not checked**, **Rate limited**, **Search unavailable**, **No matching release** dan tiga alasan penolakan pada tabel simulasi. Tampilkan alasan penolakan hanya jika tidak ada kandidat yang lolos. HTTP 429 mengikuti `Retry-After`. Gangguan arsip dan penolakan kandidat tidak boleh mematikan monitoring RSS. [Preview](../anibase/desktop/subscription_episodes.py)
- Saat mengganti sumber, uji kandidat dahulu. Pertahankan konfigurasi lama jika gagal. Setelah timeout penulisan, baca kembali keadaan Sonarr sebelum mencoba lagi. Simpan revisi baru setelah konfirmasi. Batalkan pilihan yang terikat sumber lama, pertahankan ID langganan, `since`, antrean aktif, file dan progres.

### Dari pilihan ke pemutaran

Pertahankan `POST /api/subscriptions/episode-downloads` beserta subrute `/episode-downloads/status` dan `/episode-downloads/retry` di bawah `/api/subscriptions`. Batasi pilihan ke konteks bertanda tangan dan kunci idempotensi. `202` berarti permintaan tersimpan. Tampilkan **Queued** setelah ada bukti antrean. Periksa kembali episode, storage, profil dan sumber sesaat sebelum grab. [API AniBase](../anibase/web/api/subscription_routes.py) · [Jurnal unduhan](../anibase/desktop/episode_download_store.py)

1. Ambil `GET /api/v3/release?episodeId=…`. Periksa identitas, asal, GUID, hash, ukuran, resolusi dan persetujuan Sonarr. Sisakan kandidat yang memenuhi semua syarat. Periksa ulang hasil untuk Retry.
2. Pertahankan urutan Sonarr di antara rilis yang lolos. Verifikasi skor dan urutan terhadap tabel simulasi. Untuk episode yang pernah diimpor lalu dihapus, preferensi hash selain `previous_completion.download_id` hanya berlaku di antara kandidat dengan skor terbaik yang sama. Jika satu-satunya alternatif menurunkan bahasa atau resolusi, pertahankan pemenang yang masih layak.
3. Periksa kembali bukti rilis sebelum mengirim `guid` dan `indexerId` ke `POST /api/v3/release`. Jika hasil kedaluwarsa, cari dan validasi ulang. Jika respons grab hilang, rekonsiliasi antrean dan riwayat berdasarkan episode serta hash sebelum mengizinkan Retry. [ReleaseController][release]

## 5. Isolasi Linux dan Windows

| Komponen | Linux x86-64 | Windows x86-64 |
| --- | --- | --- |
| Profil baru | `$XDG_DATA_HOME/AniBase/automatic-downloads/`, bawaan `~/.local/share/AniBase/automatic-downloads/` | `%LOCALAPPDATA%\AniBase\automatic-downloads` |
| Sonarr | `Sonarr -data=<profil>/sonarr -nobrowser` | `Sonarr.Console.exe /data=<profil>\sonarr /nobrowser` |
| qBittorrent | `qbittorrent-nox --profile=<profil>/qbittorrent --webui-port=18981 --confirm-legal-notice` | `qbittorrent-nox.exe --profile=<profil>\qbittorrent --webui-port=18981 --confirm-legal-notice` |

- Ambil executable dari `tools/companions/` dengan manifest platform yang sesuai. Gunakan argumen terpisah untuk path yang mengandung spasi. Pertahankan profil lama `complete/` jika sudah dipakai. Kunci profil lintas proses, periksa identitas layanan dan tangani port terpakai tanpa menghentikan aplikasi lain. [Manifest](../anibase/desktop/companion_manifest.py) · [Peluncur](../anibase/desktop/companions.py) · [Argumen qBittorrent][qcmd]
- Batasi administrasi ke `127.0.0.1` dengan autentikasi. Port qBittorrent `18981`, Sonarr `18982` dan jembatan RSS `18983`. Pisahkan trafik administrasi dari koneksi peer. Saat opt-in jelaskan pertukaran data dengan peer, kemungkinan unggah dan penggunaan konten yang diizinkan. Bila pengguna mengandalkan VPN, verifikasi pengikatan antarmuka dan perilaku saat koneksinya putus sebelum menjanjikan perlindungan. [BitTorrent][bep3] · [Hak penggunaan][rights] · [Panduan qBittorrent][vpn]
- Di Windows gunakan `popen_hidden_subprocess` pada startup, Retry dan pemulihan otomatis. Pertahankan `CREATE_NO_WINDOW`, `STARTF_USESHOWWINDOW`, `SW_HIDE` dan keluaran log terarah. Uji dari shortcut desktop dan tray di Windows native, termasuk saat satu layanan crash. [Helper AniBase](../anibase/utils.py) · [Python subprocess][python] · [Microsoft][win]
- Uji playback video H.264, HEVC 8/10-bit dan AV1 di perangkat sasaran. Dukungan dekode berbeda menurut browser, perangkat keras dan OS. Verifikasi jalur Player, FFmpeg dan pemutar eksternal yang sudah tersedia. Ukur ketajaman pada adegan bergerak, teks kecil, warna gelap dan subtitle dengan klip uji yang sama. Ukuran dan nama codec hanya petunjuk. [Dukungan codec][codec]

## 6. Tahapan implementasi dan bukti kelulusan

| Tahap | Perubahan | Bukti sebelum lanjut |
| --- | --- | --- |
| A. Kelayakan rilis | Satukan pemeriksaan resolusi dan ukuran untuk preset, Custom RSS dan adaptor pencarian. Pertahankan rilis berbeda pada resolusi yang sama. | Uji urutan terbalik, duplikat, SD, konflik judul dan parser, unit desimal dan biner, paket, byte kosong dan ukuran berkonflik. |
| B. Profil Sonarr | Terapkan migrasi revisi 3. Perluas pembuat Custom Format yang kini hanya mengenal field `value` untuk mengisi `min` dan `max` dari `customformat/schema`. Dukung beberapa kondisi serta `negate` dan `required` per spesifikasi. [Integrasi Sonarr](../anibase/integrations/sonarr.py) · [Skema API][schema] | Uji instalasi baru, migrasi, restart, kegagalan sebagian dan profil yang berubah. Buktikan urutan skor menggunakan Sonarr paket. |
| C. Feed dan episode pilihan | Aktifkan adaptor snapshot pada profil uji. Terapkan pemeriksaan HD dan ukuran pada preview, pemilihan, pengiriman dan Retry. | Uji Sonarr dan qBittorrent asli dengan feed, torrent dan media sintetis. Catat nol transfer untuk kandidat terlarang dan satu transfer untuk pemenang, lalu periksa impor dan playback. |
| D. Arsip dan Settings | Pilih satu kandidat yang diizinkan. Verifikasi kemampuan API, kategori, nomor, batas permintaan, kegagalan dan alias menggunakan metadata. Lanjutkan konfigurasi arsip produksi bila lolos. | Temukan minimal satu rilis lama yang tepat di luar RSS. Catat hasil untuk S1E11 dan S1E12 judul contoh secara terpisah. Uji ganti, lepas dan rollback dari Settings. |
| E. Verifikasi platform | Jalankan skenario berikut di Linux dan Windows native pada profil baru serta upgrade M15. | Catat versi, OS, keputusan Sonarr, jumlah transfer, hasil impor, playback, progres dan temuan per platform. |

### Tes regresi yang perlu diperbarui

- [Profil Sonarr](../tests/test_sonarr.py) dan [RSS M15](../tests/test_m15_rss.py) perlu menguji urutan lengkap serta rentang skor. Ganti asumsi lama bahwa 1080p bernilai +1 dan semua kondisi selain resolusi berupa regex. Uji `SizeSpecification`, kondisi wajib dan negasi.
- [Preset](../tests/test_rss_matching.py), [Custom RSS](../tests/test_custom_rss.py) dan [unduhan pilihan](../tests/test_episode_downloads.py) perlu menyertakan data kualitas dan ukuran yang realistis pada kasus sukses. Tambahkan kasus data hilang dan respons `approved: true` dengan resolusi 480p. Periksa bahwa tidak ada XML rilis terlarang atau POST grab.
- [Preview](../tests/test_subscription_episodes.py) dan [dialog episode](../tests/test_m15_episode_dialog_browser.py) perlu membedakan feed kosong, hanya SD, resolusi tidak terverifikasi dan ukuran berlebih. Uji halaman lanjutan, pergantian profil, Retry dan hash lama.

### Kriteria penerimaan

Untuk setiap skenario, catat GUID dan hash kandidat, alasan penolakan di AniBase, hasil RSS atau pencarian, keputusan Sonarr dan penambahan torrent di qBittorrent. Pada jalur manual, hitung juga permintaan `POST /api/v3/release`. Cocokkan per hash agar transfer lain dan antrean lama tidak memengaruhi hasil. Gunakan media sintetis.

- [ ] Sebelum opt-in kedua pendamping berhenti. Setelah aktivasi, startup, Pause, Resume, crash, restart dan Quit bekerja pada profil terisolasi. Layanan Windows berjalan tanpa jendela terminal. Aksi LAN dan token salah ditolak.
- [ ] Sonarr mengenali anime dan musim yang benar untuk nomor absolut, alias dan folder bertingkat. Kasus ambigu meminta konfirmasi. Monitoring mulai sesuai `since` dan melewati file yang sudah ada.
- [ ] Uji preset gabungan, Custom RSS, snapshot, arsip dan Retry dengan 480p saja, 480p berlabel Indonesia melawan HD Inggris, resolusi tidak diketahui, konflik metadata dan 2160p. Kandidat terlarang menghasilkan nol permintaan grab dan nol transfer baru di qBittorrent. Setelah penolakan, rilis HD yang layak masih bisa diproses.
- [ ] Sonarr asli menghasilkan pemenang yang sama dengan tabel simulasi pada RSS dan pencarian interaktif, termasuk saat urutan masukan dibalik. Pastikan 720p Indonesia mengalahkan 1080p Inggris dan 1080p mengalahkan 720p pada bahasa yang sama. Uji 0, 190.000.000, 199.999.999, 200.000.000, 500.000.000, 500.000.001, 800.000.000, 800.000.001, 1.399.999.999, 1.400.000.000 dan 1.400.000.001 byte.
- [ ] Aktifkan 480p secara sengaja pada profil uji dan coba gunakan pilihan lama setelah migrasi. Verifikasi bahwa pemeriksaan profil menghentikan grab baru sampai profil pulih. Restart dan Resume menjaga ID, file, progres dan transfer yang telah disetujui.
- [ ] Uji label Indonesia, Inggris, multi-subtitle tanpa daftar bahasa, audio saja, codec ganda, nama grup palsu, paket dan ukuran magnet yang berbeda dari metadata awal. Catat keputusan serta alasan. Bandingkan jeda RSS 0 dan 30 menit.
- [ ] Dengan episode 1–10 dimiliki, 11 tersedia di RSS dan 12 hanya di arsip, memilih 12 menghasilkan satu unduhan. Episode 11 tetap hilang dan 13 tetap dipantau. Pilihan kosong menjalankan Subscribe biasa.
- [ ] Penggantian sumber yang gagal menjaga konfigurasi aktif. Status sumber kosong, belum diperiksa, rate limit, koneksi gagal, rilis ditolak dan hasil kosong dapat dibedakan. Tombol Settings membuka bagian yang sesuai.
- [ ] Klik ganda, dua tab, timeout, restart, Retry dari halaman lanjutan, unsubscribe, disk terputus dan file yang muncul setelah preview aman dari transfer ganda atau salah tujuan. Retry hanya memproses episode gagal.
- [ ] Impor menjaga progres dan file lama. Play tersedia setelah indexing dan bisa melakukan seek. Subtitle Indonesia, fallback Inggris dan pilihan manual bekerja. Dialog bisa dipakai dengan keyboard pada empat tema dan lebar 320–1440 px.

**Status verifikasi M17 per 3 Januari 2027.** Audit kode `5141a7b`, pengukuran metadata, uji sintetis dan simulasi skor selesai. Sebanyak 100 tes baseline lulus dalam tujuh modul (`test_sonarr`, `test_rss_matching`, `test_rss_sources`, `test_custom_rss`, `test_m15_rss`, `test_episode_downloads` dan `test_subscription_episodes`). Pemeriksaan HD tambahan, profil revisi 3, adaptor snapshot, sumber arsip produksi, Settings dan pengujian integrasi lintas platform masih direncanakan. [Riwayat verifikasi M15.2](m15-sonarr-integration-plan.md#m152)

[version]: https://github.com/Sonarr/Sonarr/releases/tag/v4.0.20.3014
[rss]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssIndexer.cs#L14
[faq]: https://wiki.servarr.com/sonarr/faq
[sp]: https://subsplease.org/rss-feeds/
[splang]: https://subsplease.org/2020/11/28/hello-world/
[supported]: https://wiki.servarr.com/sonarr/supported
[torznab]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Indexers/Torznab/Torznab.cs
[tosho]: https://ipv4.animetosho.org/about/news
[bep3]: https://www.bittorrent.org/beps/bep_0003.html
[ia]: https://archive.org/advancedsearch.php
[iameta]: https://archive.org/developers/md-read.html
[control]: https://archive.org/metadata/CaminandesLlamigos
[kometa]: https://github.com/Kometa-Team/Anime-IDs
[xem]: https://wiki.servarr.com/sonarr/xem-guide
[qapi]: https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29
[nist]: https://physics.nist.gov/cuu/Units/binary.html
[enclosure]: https://www.rssboard.org/rss-specification
[torparse]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Indexers/Torznab/TorznabRssParser.cs
[bep9]: https://www.bittorrent.org/beps/bep_0009.html
[compare]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/DownloadDecisionComparer.cs#L27-L41
[quality]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Profiles/Qualities/QualityProfile.cs#L49-L82
[cfmin]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/Specifications/CustomFormatAllowedByProfileSpecification.cs
[qparse]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Parser/QualityParser.cs#L44
[parseapi]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Api.V3/Parse/ParseResource.cs
[releaseapi]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Api.V3/Indexers/ReleaseResource.cs
[allowed]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/Specifications/QualityAllowedByProfileSpecification.cs
[rescf]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/CustomFormats/Specifications/ResolutionSpecification.cs
[title]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/CustomFormats/Specifications/ReleaseTitleSpecification.cs
[group]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/CustomFormats/Specifications/ReleaseGroupSpecification.cs
[required]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/CustomFormats/SpecificationMatchesGroup.cs
[size]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/CustomFormats/Specifications/SizeSpecification.cs
[bytes]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Common/Extensions/NumberExtensions.cs#L29-L46
[duration]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/Specifications/AcceptableSizeSpecification.cs
[maximum]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/Specifications/MaximumSizeSpecification.cs
[delay]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/DecisionEngine/Specifications/RssSync/DelaySpecification.cs
[settings]: https://wiki.servarr.com/sonarr/settings
[query]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Indexers/Newznab/NewznabRequestGenerator.cs#L364-L402
[torrent]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Download/TorrentClientBase.cs
[release]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Api.V3/Indexers/ReleaseController.cs
[qcmd]: https://github.com/qbittorrent/qBittorrent/blob/release-5.3.1/src/app/cmdoptions.cpp
[rights]: https://www.wipo.int/en/web/copyright/faq-copyright
[vpn]: https://github.com/qbittorrent/wiki/blob/master/How-to-bind-your-vpn-to-prevent-ip-leaks.md
[python]: https://docs.python.org/3.12/library/subprocess.html#subprocess.CREATE_NO_WINDOW
[win]: https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags
[codec]: https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Formats/Video_codecs
[schema]: https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/Sonarr.Http/ClientSchema/SchemaBuilder.cs
