---
type: guide
status: reference
date: 2027-01-03
reviewed_on: 2027-01-03
reviewed_against: 3c67202
---

# Panduan dokumentasi AniBase Local

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `guide` | `reference` | 2027-01-03 | 2027-01-03 | `3c67202` |

## Kondisi pada kode saat ini

Mulai dari panduan folder dan episode untuk mengatur koleksi, atau dari M15 untuk memahami cara kerja Automatic Downloads. Panduan instalasi, pengembangan dan build paket ada di [README proyek](../README.md). Aturan pengerjaan dan sinkronisasi dokumentasi ada di [AGENTS.md](../AGENTS.md#8-documentation).

Untuk Automatic Downloads, M15 menjelaskan pemantauan RSS dan fitur **Missing Episodes**. Pencarian episode pilihan memerlukan adaptor Torznab loopback yang dikonfigurasi secara eksplisit. M17 mencatat rencana penyedia arsip, konfigurasi pencarian dari Settings dan aturan rilis tambahan. [M15.2](m15-sonarr-integration-plan.md#m152) · [M17](m17-archive-search-plan.md)

## Daftar dokumen

| Topik                    | Dokumen                                                                                                                                                                                                                                                                                                                |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Koleksi dan playback     | [Folder dan episode](m0library-folders-and-episodes.md) · [Library Identity dan riwayat tontonan](m0-library-identity-audit.md)                                                                                                                                                                                        |
| Automatic Downloads      | [Integrasi Sonarr dan qBittorrent](m15-sonarr-integration-plan.md) · [Audit sumber RSS](m15-1-batch-b-rss.md) · [Rencana pemilihan rilis dan pencarian arsip](m17-archive-search-plan.md)                                                                                                                              |
| Halaman utama            | [Home](m1-home-plan.md) · [Settings](m2-settings-plan.md) · [MAL Profile](m3-mal-profile-plan.md) · [External Anime](m4-external-anime-plan.md) · [Setup](m5-setup-plan.md)                                                                                                                                            |
| Desktop dan About        | [Native titlebar](m9-native-titlebar-plan.md) · [Redesign About](m8-about-plan.md) · [Curtain reveal](m10-about-webgl-curtain-plan.md) · [Aksen dan scroll About](m11-about-accent-glow-plan.md)                                                                                                                       |
| Tampilan dan dokumentasi | [Inventaris warna](m0color-inventory.md) · [Riwayat pembaruan README](m12-readme-plan.md)                                                                                                                                                                                                                              |
| Build dan rilis          | [Linux](m6-arch-linux-build-plan.md) · [Windows](m7-windows-build-plan.md) · [Build dengan layanan pendamping](m15-sonarr-integration-plan.md#7-build-distribusi-dan-pembaruan)                                                                                                                                        |
| Audit dan kualitas kode  | [Audit backend M0](m0-backend-audit.md) · [Audit backend M1](m1-backend-global-audit.md) · [Perbaikan backend M2](m2-backend-fix-plan.md) · [Audit proyek M13](m13-project-global-audit.md) · [Perbaikan proyek M14](m14-project-global-fix-plan.md) · [Analisis statis M16](m16-code-quality-static-analysis-plan.md) |

## Tipe dokumen

| Tipe | Dipakai untuk | Contoh |
| --- | --- | --- |
| `audit` | Temuan, inventaris dan hasil pengujian pada suatu baseline. | [Audit Library Identity](m0-library-identity-audit.md) |
| `guide` | Panduan penggunaan atau aturan pemeliharaan repo. | [Folder dan episode](m0library-folders-and-episodes.md) |
| `plan` | Cakupan milestone, kriteria penerimaan dan catatan pelaksanaan. | [M17](m17-archive-search-plan.md) |

## Status dokumen

| Status | Arti | Contoh |
| --- | --- | --- |
| `reference` | Panduan atau audit untuk rujukan. Temuan audit berlaku pada cakupan yang dicatat. | [Audit Library Identity](m0-library-identity-audit.md) |
| `planned` | Cakupan sudah direncanakan dan masih menunggu implementasi. | [M17](m17-archive-search-plan.md) |
| `in-progress` | Sebagian cakupan sudah berjalan dan sebagian pekerjaan atau verifikasi masih terbuka. | [M15](m15-sonarr-integration-plan.md) |
| `completed` | Pekerjaan selesai untuk cakupan milestone tersebut. | [M16](m16-code-quality-static-analysis-plan.md) |

## Template

Salin template ini untuk dokumen baru. Isi YAML dan tabel dengan nilai yang sama agar metadata tersedia saat berkas diproses dan saat dibaca.

```markdown
---
type: plan
status: planned
date: YYYY-MM-DD
reviewed_on: YYYY-MM-DD
reviewed_against: <commit>
---

# Judul dokumen

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `plan` | `planned` | YYYY-MM-DD | YYYY-MM-DD | `<commit>` |

## Kondisi pada kode saat ini

Ringkas perilaku yang sudah tersedia dan tautkan bagian kode yang relevan.

## Rencana, temuan, atau panduan

Susun isi sesuai tipe dokumen. Catat hasil uji dan riwayat bila relevan.

## Batch dan revisi

Untuk dokumen milestone, catat batch, revisi dan hasilnya pada bagian ini.
```

- `date` adalah tanggal awal dokumen. Pertahankan saat memperbarui isi.
- `reviewed_on` adalah tanggal terakhir isi ditinjau terhadap kode.
- `reviewed_against` adalah commit yang dipakai sebagai acuan tinjauan. Baseline audit lama tetap dapat dicatat terpisah.

## Batch dan revisi

Pecah eksekusi milestone menjadi batch dengan hasil yang bisa diperiksa. Tulis cakupan dan kriteria penerimaan sebelum mulai. Saat menjalankan batch, catat hasil uji, perubahan dokumentasi dan pekerjaan yang masih terbuka. Perubahan kecil cukup satu batch.

Gunakan nama **Batch A**, **Batch B**, dan seterusnya. Tindak lanjut atas batch yang sudah ada dicatat sebagai **Batch A · Revisi 1**, **Batch A · Revisi 2**, dan seterusnya. Setiap revisi menyebutkan temuan yang memicunya, perubahan yang dilakukan, dan hasil uji ulang. Jika revisi mengubah keputusan lama, tautkan catatan sebelumnya agar riwayatnya tetap terbaca. Pekerjaan baru dengan hasil tersendiri mendapat batch berikutnya.

Salin bagian ini ke dokumen milestone dan isi sesuai cakupan.

```markdown
### Batch A — Nama pekerjaan

- **Status** — `planned`
- **Cakupan** — Perilaku atau bagian kode yang akan diubah.
- **Kriteria penerimaan** — Hasil yang perlu dibuktikan.
- **Verifikasi** — Perintah atau skenario, hasil, dan pemeriksaan yang masih terbuka.
- **Dokumentasi** — Tautan ke file .md yang diperbarui dan ringkasan perubahannya.

### Batch A · Revisi 1 — Nama perubahan

- **Pemicu** — Temuan uji, perubahan kebutuhan, atau keputusan yang direvisi.
- **Perubahan** — Bagian kode dan dokumentasi yang disesuaikan.
- **Verifikasi ulang** — Hasil yang berubah dan pemeriksaan yang masih terbuka.
```

Status di bagian batch melacak pekerjaan batch tersebut. Status di bagian atas mencerminkan cakupan seluruh milestone. Tandai milestone `completed` setelah kriteria penerimaan dalam cakupannya terpenuhi.

## Saat mengubah kode

1. Pada setiap batch atau revisi, cek file `.md` yang membahas perilaku, rute, pengaturan, perintah build atau paket yang berubah. Gunakan [daftar dokumen](#daftar-dokumen) sebagai titik awal.
2. Perbarui bagian yang terdampak dalam batch atau revisi yang sama. Taruh perilaku aktif di bagian **Kondisi pada kode saat ini**. Jika kontrak yang didokumentasikan tetap berlaku setelah perubahan internal, catat hasil pengecekan itu pada ringkasan batch atau revisi.
3. Sebelum menutup batch atau revisi, cocokkan nama tombol, rute, pengaturan, dan contoh perintah dengan kode. Catat hasil verifikasi, pekerjaan tersisa, serta tanggal dan commit acuan tinjauan di dokumen yang diperbarui.
4. Cocokkan status dan nilai metadata di YAML dengan tabel yang terlihat, periksa tautan yang berubah, lalu jalankan `git diff --check`.

Bedakan hasil tes pada checkout source, pemeriksaan isi ZIP, dan pengujian aplikasi dari paket pada OS target. Saat mendokumentasikan perbaikan yang masuk ke rilis, catat versi paket dan bukti yang diperiksa.
