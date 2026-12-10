# Dashboard Harga Harian Bawang Putih — PostgreSQL Neon

Salinan kerja ini berada di `C:\Users\Angga\Documents\DASHBOARD-BAWANG-PUTIH-NEON`. Perubahan Neon hanya ditujukan ke salinan ini, bukan proyek asli di `C:\Users\Angga\Documents\SKRIPSI BAB 4 - TAMATTT\IMPLEMENTASI_EXTRACTED\SKRIPSI - DASHBOARD - STREAMLIT`.

Cakupan salinan mencakup kode dashboard, analitik, ETL/warehouse, aset peta, dua workbook sumber, pengujian, dan template konfigurasi. Ini bukan salinan seluruh lingkungan komputer: instal dependensi dalam virtual environment baru dan buat secrets sendiri; jangan menyalin secrets atau kredensial lama dari proyek asli.

Dashboard memantau harga bawang putih Jawa Tengah secara deskriptif dan dengan K-Means. JISDOR tetap informasi pendukung, **bukan fitur clustering**. Migrasi sumber data tidak mengubah rumus KPI, filter, fitur/normalisasi, K-Means, atau susunan halaman.

## Sumber data dan batas keselamatan

- Runtime dashboard hanya membaca **PostgreSQL Neon warehouse**. Tidak ada fallback MySQL atau Excel; kegagalan koneksi, skema tidak sesuai, atau salah satu fakta kosong menghentikan pemuatan dengan pesan tersanitasi.
- Gunakan **database Neon khusus deployment**, terpisah dari database aplikasi lain. Tabel dashboard ditempatkan dalam schema `bawang_putih_dashboard`; koneksi mengatur `search_path` ke schema tersebut.
- Tabel: `dim_waktu`, `dim_wilayah`, `fact_harga`, `fact_jisdor`. Identifier memakai huruf kecil tanpa pemisah tambahan dari CamelCase lama: `waktukey`, `wilayahkey`, `namabulan`, `namakabupaten`. Query memberi alias berpetik agar kolom dashboard tetap `Tanggal`, `Tahun`, `Bulan`, `NamaBulan`, `Kabupaten`, `Harga`, `Kurs`.
- Workbook Excel tetap menjadi **input ETL/uji offline**, bukan cadangan runtime. Helper Excel pada `dashboard/data.py` tidak dipanggil `load_all_data()`.
- Menjalankan Streamlit tidak menjalankan ETL atau menulis ke database. Pembacaan fakta di-cache; restart aplikasi/bersihkan cache setelah memperbarui isi warehouse pada URL yang sama.

## Konfigurasi privat

`warehouse/connection.py` membaca `DATABASE_URL` saat dibutuhkan: **environment variable lebih dahulu**, kemudian `st.secrets["DATABASE_URL"]` di root. Tidak ada URL wajib yang dievaluasi saat import. Skema URL `postgres://` atau `postgresql://` dinormalisasi menjadi `postgresql+psycopg2://`.

Untuk lokal, dari folder salinan:

```powershell
Set-Location 'C:\Users\Angga\Documents\DASHBOARD-BAWANG-PUTIH-NEON'
Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
```

Isi file baru secara privat memakai URL dari Neon untuk database deployment yang benar. Pertahankan `sslmode=require`. **Jangan menempelkan connection string, password, atau isi secrets asli ke chat, log, tangkapan layar, atau repositori.** Template hanya berisi placeholder dan tidak menyediakan akun bawaan yang aman dipakai.

Struktur wajib (semua nilai berikut placeholder):

```toml
# DATABASE_URL di root, sebelum tabel [auth...], bukan di dalam auth.users.
DATABASE_URL = "postgresql://REPLACE_DB_USER:REPLACE_DB_PASSWORD@REPLACE_NEON_HOST/REPLACE_DB_NAME?sslmode=require"

[auth.users.admin]
password = "REPLACE_ADMIN_PASSWORD"
role = "admin"

[auth.users.user]
password = "REPLACE_USER_PASSWORD"
role = "user"
```

Struktur `[auth.users.<username>]` sesuai `dashboard/auth.py`; ganti password kedua akun sebelum menjalankan. Jika memakai environment variable `DATABASE_URL`, nilai itu mengalahkan URL di secrets; periksa konfigurasi privat bila target database tidak sesuai. File `.env` tidak otomatis dibaca. `.gitignore` mengecualikan secrets lokal, cadangannya, dan `.env`; pengabaian ini tidak menghapus file yang pernah dilacak sebelumnya.

