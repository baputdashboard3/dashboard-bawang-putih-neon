"""Pembacaan runtime dari warehouse PostgreSQL Neon; Excel hanya untuk uji offline."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from etl.extract import extract_harga, extract_jisdor  # noqa: E402
from etl.transform import transform_harga, transform_jisdor  # noqa: E402
from warehouse.connection import create_db_engine, get_database_url  # noqa: E402

GEOJSON_PATH = ROOT / "assets" / "jateng_kabupaten.geojson"


# Salin masukan, ubah Tanggal menjadi datetime, lalu buang baris dengan tanggal yang tidak dapat dibaca.
def _normalise_dates(data: pd.DataFrame) -> pd.DataFrame:
    """Menyeragamkan kolom tanggal pada dataframe."""

    output = data.copy()
    output["Tanggal"] = pd.to_datetime(output["Tanggal"], errors="coerce")
    return output.dropna(subset=["Tanggal"])


@st.cache_data(show_spinner=False)
def load_harga_from_warehouse(database_url: str | None = None) -> pd.DataFrame:
    """Membaca harga dari schema warehouse PostgreSQL yang diatur connection.py."""

    engine = create_db_engine(database_url)
    query = """
        SELECT d.tanggal AS "Tanggal", d.tahun AS "Tahun", d.bulan AS "Bulan",
               d.namabulan AS "NamaBulan", w.namakabupaten AS "Kabupaten",
               f.harga AS "Harga"
        FROM bawang_putih_dashboard.fact_harga f
        JOIN bawang_putih_dashboard.dim_waktu d ON d.waktukey = f.waktukey
        JOIN bawang_putih_dashboard.dim_wilayah w ON w.wilayahkey = f.wilayahkey
        ORDER BY d.tanggal, w.namakabupaten
    """
    try:
        with engine.connect() as connection:
            data = pd.read_sql(text(query), connection)
        return _normalise_dates(data)
    finally:
        engine.dispose()


# Baca kurs melalui relasi fakta-waktu; alias menjaga kontrak kolom dashboard.
@st.cache_data(show_spinner=False)
def load_jisdor_from_warehouse(database_url: str | None = None) -> pd.DataFrame:
    """Membaca JISDOR dari warehouse PostgreSQL Neon."""

    engine = create_db_engine(database_url)
    query = """
        SELECT d.tanggal AS "Tanggal", d.tahun AS "Tahun", d.bulan AS "Bulan",
               d.namabulan AS "NamaBulan", j.kurs AS "Kurs"
        FROM bawang_putih_dashboard.fact_jisdor j
        JOIN bawang_putih_dashboard.dim_waktu d ON d.waktukey = j.waktukey
        ORDER BY d.tanggal
    """
    try:
        with engine.connect() as connection:
            data = pd.read_sql(text(query), connection)
        return _normalise_dates(data)
    finally:
        engine.dispose()


# Jalur Excel hanya mengekstrak dan mentransformasi harga di memori, lalu menambahkan dimensi waktu tanpa memuat ke database.
@st.cache_data(show_spinner=False)
def load_harga_from_excel() -> pd.DataFrame:
    """Helper Excel untuk uji offline; tidak dipanggil dashboard saat runtime."""

    return _add_time_dimensions(_normalise_dates(transform_harga(extract_harga())).assign(Sumber="Excel"))


# Jalur Excel membentuk DataFrame kurs, label sumber, dan dimensi waktu untuk antarmuka yang sama dengan warehouse.
@st.cache_data(show_spinner=False)
def load_jisdor_from_excel() -> pd.DataFrame:
    """Helper JISDOR Excel untuk uji offline, bukan fallback runtime."""

    return _add_time_dimensions(_normalise_dates(transform_jisdor(extract_jisdor())).assign(Sumber="Excel"))


def load_all_data() -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Memuat kedua fakta dari Neon, atau gagal tanpa fallback dan detail kredensial.

    Konfigurasi dibaca saat dipanggil, bukan saat modul diimpor. Cache pembacaan
    masing-masing fakta memakai URL aktif agar pergantian database tidak memakai
    hasil dari URL sebelumnya.
    """

    try:
        database_url = get_database_url()
        harga = load_harga_from_warehouse(database_url)
        jisdor = load_jisdor_from_warehouse(database_url)
        if harga.empty or jisdor.empty:
            raise RuntimeError("Warehouse harga atau JISDOR kosong")
        return harga, jisdor, "PostgreSQL Neon warehouse"
    except Exception:  # noqa: BLE001 - batas UI tidak boleh membocorkan detail koneksi
        raise RuntimeError(
            "Data PostgreSQL Neon tidak dapat dimuat. Periksa DATABASE_URL, "
            "akses database, dan isi warehouse harga serta JISDOR."
        ) from None


# Filter ini menghasilkan observasi harga yang benar-benar dipakai KPI dan grafik monitoring.
def filter_harga(
    data: pd.DataFrame,
    wilayah: list[str],
    tahun: int,
    bulan: str,
    selected_date=None,
) -> pd.DataFrame:
    """Menerapkan filter wilayah, periode, dan tanggal spesifik pada harga.

    Jika tanggal spesifik dipilih, tanggal tersebut menjadi batas waktu paling
    rinci dan filter tahun/bulan tetap diselaraskan oleh antarmuka dashboard.
    """

    result = data.copy()
    if wilayah:
        result = result[result["Kabupaten"].isin(wilayah)]
    # Langsung kembalikan hasil satu hari; sinkronisasi tahun dan bulan dilakukan oleh callback di app.py.
    if selected_date is not None:
        result = result[result["Tanggal"].dt.date.eq(selected_date)]
        return result
    result = result[result["Tahun"].eq(tahun)]
    if bulan != "Semua bulan":
        result = result[result["NamaBulan"].eq(bulan)]
    return result


