---
type: plan
status: completed
date: 2026-12-29
reviewed_on: 2027-01-03
reviewed_against: 5141a7b
baseline: 6f7bb30
repository: anibase-local
branch: public
---

# M16 — Code Quality & Static Analysis

| Tipe | Status | Tanggal | Ditinjau | Acuan kode |
| --- | --- | --- | --- | --- |
| `plan` | `completed` | 2026-12-29 | 2027-01-03 | `5141a7b` |

## Kondisi pada kode saat ini

Konfigurasi [pyproject.toml](../pyproject.toml) menargetkan Python 3.10 untuk Ruff dan BasedPyright. Ruff memeriksa E4, E7, E9, F dan I. BasedPyright memakai mode `standard`. Angka pada `1 dan `6 merujuk pada checkout yang diukur saat Tahap 5.

`main.py` mempertahankan binding kompatibilitas untuk tray dan tes lama. State serta worker updater dikelola di [updater.py](../anibase/desktop/updater.py). Setelah Tahap 5, checkout juga menerima perbaikan lint dan tipe pada Automatic Downloads (`75bdcfc` dan `9c7cbb2`). Gunakan perintah di `4 untuk mengukur ulang cakupan dua file M16.

> Bagian di bawah mencatat audit, desain dan verifikasi pada milestone awal. Nama file, perintah, hasil tes dan artefak dari periode itu mengikuti baseline yang tercatat.

**Tujuan.** Bersihkan diagnostik Python di [main.py](../main.py) dan [updater.py](../anibase/desktop/updater.py) sambil menjaga kontrak startup, shutdown, tray, dan pembaruan. Kerjakan M16 sebelum melanjutkan [M15](m15-sonarr-integration-plan.md). Konfigurasi, perbaikan, dan hasil verifikasi tercatat di §6.

## 1. Hasil awal

Pengukuran pada commit `6f7bb30` menggunakan Python 3.14.10 dari `.venv`, Ruff 0.17.8, dan BasedPyright 1.40.3. Angka hanya mencakup dua file di atas. Zed dapat menampilkan laporan dari beberapa pemeriksa untuk baris yang sama.

| Pemeriksaan | main.py | updater.py |
| --- | ---: | ---: |
| Ruff, aturan E4, E7, E9, F, I | 64 temuan | 0 temuan |
| BasedPyright, setelan bawaan CLI | 3 error, 73 peringatan | 1 error, 149 peringatan |
| BasedPyright, simulasi standard untuk Python 3.10 | 3 error, 0 peringatan | 0 error, 0 peringatan |

Ruff melaporkan 39 impor yang terlihat tidak terpakai (`F401`), 20 nama yang asalnya tidak pasti (`F405`), satu impor wildcard (`F403`), dan 4 blok impor yang perlu diurutkan (`I001`).

Pada setelan bawaan, BasedPyright menandai penugasan ulang `RUNTIME_MIGRATION_LOG_MESSAGES` dan `_UPDATE_CHECKER_THREAD`. Kedua mode menandai `scanner_thread` serta `periodic_sync_thread` yang mungkin belum terdefinisi. Mode `standard` juga melaporkan impor `Presence` dari `pypresence` sebagai error. Konfigurasi simulasi berada di luar repo. Bandingkan hasil sebelum dan sesudah perbaikan dengan aturan yang sama.

## 2. Urutan pengerjaan

| Batch | Status | Pekerjaan dan kriteria selesai |
| --- | --- | --- |
| 00 | Selesai | Catat versi alat, commit, cakupan dan hasil awal di atas. |
| 01 | Selesai | Konfigurasi proyek ditambahkan. Baseline diulang sebelum perubahan kode. Zed dan CLI menggunakan interpreter proyek. |
| 02 | Selesai | Impor startup eksplisit, binding kompatibilitas dipertahankan, dan fallback Discord diverifikasi. Shutdown diuji dengan worker aktif dan nonaktif. |
| 03 | Selesai | State migrasi dan updater bertipe eksplisit. Preflight memvalidasi metadata arsip sebelum memulai worker. Cache, kegagalan, dan admission paralel tercakup oleh tes. |
| 04 | Terverifikasi di source | Hasil per file, tes yang dilewati, dan bukti konfigurasi Zed tercatat di §6. |

**Kontrak yang harus dijaga.** [tray_ui.py](../tray_ui.py) mengimpor fungsi dari `main`. [test_watch_history.py](../tests/test_watch_history.py) memakai `main.requests` dan `main.subprocess`. Pertahankan perilaku `_MainModuleProxy`, urutan penyiapan lingkungan Linux, dan inisialisasi runtime satu kali. Tinjau setiap penghapusan impor sebelum menerapkannya.

**Khusus Local.** Pertahankan pemilihan aset per platform, validasi manifest, serta startup dan shutdown Sonarr dan qBittorrent. Gunakan fixture sintetis Batch B. Kesiapan paket nyata tetap dinilai dalam M15.

## 3. Konfigurasi proyek

Gunakan versi minimum Python pengembangan sesuai [AGENTS.md](../AGENTS.md). Pemeriksaan tipe memakai target 3.10. Verifikasi runtime lintas versi dicatat terpisah.

```toml
[tool.ruff]
target-version = "py310"

[tool.ruff.lint]
select = ["E4", "E7", "E9", "F", "I"]

