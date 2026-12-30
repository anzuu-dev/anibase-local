---
status: planned
baseline: 6f7bb30
date: 2026-12-29
repository: anibase-local
branch: public
---

# M16 — Code Quality & Static Analysis

**Tujuan.** Bersihkan diagnostik Python di [main.py](../main.py) dan [updater.py](../anibase/desktop/updater.py) tanpa mengubah perilaku startup, shutdown, tray, atau pembaruan. Kerjakan M16 sebelum melanjutkan [M15](m15-sonarr-integration-plan.md). Pemeriksaan awal sudah dilakukan. Konfigurasi dan perbaikan kode masih direncanakan.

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
| 01 | Belum mulai | Tambahkan konfigurasi proyek di `pyproject.toml` sesuai §3. Pastikan Zed dan CLI memakai interpreter proyek. Catat hasil awal dengan konfigurasi final sebelum mengedit kode. |
| 02 | Belum mulai | Audit pemakai nama dari `main`. Ganti `from anibase import *` dengan impor eksplisit. Pertahankan ekspor yang dipakai pihak lain. Periksa impor opsional Discord saat dependensi tersedia dan tidak tersedia. Inisialisasi kedua thread sebelum percabangan. Uji shutdown dengan worker aktif dan nonaktif. |
| 03 | Belum mulai | Perjelas tipe dan kepemilikan state yang berubah, termasuk dua nama huruf kapital di §1. Periksa tipe masukan dan hasil di `start_auto_update()` dan `_run()`. Tinjau nilai balik yang diabaikan. Uji cache, kegagalan pembaruan dan pencegahan dua worker bersamaan. |
| 04 | Belum mulai | Jalankan pemeriksaan §4, catat hasil per file dan tes yang dilewati, lalu bandingkan dengan Batch 01. Tutup M16 hanya setelah kriteria §5 terpenuhi. |

**Kontrak yang harus dijaga.** [tray_ui.py](../tray_ui.py) mengimpor fungsi dari `main`. [test_watch_history.py](../tests/test_watch_history.py) memakai `main.requests` dan `main.subprocess`. Pertahankan perilaku `_MainModuleProxy`, urutan penyiapan lingkungan Linux, dan inisialisasi runtime satu kali. Tinjau setiap penghapusan impor sebelum menerapkannya.

**Khusus Local.** Pertahankan pemilihan aset Standard dan Complete, validasi manifest, serta startup dan shutdown Sonarr dan qBittorrent. Gunakan fixture sintetis Batch B. Kesiapan paket nyata tetap dinilai dalam M15.

## 3. Konfigurasi yang diusulkan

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

- [ ] Ruff melaporkan nol temuan dan BasedPyright `standard` melaporkan nol error pada kedua file.
- [ ] Setiap peringatan tersisa memiliki alasan tertulis. Tinjau juga hasil setelan awal agar masalah yang tersembunyi karena perubahan mode tetap tercatat.
- [ ] Tes regresi lulus. Setiap tes yang dilewati memiliki alasan dan cakupan yang belum terverifikasi.
- [ ] Catat commit, perintah, hasil per file dan bukti pemeriksaan Zed sebelum melanjutkan M15.
