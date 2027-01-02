---
type: audit
status: reference
date: 2027-01-01
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
---

# M15.1 Batch B — Kelayakan RSS bawaan

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `audit` | `reference` | 2027-01-01 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

AniBase sekarang menawarkan **Custom RSS** dan tiga pilihan opt-in **SubsPlease (preview)**. Satu sumber melayani langganan dan feed tidak berpindah otomatis. Preset mengecek alias, musim dan penomoran, lalu menyerahkan rilis yang cocok ke Sonarr. Angka 5/13 di audit ini berasal dari uji penguraian judul asli oleh Sonarr sebelum jembatan tersebut. [Pilihan RSS](../anibase/desktop/rss_sources.py) · [Pencocok preset](../anibase/desktop/rss_matching.py) · [Revisi implementasi](m15-sonarr-integration-plan.md#m151-batch-i--pencocokan-rilis-anime-1-januari-2027)

Feed RSS produksi saat ini dipakai untuk pemantauan. Pengujian pencarian snapshot memerlukan adaptor Torznab loopback yang dipasang secara eksplisit. Rencana adaptor yang dikelola AniBase dan pencarian arsip ada di [M17](m17-archive-search-plan.md).

> Bagian di bawah mencatat audit, desain dan verifikasi pada milestone awal. Nama file, perintah, hasil tes dan artefak dari periode itu mengikuti baseline yang tercatat.

**Keputusan 1 Januari 2027.** Belum ada sumber yang lolos untuk dijadikan bawaan AniBase Local. Pertahankan Custom RSS dan aktivasi oleh pengguna. SubsPlease adalah kandidat uji lanjutan. Membaca XML berhasil, tetapi Sonarr hanya mengenali 5 dari 13 episode dengan judul asli. Syarat pemakaian untuk instalasi publik dalam jumlah banyak dan ketersediaan subtitle Indonesia belum terverifikasi.

## Sumber dan batas penggunaan

- [SubsPlease](https://subsplease.org/rss-feeds/) menyediakan feed magnet dan torrent per resolusi serta gabungan. [Penjelasan operator](https://subsplease.org/2020/11/28/hello-world/) menyebut fokus pada subtitle Inggris. Halaman yang ditinjau tidak memberi kepastian tentang batas polling untuk aplikasi pihak ketiga, persetujuan menjadikannya preset distribusi, maupun izin untuk setiap rilis.
- [Shana Project](https://www.shanaproject.com/help/feeds/) menyediakan feed publik berisi 50 entri. [Panduan otomatisasi](https://www.shanaproject.com/help/client/) mengarahkan pengguna ke feed privat masing-masing. Respons publik memuat cache-control max-age 14.400 detik. Ini informasi cache HTTP, bukan izin polling empat jam sekali. Feed privat tidak diuji.
- [Servarr](https://wiki.servarr.com/en/sonarr/troubleshooting) mencatat risiko pemblokiran IP di Nyaa. [Anime Tosho](https://animetosho.org/about/shutdown2) mengumumkan penghentian layanan. Keduanya dikeluarkan dari pilihan awal. [Ani-One Indonesia](https://www.youtube.com/channel/UCUn0hEbVJc273anl_0ozDMQ) merupakan kanal video. Belum ditemukan feed torrent publik yang terdokumentasi untuk integrasi ini.

## Pengukuran sumber

Satu pengambilan HTTPS per varian, 1 Januari 2027 pukul 07.06 UTC, tanpa akun, cookie pribadi atau API key. Jalur SubsPlease tanpa garis miring akhir merespons 301 ke jalur dengan garis miring pada host yang sama. Kelima XML yang diperiksa merespons 200. Masing-masing memuat 50 judul, 50 GUID unik dalam snapshot, 50 tautan dan 50 tanggal publikasi. Rentang dihitung dari pubDate terlama sampai terbaru.

| Sumber | Rentang | Ukuran tercantum | Tujuan dari XML asli | Uji format Sonarr |
| --- | --- | ---: | --- | --- |
| SubsPlease magnet gabungan | 2 hari 16 jam 05 menit | 50/50 | 50 magnet | 200 |
| SubsPlease magnet 1080p | 8 hari 17 jam 05 menit | 50/50 | 50 magnet | 200 |
| SubsPlease magnet 720p | 8 hari 17 jam 05 menit | 50/50 | 50 magnet | 200 |
| SubsPlease torrent gabungan | 2 hari 16 jam 05 menit | 50/50 | 50 URL nyaa.si dengan path /view/ | 200, unduhan langsung belum terbukti |
| Shana Project publik | 1 hari 03 jam 41 menit | 0/50 | 42 nyaa.si, 6 onalrie.app, 2 www.anirena.com | 400, ukuran konten tidak ditemukan |

Uji memakai Sonarr Linux 4.0.20.3014 dari masukan v2.0.5, profil sementara, jaringan yang hanya memiliki loopback, dan pengaturan allowZeroSize=false. XML disajikan ulang lewat HTTP lokal, dengan GUID sintetis dan magnet inert atau tautan example.invalid. POST /api/v3/indexer/test hanya menguji bentuk feed ini. Tidak ada klien unduhan, transfer, seeding, pengujian ketersediaan peer atau pemeriksaan berkas media. [Uji awal M15](m15-sonarr-integration-plan.md#9-hasil-batch-a) tetap menjadi pembanding terpisah.

Tidak ada judul pada kelima snapshot yang memicu aturan penanda subtitle Indonesia atau Inggris milik AniBase. Bahasa trek aktual tidak diketahui. Tidak adanya label bukan bukti bahwa subtitle tidak ada.

## Cakupan 25–31 Desember 2026

Ini studi retrospektif atas satu pekan kalender UTC berdasarkan pubDate, tanpa pemantauan terus-menerus. Feed magnet gabungan hanya menjangkau sebagian pekan dan memuat 24 entri paket. Dua feed per resolusi masing-masing berisi 38 entri dalam pekan tersebut, dengan 27 episode tunggal dan 11 paket. Daftar judul dan nomor identik di kedua resolusi. Angka keduanya tidak dijumlahkan.

Sebagai pembanding, [jadwal TVmaze](https://www.tvmaze.com/api) untuk Jepang pada tujuh tanggal itu memuat 32 ID TVDB unik setelah menyaring Animation, airdate dalam periode, dan episode bernomor. Perbandingan judul secara manual menghasilkan 13 seri dengan identitas episode yang diuji di bawah, 7 kemungkinan tambahan, satu hanya dalam paket (Spirit Circle), dan 11 tanpa padanan yang teridentifikasi. Tujuh kandidat tambahan meliputi Firefly Wedding, A Certain Dark Item, The Vermilion Mask, Battle Spirits, Monogatari, The Reincarnated Elf dan The Fledgling Demon Lord's Starter Shop. Jadwal lokal, penomoran dan waktu rilis dapat berbeda. Sampel 13 dipilih dari irisan sumber, sehingga hasil parser tidak mengukur persentase seluruh anime ongoing yang tersedia.

Untuk Nia Liston, [Skyhook TVDB 473266](https://skyhook.sonarr.tv/v1/tvdb/shows/en/473266) mencatat episode reguler 12 pada 22 Desember dan 13 pada 5 Januari. Judul itu tidak dihitung sebagai kegagalan dalam pekan ini.

## Pencocokan episode

Katalog uji memuat 13 seri tanpa monitoring atau pencarian otomatis. Metadata publik Skyhook disajikan ulang secara lokal. Target ditentukan dari ID seri dan episode reguler dalam jadwal Skyhook. GET /api/v3/parse dinilai berhasil hanya jika menghasilkan tepat satu pasangan seri, musim dan episode yang benar. Kedua resolusi menghasilkan hasil yang sama.

| Judul RSS | TVDB | Target | Sonarr langsung | Eksperimen alias M15 |
| --- | ---: | --- | --- | --- |
| Tantei wa Mou, Shindeiru. S2 13 | 397197 | S02E13 | — | — |
| PSYREN 10 | 471609 | S01E10 | Cocok | Cocok |
| Ace of Diamond Act II S2 25 | 273005 | S04E25 | — | Cocok |
| Hotel Inhumans S2 13 | 456463 | S02E13 | — | Cocok |
| Dragon Ball Super - Beerus 12 | 473154 | S01E12 | Cocok | Cocok |
| Shinja Zero no Megami-sama to Hajimeru Isekai Kouryaku 12 | 472640 | S01E12 | — | Cocok |
| Saikyosoubi 13 | 459942 | S01E13 | — | Cocok |
| Meitantei Precure! 47 | 470961 | S01E47 | — | Cocok |
| Kyoufu Collector 12 | 471316 | S01E12 | — | Cocok |
| Black Clover 183 | 331753 | S02E13 | Cocok | Cocok |
| Zombie Sagashitemasu 12 | 468324 | S01E12 | — | — |
| Detective Conan 1225 | 72454 | S34E39 | Cocok | Cocok |
| Rilakkuma 38 | 472971 | S01E38 | Cocok | Cocok |

- **Judul asli dalam Sonarr** menghasilkan 5/13 tepat, 8 tanpa pasangan dan 0 salah. Empat belas episode kontrol di luar 13 seri tidak dipasangkan.
- **Eksperimen offline** menghasilkan 11/13 tepat dengan alias ASCII dari katalog studi M15 dan Skyhook. Dua judul belum dikenali. Tidak ada kontrol yang salah cocok. Uji replay 1080p juga mengeluarkan seluruh 11 paket. Kode eksperimen ini hanya berjalan dalam tes.
- **Kontrol dengan jawaban diketahui** menghasilkan 13/13 tepat di Sonarr ketika nama kanonis dan SxxExx dimasukkan berdasarkan target. Ini hanya membuktikan bahwa format tersebut dapat dipahami setelah identitas diketahui.
- **Waktu** perlu diukur ulang. Untuk 12 dari 13 episode, pubDate di kedua resolusi mendahului airDateUtc Skyhook. Contohnya PSYREN 10 pada 28 Desember memiliki pubDate 06.31 UTC untuk 1080p dan airDateUtc 14.00 UTC. Catat waktu pertama terlihat dalam pengamatan berikutnya. Jangan memakai selisih kedua kolom sebagai latensi atau menyimpulkan zona waktu tertentu.

## Implikasi untuk Batch C dan D

1. Pertahankan satu sumber aktif dan URL pengguna. Jangan mengaktifkan fallback lintas penyedia sampai ketentuan, frekuensi polling dan izin konten terverifikasi. Hindari mengubah konfigurasi pengguna lama.
2. Bedakan konektivitas, penerimaan format, kecocokan episode dan bahasa. Feed gabungan memberi pilihan resolusi tetapi retensinya pendek pada sampel ini. Feed satu resolusi memperpanjang rentang pada sampel ini dengan konsekuensi tidak ada pilihan resolusi lain.
3. Tolak paket satu musim untuk langganan episode mendatang. Cegah duplikasi lintas resolusi, GUID dan versi rilis berdasarkan identitas seri, musim dan episode. Uji judul ambigu, bagian musim, penomoran absolut, alias baru, dan episode yang muncul sebelum jam tayang.
4. Sebelum memilih preset, verifikasi izin operator dan kebijakan polling, amati waktu kemunculan selama sepekan secara langsung bila diizinkan, lalu uji transfer dan subtitle dengan media yang diizinkan. Pengujian native Windows tetap bagian dari validasi lintas platform.

## Reproduksi offline

[Data uji](../tests/m15_1_week.json) memuat nama, alias, nomor dan target tanpa tautan unduhan, hash torrent atau kredensial. [Tes regresi](../tests/test_m15_rss.py) memakai XML sintetis dan menguji pemetaan lokal, kontrol negatif dan penyaringan paket. Tes ini tidak menjalankan Sonarr atau menghubungi penyedia.

```bash
python -m unittest tests.test_m15_mapping tests.test_m15_rss -v
```

SHA-256 XML setelah dekompresi untuk membedakan snapshot saat audit ulang.

| Snapshot | SHA-256 |
| --- | --- |
| Magnet gabungan | `08da0b4c0aad0a11fa33d64d9751e4ad523c1233a0c2da10df1fba3a57b2c404` |
| Magnet 1080p | `f131a9198a4d2f452dc7d11295bf3c7b84c748ec7a8f446e13bb3a42413b489a` |
| Magnet 720p | `0a719b901c7e7e8cbb1155c2b2274e3b28c924620a1e6f50f96de46e40333659` |
| Torrent gabungan | `4fe2a7c9f7bed477e49b063ff4c6152efa1421827b23f4d645f7de41442849cb` |
| Shana Project | `d9f46a38c589f2c4dff83f79c8b9fbf863bbaf1b38b52941e14c6ed12d273fde` |
