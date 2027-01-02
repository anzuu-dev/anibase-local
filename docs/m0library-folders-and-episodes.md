---
type: guide
status: reference
date: 2027-01-01
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
---

# Cara AniBase Local membaca folder dan episode

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `guide` | `reference` | 2027-01-01 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

Katalog Home membaca folder judul dan musim. **Library Sources** menampilkan salinan dan folder sumber dari indeks file, termasuk file yang perlu peninjauan. Jika nama judul sama di beberapa lokasi, lihat **Library Sources** untuk menelusuri masing-masing sumber. **Refresh library** memperbarui katalog dan indeks. Penghapusan yang disediakan aplikasi tetap mengikuti validasi kepemilikan folder. [Panduan Library Sources](m0-library-identity-audit.md) · [Resolver folder](../anibase/library_folders.py) · [Pemindaian](../anibase/scanner.py)

Pilih folder **Anime** saat setup atau di Settings. Kalau jalurnya sudah benar, buka Home dan klik **Refresh library** sekali setelah memakai versi dengan pemindai baru. Tidak perlu menambahkan genre atau tahun satu per satu. Pemindaian hanya memperbarui katalog dan cache. File video tetap di tempatnya.

```text
Anime/
├── Action/
│   └── 86/
│       ├── Season 01/
│       │   ├── [Group] 86 - 01v2 [1080p].mkv
│       │   └── 86 - 02 - Spearhead.mp4
│       └── Season 02/
│           └── 1080p/
│               └── 86.S02E01.mkv
├── 2024/
│   └── Fall/
│       └── Dandadan/
│           └── Dandadan EP01.mp4
└── Frieren/
    └── 01.mkv
```

Hasilnya **3 judul dan 5 file video**. Kartu `86` memuat dua file musim pertama dan satu file musim kedua. `Dandadan` dan `Frieren` masing-masing memuat satu file. Nama folder `86` tetap menjadi judul meski isinya angka.

## Cara memilih judul

Sebelumnya AniBase mengambil setiap folder tingkat pertama sebagai judul. Dalam contoh di atas, `Action` dan `2024` bisa masuk katalog dan pembaruan episode `86` dikirim ke `Action`.

Sekarang AniBase mencari file video, lalu membaca nama folder dari bawah ke atas.

1. Folder seperti `Season 01`, `S2`, `Musim 2`, `Part 1`, `Cour 2`, `Disc 1`, `Specials`, `OVA` dan `1080p` dikelompokkan ke judul di atasnya. Gunakan `Season 01` untuk musim pertama. Folder bernama `01` saja bisa terbaca sebagai judul.
2. Folder pertama di luar kelompok itu menjadi judul. Semua tingkat di atas judul boleh berupa genre, tahun, studio, abjad atau pengelompokan pribadi. AniBase tidak memerlukan daftar genre.
3. Kalau ada beberapa judul di dalam satu kategori, video lepas di tingkat kategori diabaikan. Simpan video tiap seri di folder judulnya sendiri. Kalau satu judul memiliki video langsung sekaligus subfolder musim, video langsung muncul di **Main**.
4. Folder kosong, folder tersembunyi, tautan simbolis, folder Movies yang dikonfigurasi, `_Unmatched Downloads`, `Trailers`, `Extras`, `Samples` dan `Featurettes` dilewati. Ekstensi yang dibaca adalah MKV, MP4, AVI, WEBM, MOV dan WMV.

Susunan `Clannad/Clannad/` dan `Clannad/Clannad After Story/` tampil sebagai satu kartu **Clannad** dengan tab musim **1** dan **2**. Nama kedua folder dan file tetap bisa dipakai. Setelah memperbarui AniBase, jalankan **Refresh Library** untuk menerapkan pengelompokan dan memakai progres lama yang cocok dengan file yang sama. Folder `Clannad After Story` yang berdiri sendiri tetap menjadi judul tersendiri.

## Cara membaca nama file

| Nama file | Hasil |
| --- | --- |
| `[Group] 86 [07v2] [1080p].mkv` | Episode 7. Angka 2 adalah revisi. |
| `86 - 07 - Spearhead.mkv` | Episode 7 |
| `86.S02E01v2.1080p.WEB-DL.mkv` | Musim 2, episode 1 |
| `Judul 2x03.mp4` | Musim 2, episode 3 |
| `Judul EP12v2.mkv`, `Judul #12.mkv` | Episode 12 |
| `Judul 第０７話.mkv` | Episode 7 |
| `Judul 01 of 12.mp4` | Episode 1 |
| `Judul - 12.5 Sub Indo.mp4` | Episode 12.5 |
| `Judul S00E03.mkv` | Special 3 |
| `Judul S01E01E02.mkv` | Episode 1–2 dalam satu file |
| `Judul (2024) [1080p] [12345678].mkv` | Nama asli tanpa ekstensi, tanpa tebakan nomor |

Penanda musim di nama file membantu pengurutan. Tab musim mengikuti folder di disk. Jumlah di katalog menghitung file, sehingga satu file gabungan dihitung satu kali dan dua salinan dengan kualitas berbeda tetap dihitung dua kali.

## Jika ada yang belum cocok

- Folder yang hanya berisi video lepas dianggap satu judul. AniBase tidak bisa menyimpulkan batas antarseri dari folder campuran seperti `Action/A.mkv` dan `Action/B.mkv`. Pisahkan masing-masing ke folder judulnya. Video langsung di akar pustaka juga perlu folder judul.
- Nama folder judul masih menjadi identitas katalog. Bila ada dua judul bernama persis sama, urutan pustaka di Settings didahulukan. Di satu pustaka, lokasi paling dangkal dipilih, lalu urutan nama jalur. Gunakan nama unik seperti `Judul (2001)` dan `Judul (2024)` untuk membedakan adaptasi.
- Riwayat lama yang tersimpan atas nama kategori tidak dibagikan otomatis ke tiap judul. Periksa progres setelah pemindaian pertama. Hindari **Delete Anime** pada kartu kategori di versi lama. Pada versi baru, penghapusan ditolak jika struktur folder berisiko mencakup judul lain, termasuk beberapa susunan bertingkat.
- Aturan baca pustaka berlaku untuk koleksi lokal. Biarkan Sonarr mengatur struktur folder seri dan musim untuk unduhan yang dikelolanya.

## Acuan dan pengujian

[Plex](https://support.plex.tv/articles/naming-and-organizing-your-tv-show-files/) menjelaskan pemisahan folder per seri. [Jellyfin](https://jellyfin.org/docs/general/server/media/shows/) mendokumentasikan folder musim dan episode spesial. [Kodi](https://kodi.wiki/view/Naming_video_files/Episodes) membahas penomoran dan beberapa episode dalam satu file. [Anitomy](https://github.com/erengy/anitomy) menunjukkan cara membedakan nomor episode, revisi, grup rilis dan kualitas pada nama file anime. AniBase menerapkan aturan sendiri dalam Python tanpa dependensi baru.

Untuk menguji pemindaian dan impor di folder sementara, jalankan perintah berikut dari direktori proyek dengan dependensi pengembangan dan FFmpeg tersedia.

```sh
.venv/bin/python -m unittest tests.test_library_folders tests.test_settings_paths tests.test_m15_batch_e -v
```