**Streamlit Cloud tidak dapat memakai `localhost`, `127.0.0.1`, XAMPP, atau database yang hanya hidup di laptop.** Cloud memerlukan host Neon yang dapat diakses dari jaringan deployment. Masukkan URL dan struktur auth di **Settings > Secrets** aplikasi Cloud; `.streamlit/secrets.toml` lokal tidak menjadi konfigurasi Cloud. Berkas contoh di repositori tidak mengisi secrets secara otomatis. README ini tidak menjalankan upload, publikasi, atau deployment apa pun.

## Menyiapkan lingkungan lokal

Gunakan Python 3.13 atau versi yang memenuhi pin dependensi. Semua perintah berikut dijalankan dari **salinan Neon**, bukan folder asli.

```powershell
Set-Location 'C:\Users\Angga\Documents\DASHBOARD-BAWANG-PUTIH-NEON'
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Dependensi inti salinan dipertahankan; driver PostgreSQL menggunakan `psycopg2-binary`, bukan `pymysql`.

### Pengujian offline tanpa database

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_neon_*.py" -v
.\.venv\Scripts\python.exe -m etl.run_etl --dry-run
```

Unit test memakai AST/mocks tanpa membaca secrets atau menghubungi database. Dry-run ETL memeriksa workbook dan transformasi lokal; tidak membuat koneksi database. Dry-run adalah default, tetapi flag eksplisit membantu mencegah salah tafsir.

### Pengisian warehouse merupakan langkah terpisah

Dashboard memerlukan kedua fakta sudah terisi. Inisialisasi/muat ulang bukan bagian runtime dan **jangan dilakukan untuk sekadar mencoba koneksi**. Pastikan URL privat menunjuk database Neon khusus deployment dan periksa dry-run. Apply hanya mengisi schema `bawang_putih_dashboard` yang kosong; schema yang sudah berisi objek ditolak, tanpa penggantian atau penghapusan tabel. Hanya pemilik database yang sudah menyetujui penulisan boleh menjalankan:

```powershell
.\.venv\Scripts\python.exe -m etl.run_etl --apply --confirm-schema bawang_putih_dashboard
```

Tidak ada apply, ETL database, atau migrasi nyata yang dijalankan oleh instruksi implementasi ini. Jangan menjalankannya terhadap database lain atau schema `public`.

### Uji baca lokal setelah warehouse siap

Setelah konfigurasi privat dan warehouse tersedia, perintah berikut **hanya membaca** fakta lewat jalur runtime yang sama. Ia mencetak jumlah baris dan label sumber, tidak mencetak URL atau exception asli. Jalankan sendiri bila akses database telah diizinkan:

```powershell
@'
from dashboard.data import load_all_data

try:
    harga, jisdor, source = load_all_data()
except Exception:
    raise SystemExit("Uji baca Neon gagal. Periksa konfigurasi privat dan isi warehouse.") from None
print(f"Sumber: {source}; harga: {len(harga)} baris; JISDOR: {len(jisdor)} baris")
'@ | .\.venv\Scripts\python.exe -
```

Uji ini gagal jika harga **atau** JISDOR kosong setelah normalisasi tanggal. Tidak ada fallback ke workbook jika database gagal. Uji koneksi langsung memerlukan jaringan dan tidak termasuk unit test offline.

### Menjalankan dashboard

```powershell
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.fileWatcherType none
```

Buka `http://localhost:8501` pada komputer yang menjalankan server, kemudian login dengan akun yang Anda konfigurasi. Administrator tetap dapat mengatur visibilitas modul dan tahun default melalui **Konfigurasi Admin**.

## Berkas utama

- `dashboard/app.py`: login, routing, filter global, dan penanganan kegagalan pemuatan.
- `dashboard/data.py`: query SELECT PostgreSQL, helper offline, filter dan KPI.
- `dashboard/pages_dashboard.py`: ringkasan, peta, tren, perbandingan, K-Means, insight, JISDOR; header mengikuti label sumber aktual.
- `warehouse/connection.py`: resolusi URL, driver dan schema koneksi.
- `warehouse/schema.sql`, `warehouse/loader.py`, `etl/run_etl.py`: skema dan pemuatan warehouse terpisah dari runtime.
- `analytics/`: fitur, normalisasi, elbow, clustering, evaluasi, dan insight.
- `assets/jateng_kabupaten.geojson`: geometri peta Jawa Tengah.
- `tests/test_neon_reader.py`, `tests/test_neon_migration.py`: kontrak pembacaan dan migrasi secara offline.

Peta tetap menampilkan rata-rata historis per kabupaten dari seluruh periode, sedangkan filter periode memengaruhi KPI/grafik monitoring sesuai perilaku dashboard sebelumnya. Sumber geometri: GADM 4.1.