[tool.basedpyright]
pythonVersion = "3.10"
typeCheckingMode = "standard"
```

Batasi pemeriksaan M16 melalui argumen file pada CLI. Biarkan diagnostik Zed aktif untuk berkas lain. Hindari pengecualian seluruh file, penonaktifan aturan global untuk mengejar angka nol, dan penerapan otomatis `--fix` ke seluruh repo.

## 4. Verifikasi

Jalankan dari akar repo setelah Batch 01 menggunakan Ruff dan BasedPyright di PATH. Untuk mengulang simulasi sebelum Batch 01, berikan konfigurasi sementara §3 ke BasedPyright melalui `--project` dan sertakan akar repo di `extraPaths`.

```bash
ruff check --no-cache --target-version py310 --select E4,E7,E9,F,I main.py anibase/desktop/updater.py
basedpyright --pythonpath "$PWD/.venv/bin/python" main.py anibase/desktop/updater.py
.venv/bin/python -m unittest -v tests.test_watch_history tests.test_desktop
.venv/bin/python -m unittest -v tests.test_updater tests.test_updater_build_b7.TestUpdaterHardeningB7
.venv/bin/python -m unittest -v tests.test_m15_batch_b
git diff --check
```

Gunakan direktori data sementara dan respons GitHub simulasi. Jangan memasang pembaruan, menjalankan build, atau mengubah konfigurasi global editor. Catat versi Python yang benar-benar diuji.

## 5. Kriteria penutupan

- [x] Ruff melaporkan nol temuan dan BasedPyright `standard` melaporkan nol error pada kedua file.
- [x] Peringatan tersisa pada mode bawaan CLI dicatat dan dijelaskan menurut jenisnya.
- [x] Tes regresi lulus. Alasan tes yang dilewati dicatat di §6.
- [x] Commit baseline, perintah, hasil per file dan bukti Zed tercatat.
- [x] Commit implementasi Tahap 5 tercatat sebagai `54b4e3b` di branch `public`.

## 6. Hasil Tahap 5

Baseline Batch 01 diulang dari `839867c` setelah konfigurasi proyek ditambahkan dan sebelum perubahan Python. Pengukuran memakai Ruff 0.17.8, BasedPyright 1.40.3, Python proyek 3.14.10 pada Linux, dan target analisis Python 3.10. Mode bawaan CLI diuji ulang dengan konfigurasi sementara yang hanya mengatur `extraPaths` ke akar checkout.

| Berkas | Ruff sebelum → sesudah | BasedPyright standard sebelum → sesudah | BasedPyright bawaan CLI sebelum → sesudah |
| --- | ---: | --- | --- |
| `main.py` | 66 → 0 | 3 error, 0 peringatan → 0 | 3 error, 80 peringatan → 0 error, 26 peringatan |
| `anibase/desktop/updater.py` | 0 → 0 | 0 → 0 | 1 error, 149 peringatan → 0 error, 124 peringatan |

- **Startup.** `main.py` memakai impor eksplisit untuk dependensi startup. Ekspor kompatibilitas tetap dibind saat impor agar `unittest.mock` dapat memulihkan nilai lewat `_MainModuleProxy`. Perbandingan terhadap baseline memverifikasi 631 binding dari paket `anibase`. Discord diuji saat tersedia dan saat impor diblokir dalam proses uji. Tiga kondisi `LD_LIBRARY_PATH` diverifikasi sebelum paket dimuat. Tray memuat app yang sama dan migrasi runtime berjalan satu kali.
- **Updater.** Thread checker disimpan setelah berhasil dimulai dan state progres punya tipe eksplisit. Preflight menolak bentuk metadata arsip yang tidak valid sebelum memulai worker. Verifikasi memakai respons GitHub dan paket sintetis. Pemilihan aset rilis, manifest, dan lifecycle Sonarr/qBittorrent lulus dengan fixture Batch B.
- **Peringatan mode bawaan.** Di `main.py`, peringatan dinamis berasal dari proxy modul, binding kompatibilitas, dan API lama yang belum bertipe. Peringatan override berkaitan dengan subclass `ModuleType` pada target Python 3.10. Peringatan nilai balik tersisa terkait operasi startup yang hasilnya memang tidak dibutuhkan. Peringatan lambda berasal dari handler banner Flask. Di updater, peringatan `Any` dan tipe tak diketahui berasal dari JSON rilis, state lama, dan API platform. Alias generik lama, penggabungan string skrip, akses pembantu shell internal, anotasi parameter lama, guard runtime, serta nilai balik utilitas logging dan filesystem tetap tercatat di mode bawaan. Tidak ada aturan yang dinonaktifkan di proyek.
- **Zed.** Sesi editor dengan profil sementara mengirim `pythonPath` dari `.venv/bin/python` checkout ini dan memuat `pyproject.toml`. Uji protokol LSP dengan Ruff dan BasedPyright yang dipakai Zed mengembalikan nol diagnostik untuk kedua file. Konfigurasi editor global tidak diubah.
- **Regresi.** 402 tes lulus dari 404 yang dijadwalkan. Dua tes browser opt-in dilewati karena `ANIBASE_BROWSER_TESTS` tidak diaktifkan. Cakupannya adalah urutan event Discord dari browser dan interaksi hover/touch pada seek preview. Smoke server Linux mengembalikan HTTP 200 untuk `/setup` dan selesai saat SIGTERM dengan worker aktif maupun nonaktif. Jalur Windows diuji melalui simulasi. Runtime Windows native dan penerimaan paket mengikuti tahap rilis.
