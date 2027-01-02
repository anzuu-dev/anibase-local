---
type: guide
status: reference
date: 2027-01-03
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
---

# Panduan dokumentasi AniBase Local

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `guide` | `reference` | 2027-01-03 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

Acuan kode menunjukkan commit yang dipakai saat meninjau dokumen. Tanggal dokumen mencatat tanggal awal atau tanggal yang sudah tercantum dalam riwayat. Tanggal tinjauan menunjukkan kapan isi terakhir dicocokkan dengan repo.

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

Gunakan YAML frontmatter dengan urutan berikut. Ganti isinya sesuai dokumen dan cantumkan nilai yang sama pada tabel di bawah judul.

```yaml
---
type: plan
status: planned
date: YYYY-MM-DD
reviewed_on: YYYY-MM-DD
reviewed_against: <commit>
---
```

Setelah judul dan tabel, isi bagian **Kondisi pada kode saat ini** dengan perilaku yang tersedia pada commit acuan. Letakkan rancangan, temuan dan riwayat di bagian berikutnya. Gunakan status dokumen dari tabel di atas. Tulis detail penerapan, hasil uji dan batas validasi di isi dokumen.