# JISDOR mengikuti filter waktu, tetapi tidak memiliki dimensi kabupaten/kota.
def filter_jisdor(data: pd.DataFrame, tahun: int, bulan: str, selected_date=None) -> pd.DataFrame:
    """Menerapkan filter periode dan tanggal spesifik pada data JISDOR."""

    result = data.copy()
    if selected_date is not None:
        return result[result["Tanggal"].dt.date.eq(selected_date)]
    result = result[result["Tahun"].eq(tahun)]
    if bulan != "Semua bulan":
        result = result[result["NamaBulan"].eq(bulan)]
    return result


# Membandingkan populasi wilayah dengan wilayah yang masih punya observasi valid setelah filter.
def region_coverage(
    full_data: pd.DataFrame,
    filtered_data: pd.DataFrame,
    selected_regions: list[str],
) -> dict[str, object]:
    """Menghitung wilayah cakupan pada filter aktif.

    Saat pengguna tidak memilih wilayah tertentu, seluruh wilayah pada data
    menjadi populasi pembanding. Saat pengguna memilih wilayah, hanya pilihan
    tersebut yang diperiksa. Wilayah tanpa baris pada hasil filter dilaporkan
    sebagai tidak memiliki observasi valid pada cakupan waktu aktif.
    """

    universe = set(selected_regions) if selected_regions else set(full_data["Kabupaten"].dropna().unique())
    available = universe.intersection(set(filtered_data["Kabupaten"].dropna().unique()))
    missing = sorted(universe - available)
    return {
        "total": len(universe),
        "available": sorted(available),
        "missing": missing,
    }


# Hitung statistik harga dari masukan dan kurs terakhir menurut tanggal; periode mengikuti data yang diberikan pemanggil.
def calculate_kpis(harga: pd.DataFrame, jisdor: pd.DataFrame) -> dict[str, Any]:
    """Menghitung KPI berdasarkan data yang sedang terlihat."""

    # Harga kosong menghasilkan KPI kosong, termasuk last_kurs meskipun data kurs mungkin tersedia.
    if harga.empty:
        return {"average": None, "maximum": None, "minimum": None, "regions": 0, "last_kurs": None}
    latest_kurs = jisdor.sort_values("Tanggal")["Kurs"].iloc[-1] if not jisdor.empty else None
    return {
        "average": float(harga["Harga"].mean()),
        "maximum": int(harga["Harga"].max()),
        "minimum": int(harga["Harga"].min()),
        "regions": int(harga["Kabupaten"].nunique()),
        "last_kurs": int(latest_kurs) if pd.notna(latest_kurs) else None,
    }


# Ambil bulan yang tersedia, terjemahkan label Inggris, lalu kembalikan pilihan dalam urutan kalender Indonesia.
def month_options(data: pd.DataFrame) -> list[str]:
    """Menghasilkan daftar bulan Indonesia secara konsisten."""

    order = [
        "Januari", "Februari", "Maret", "April", "Mei", "Juni",
        "Juli", "Agustus", "September", "Oktober", "November", "Desember",
    ]
    available = set(data.get("NamaBulan", pd.Series(dtype=str)).dropna().astype(str))
    english_to_indonesian = {
        "January": "Januari", "February": "Februari", "March": "Maret", "April": "April",
        "May": "Mei", "June": "Juni", "July": "Juli", "August": "Agustus",
        "September": "September", "October": "Oktober", "November": "November", "December": "Desember",
    }
    translated = {english_to_indonesian.get(value, value) for value in available}
    return [month for month in order if month in translated]


# Salin data dan ganti label NamaBulan berbahasa Inggris agar filter UI cocok tanpa mengubah data asal.
def with_indonesian_month(data: pd.DataFrame) -> pd.DataFrame:
    """Mengganti nama bulan hasil warehouse/helper offline menjadi bahasa Indonesia."""

    output = data.copy()
    mapping = {
        "January": "Januari", "February": "Februari", "March": "Maret", "April": "April",
        "May": "Mei", "June": "Juni", "July": "Juli", "August": "Agustus",
        "September": "September", "October": "Oktober", "November": "November", "December": "Desember",
    }
    output["NamaBulan"] = output["NamaBulan"].replace(mapping)
    return output


# Helper offline Excel perlu atribut waktu yang biasanya disediakan dim_waktu.
def _add_time_dimensions(data: pd.DataFrame) -> pd.DataFrame:
    """Menambahkan atribut waktu yang biasanya disediakan oleh Dim_Waktu."""

    output = data.copy()
    output["Tahun"] = output["Tanggal"].dt.year
    output["Bulan"] = output["Tanggal"].dt.month
    output["NamaBulan"] = output["Tanggal"].dt.month_name()
    return output


# Baca geometri peta dari aset lokal dan cache hasilnya; kembalikan None jika berkas hilang atau JSON tidak valid.
@st.cache_data(show_spinner=False)
def load_geojson_jateng() -> dict | None:
    """Memuat GeoJSON kabupaten/kota Jawa Tengah dari aset lokal."""

    try:
        with GEOJSON_PATH.open(encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError):
        return None


# Rata-ratakan harga per kabupaten untuk peta; cakupan historis atau terfilter mengikuti DataFrame masukan.
def map_price_summary(harga: pd.DataFrame) -> pd.DataFrame:
    """Agregasi rata-rata harga per kabupaten untuk peta choropleth."""

    if harga.empty:
        return pd.DataFrame(columns=["Kabupaten", "Harga"])
    return (
        harga.groupby("Kabupaten", as_index=False)["Harga"]
        .mean()
        .rename(columns={"Harga": "RataHarga"})
    )
