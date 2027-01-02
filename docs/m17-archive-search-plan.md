---
status: planned
depends_on: M15.2
---

# M17 — Pencarian Episode Lama

Pengguna dapat membuka **Settings → Automatic Downloads → Archive Search**, memeriksa satu sumber pencarian yang didukung, lalu meminta unduhan episode lama dari **Missing Episodes**. Setelah verifikasi, hanya episode yang dipilih pengguna yang boleh masuk antrean. [M15.2](m15-sonarr-integration-plan.md#m152) memuat riwayat implementasi dan pengujian alur unduhan.

## Baseline yang sudah dibuktikan

Pada instalasi Linux yang sedang berjalan, langganan *The Laid-Off Cheat-Granting Mage Enjoys a Second Lease on Life* Season 1 aktif. API AniBase mengonfirmasi katalog lengkap, episode 10 ada di library, serta episode 11 dan 12 berstatus `missing` dengan `selectable: false` dan `source_scope: none`.

Sonarr 4.0.20.3014 hanya memiliki **AniBase RSS**, dengan RSS aktif dan `supportsSearch: false`. Pencarian langsung di Sonarr mengembalikan nol rilis untuk kedua episode pada konfigurasi tersebut. Ketersediaannya di indexer lain belum dibuktikan. Tautan **Open Automatic Downloads Settings** sekarang membuka pengaturan RSS. Pengaturan sumber arsip belum tersedia di sana. [Implementasi RSS Sonarr](https://github.com/Sonarr/Sonarr/blob/v4.0.20.3014/src/NzbDrone.Core/Indexers/TorrentRss/TorrentRssIndexer.cs#L14)

## Cakupan

- Kelola satu indexer pencarian Torznab melalui AniBase. Pakai [adaptor loopback yang sudah ada](../anibase/desktop/episode_sources.py) dan [alur pencarian serta pengambilan rilis Sonarr](../anibase/desktop/episode_downloads.py) sebagai titik awal. Validasi ulang asumsi adaptor terhadap sumber yang dipilih sebelum menetapkan kontrak produksi.
- Pertahankan RSS untuk monitoring. Indexer arsip dipakai untuk pencarian interaktif atas permintaan. Pertahankan ID langganan, pemantauan episode mendatang, antrean, file, dan progres tontonan saat sumber ditambah, diganti, atau dilepas.
- Paket tetap membawa Sonarr dan qBittorrent. Uji satu sumber sebelum memutuskan perlunya Prowlarr atau layanan tambahan. Prowlarr adalah pengelola indexer. Ketersediaan rilis tetap ditentukan oleh sumber di belakangnya. [Dokumentasi Prowlarr](https://wiki.servarr.com/prowlarr)
- Tunda pencarian seluruh musim, paket episode, dan penambahan klien Usenet. Tetap gunakan kebijakan kualitas, subtitle, serta impor dari M15.

## Tahapan pengerjaan

| Tahap | Pekerjaan | Bukti untuk lanjut |
| --- | --- | --- |
| A. Validasi sumber | Pilih satu kandidat berdasarkan izin penggunaan API, cakupan anime, kredensial, dan batas permintaan. Uji `caps`, kategori anime, pencarian per episode, kecocokan penomoran musim dan absolut, respons kosong, dan respons sumber gagal. Cek judul contoh di atas serta beberapa judul lain. | Hasil pencarian per judul, musim, dan episode tercatat. Minimal satu rilis lama yang cocok terbukti tersedia. Episode 11 dan 12 pada kasus contoh masing-masing dicatat sebagai cocok, kosong, ditolak, atau belum bisa diperiksa. Tahap berikutnya memakai kandidat yang lolos. |
| B. Pengaturan dan backend | Tambahkan uji, simpan, ganti, dan lepas sumber di Settings. Validasi kemampuan sumber sebelum menyimpan. Daftarkan hanya indexer pencarian milik AniBase di Sonarr dengan pencarian interaktif aktif. Pertahankan konfigurasi yang berfungsi jika penggantian gagal. | Profil baru dan profil dengan RSS aktif dapat mengatur sumber tanpa mengedit JSON atau membuka panel Sonarr. Perubahan dilakukan dari host dengan action token. Kredensial tetap di server jika sumber memerlukannya. |
| C. Dialog dan diagnosis | Arahkan tautan dialog ke bagian Archive Search. Bedakan **Source not configured**, **Search unavailable**, dan **No matching release**. Tampilkan status per episode saat pencarian atau unduhan berjalan. | Pengguna dapat memahami kenapa sebuah episode belum bisa diunduh, memilih episode yang memenuhi syarat, dan mencoba ulang episode gagal tanpa mengulang yang lain. |
| D. Verifikasi paket | Uji Settings hingga playback pada paket Linux dan Windows. Gunakan adaptor loopback dan video sintetis untuk transfer. Untuk kandidat produksi, catat hasil pencarian tanpa memulai unduhan selama riset. | Hasil Linux dan Windows serta bukti per kriteria di bawah tercatat sebelum fitur dinyatakan siap rilis. |

## Kriteria penerimaan

- [ ] Profil dengan RSS aktif menampilkan alasan yang benar saat sumber arsip kosong. Tombol dari dialog membuka pengaturan yang bisa digunakan.
- [ ] Sumber yang lolos validasi dapat diaktifkan dan diuji dari Settings. Sumber yang gagal tidak mengganti konfigurasi yang sedang berfungsi. RSS dan langganan tetap aktif setelah pergantian sumber dan restart.
- [ ] Pada fixture Season 1 dengan episode 1–10 dimiliki, episode 11 dan 12 sudah tayang, dan 12 hanya tersedia di arsip, pemilihan 12 saja menghasilkan tepat satu unduhan. Episode 11 tetap tidak tersentuh dan episode 13 tetap dipantau lewat RSS.
- [ ] Hasil kosong, batas permintaan, dan kegagalan koneksi tampil berbeda. Rilis dengan identitas, musim, nomor, atau kualitas yang tidak cocok tidak dikirim ke qBittorrent.
- [ ] Retry, klik ganda, timeout, dan restart tidak membuat transfer ganda. Impor memakai folder seri tervalidasi. Play tersedia setelah file terindeks dan progres file lama tetap terbaca.
- [ ] Dialog dapat digunakan dengan keyboard dan tampil benar di empat tema. Uji paket Linux dan Windows mencakup upgrade dari profil M15 serta pemasangan baru.
