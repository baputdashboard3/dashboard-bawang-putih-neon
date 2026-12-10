"""Entry point Streamlit untuk Executive Dashboard Harga Bawang Putih."""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

# Tambahkan akar proyek agar modul dashboard dapat diimpor saat dijalankan lewat Streamlit.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard.auth import current_user, login_form, logout  # noqa: E402
from dashboard.components import render_footer, render_sidebar_brand  # noqa: E402
from dashboard.config import load_config  # noqa: E402
from dashboard.data import filter_harga, filter_jisdor, load_all_data, month_options, with_indonesian_month  # noqa: E402
from dashboard.pages_admin import render_admin_page  # noqa: E402
from dashboard.pages_dashboard import (  # noqa: E402
    render_clustering_page,
    render_header,
    render_insight_page,
    render_jisdor_page,
    render_kpi_strip,
    render_monitoring_page,
    render_overview,
)
from dashboard.styles import inject_global_styles  # noqa: E402


# Siapkan tata letak halaman dan gaya global sebelum komponen antarmuka dirender.
st.set_page_config(page_title="Executive Dashboard · Harga Bawang Putih Jateng", page_icon="", layout="wide", initial_sidebar_state="expanded")
inject_global_styles()


# Reset callback: mengembalikan semua widget monitoring ke nilai awal.
# Callback tombol reset: pulihkan wilayah, tahun awal, bulan, dan tanggal sebelum widget dirender ulang.
def _reset_filter_state(default_year: int) -> None:
    """Mengembalikan semua filter monitoring ke nilai awal."""

    st.session_state["filter_regions"] = []
    st.session_state["filter_year"] = default_year
    st.session_state["filter_month"] = "Semua bulan"
    st.session_state["filter_date"] = None


# Saat tanggal dipilih, tahun dan bulan diselaraskan agar periode tidak bertentangan.
# Callback tanggal: ambil tanggal dari sesi dan sesuaikan tahun serta bulan agar pilihan tidak bertentangan.
def _sync_date_filter() -> None:
    """Menyelaraskan tahun dan bulan saat tanggal spesifik dipilih."""

    selected_date = st.session_state.get("filter_date")
    if selected_date is not None:
        st.session_state["filter_year"] = selected_date.year
        st.session_state["filter_month"] = {
            1: "Januari", 2: "Februari", 3: "Maret", 4: "April",
            5: "Mei", 6: "Juni", 7: "Juli", 8: "Agustus",
            9: "September", 10: "Oktober", 11: "November", 12: "Desember",
        }[selected_date.month]


# Perubahan tahun atau bulan menghapus tanggal spesifik yang lama.
# Callback perubahan tahun/bulan: kosongkan tanggal agar penyaringan kembali menggunakan periode.
def _clear_date_filter() -> None:
    """Menghapus tanggal spesifik ketika periode dipilih ulang."""

    st.session_state["filter_date"] = None


# Filter global dipakai oleh halaman monitoring; halaman analisis penuh melewatinya.
# Bentuk pilihan dari data harga; kembalikan wilayah, tahun, bulan, dan jumlah filter tambahan yang aktif.
def render_filters(harga, month_values: list[str], default_year: int) -> tuple[list[str], int, str, int]:
    """Merender strip filter horizontal di atas konten utama."""

    regions = sorted(harga["Kabupaten"].dropna().unique().tolist())
    years = sorted(harga["Tahun"].dropna().astype(int).unique().tolist())
    year_index = years.index(default_year) if default_year in years else max(0, len(years) - 1)

    # Konfigurasi Admin disimpan setelah filter global dibuat pada alur utama.
    # Flag ini diterapkan sebelum widget dibuat pada rerun berikutnya agar nilai
    # default baru tidak tertahan oleh nilai lama di session_state.
    pending_year = st.session_state.pop("_apply_default_year", None)
    if pending_year in years:
        st.session_state["filter_year"] = pending_year
        st.session_state["filter_date"] = None

    with st.container(key="filter_panel"):
        st.markdown('<div class="filter-title">Filter monitoring</div>', unsafe_allow_html=True)
        col_region, col_year, col_month, col_reset = st.columns(
            [2.25, 1, 1, 0.72], gap="small", vertical_alignment="bottom"
        )
        with col_region:
            selected_regions = st.multiselect("Kabupaten / Kota", regions, key="filter_regions", placeholder="Semua wilayah")
        with col_year:
            selected_year = st.selectbox(
                "Tahun", years,
                index=None if "filter_year" in st.session_state else year_index,
                key="filter_year", on_change=_clear_date_filter,
            )
        with col_month:
            selected_month = st.selectbox("Bulan", month_values, key="filter_month", on_change=_clear_date_filter)
        with col_reset:
            st.button(
                "Reset filter",
                width="stretch",
                on_click=_reset_filter_state,
                args=(years[year_index],),
            )
    # Penghitung ini hanya mencakup wilayah dan bulan, bukan tahun maupun tanggal spesifik.
    active_filters = int(bool(selected_regions)) + int(selected_month != "Semua bulan")
    return selected_regions, selected_year, selected_month, active_filters


# Date picker membatasi harga dan JISDOR ke satu tanggal yang sama.
# Batasi kalender menurut rentang data harga; hasilnya satu tanggal atau None jika tidak dipilih.
def render_date_filter(harga: pd.DataFrame) -> date | None:
    """Merender filter tanggal spesifik (opsional)."""

    # Gunakan rentang cadangan hanya jika data kosong; selain itu ikuti tanggal minimum dan maksimum data.
    if harga.empty:
        min_date = datetime(2017, 1, 1).date()
        max_date = datetime(2025, 12, 31).date()
    else:
        min_date = harga["Tanggal"].min().date()
        max_date = harga["Tanggal"].max().date()

    with st.container(key="date_filter_panel"):
        selected_date = st.date_input(
            "Tanggal spesifik",
            value=None,
            min_value=min_date,
            max_value=max_date,
            format="DD/MM/YYYY",
            key="filter_date",
            on_change=_sync_date_filter,
            help="Pilih tanggal untuk membatasi monitoring ke satu hari; kosongkan untuk menggunakan tahun dan bulan.",
        )
    return selected_date


# Gabungkan konfigurasi visibilitas dan peran pengguna menjadi menu; kembalikan nama halaman terpilih.
def make_sidebar(harga, config, user) -> str:
    """Merender branding dan navigasi sidebar."""

    visibility = config["visibility"]
    pages = [("", "Executive Dashboard")]
    page_map = [
        ("", "Pemantauan Harga", "monitoring"),
        ("", "K-Means Clustering", "kmeans"),
        ("", "Business Insight", "insight"),
        ("", "Informasi JISDOR", "jisdor"),
    ]
    pages.extend((icon, label) for icon, label, key in page_map if visibility.get(key, True))
    # Menu konfigurasi hanya ditambahkan untuk admin; pemeriksaan akses juga dilakukan saat halaman dibuka.
    if user.role == "admin":
        pages.append(("", "Konfigurasi Dashboard"))
    current_page = st.session_state.get("page", "Executive Dashboard")
    page_names = [label for _, label in pages]
    # Pilihan halaman lama atau modul yang disembunyikan dikembalikan ke Executive Dashboard.
    if current_page not in page_names:
        current_page = "Executive Dashboard"
    # Tombol navigasi menyimpan halaman aktif di sesi agar pilihan bertahan pada rerun.
    with st.sidebar:
        st.markdown('<div class="side-label">Menu utama</div>', unsafe_allow_html=True)
        page = current_page
        for icon, label in pages[:1]:
            if st.button(label, key=f"nav_{label}", type="primary" if current_page == label else "secondary", use_container_width=True):
                page = label
        if len(pages) > 1:
            st.markdown('<div class="side-label side-label-spaced">Analisis & informasi</div>', unsafe_allow_html=True)
            for icon, label in pages[1:]:
                if st.button(label, key=f"nav_{label}", type="primary" if current_page == label else "secondary", use_container_width=True):
                    page = label
        st.session_state.page = page
        st.markdown('<div class="sidebar-spacer"></div><div class="side-rule"></div>', unsafe_allow_html=True)
    st.sidebar.markdown(
        f"""
        <div class="sidebar-note">
          <div class="sidebar-note-title">Cakupan data</div>
          <p>29 kabupaten · 2017-2025</p>
          <p>Harga harian SIHATI dan kurs JISDOR Bank Indonesia.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    render_sidebar_brand(user)
    # Keluar menghapus identitas sesi melalui modul autentikasi, lalu memicu rerun.
    if st.sidebar.button("Keluar dari sesi", width="stretch"):
        logout()
    return page


# Alur utama: autentikasi -> muat data -> filter monitoring -> routing halaman.
# Alur utama: validasi sesi, muat data, tentukan halaman, terapkan filter, lalu render konten.
def main() -> None:
    """Menjalankan alur login dan dashboard."""

    # Pengguna tanpa sesi hanya melihat formulir login; data dashboard belum dimuat pada cabang ini.
    user = current_user()
    if user is None:
        login_form()
        st.markdown('<div class="login-meta">Sumber data: SIHATI Provinsi Jawa Tengah · Bank Indonesia (JISDOR)</div>', unsafe_allow_html=True)
        return
    # Versi deployment hanya membaca PostgreSQL Neon; kegagalan ditampilkan tanpa fallback Excel.
    try:
        harga, jisdor, source = load_all_data()
    except RuntimeError as error:
        st.error(str(error))
        st.info("Periksa DATABASE_URL PostgreSQL pada Settings > Secrets dan pastikan warehouse Neon sudah diisi. Versi ini tidak memakai fallback Excel.")
        return
    # Samakan label bulan kedua sumber sebelum menyusun pilihan dan menerapkan filter.
    harga = with_indonesian_month(harga)
    jisdor = with_indonesian_month(jisdor)
    config = load_config()
    page = make_sidebar(harga, config, user)
    # K-Means dan Business Insight memakai histori penuh; filter monitoring disembunyikan.
    # Halaman analisis tidak menampilkan filter monitoring dan menerima histori harga penuh, bukan hasil filter.
    if page in ("K-Means Clustering", "Business Insight"):
        # Pertahankan pilihan monitoring saat widget disembunyikan di halaman analisis.
        # Penulisan ulang kunci menjaga nilai sesi dari pembersihan widget Streamlit yang sedang tidak dirender.
        for key in ("filter_regions", "filter_year", "filter_month", "filter_date"):
            if key in st.session_state:
                st.session_state[key] = st.session_state[key]
        render_header(int(harga["Tahun"].max()), source, "Semua bulan", history_data=harga)
        if page == "K-Means Clustering":
            render_clustering_page(harga)
        else:
            render_insight_page(harga)
        # Akhiri cabang analisis agar alur filter dan halaman monitoring di bawah tidak ikut dijalankan.
        render_footer(("SIHATI Provinsi Jawa Tengah", "Bank Indonesia JISDOR"))
        return

    # Halaman lain memakai filter bersama; tanggal spesifik menggantikan batas waktu tahun/bulan.
    months = month_options(harga)
    regions, year, month, active_filters = render_filters(harga, ["Semua bulan", *months], int(config.get("default_year", 2025)))
    selected_date = render_date_filter(harga)
    # Data hasil filter dipakai untuk KPI, grafik tren, perbandingan, dan tabel monitoring.
    # Harga disaring menurut wilayah dan waktu, sedangkan JISDOR hanya menurut waktu karena kurs bersifat nasional.
    filtered_harga = filter_harga(harga, regions, year, month, selected_date=selected_date)
    filtered_jisdor = filter_jisdor(jisdor, year, month, selected_date=selected_date)

    # Batasi akses admin sebelum merender formulir yang dapat menulis konfigurasi JSON.
    if page == "Konfigurasi Dashboard":
        if user.role == "admin":
            render_admin_page(available_years=sorted(harga["Tahun"].dropna().astype(int).unique().tolist()))
        else:
            st.error("Akses ditolak. Halaman konfigurasi hanya tersedia untuk administrator.")
        return

    render_header(year, source, month)
    # Ringkasan menerima data terfilter untuk monitoring dan harga penuh sebagai konteks historis.
    if page == "Executive Dashboard":
        visibility = config["visibility"]
        if visibility.get("kpi", True):
            render_kpi_strip(
                filtered_harga,
                filtered_jisdor,
                month,
                year,
                harga,
                selected_regions=regions,
                selected_date=selected_date,
            )
        # KPI sudah dirender di atas; sakelar visibilitas menentukan bagian ringkasan yang ditampilkan.
        render_overview(
            filtered_harga,
            filtered_jisdor,
            month,
            year,
            harga,
            show_kpi=False,
            show_map=visibility.get("peta", True),
            show_trend=visibility.get("tren", True),
            show_comparison=visibility.get("perbandingan", True),
            show_kmeans=visibility.get("kmeans", True),
            show_insight=visibility.get("insight", True),
            show_jisdor=visibility.get("jisdor", True),
        )
    # Arahkan data sesuai halaman: monitoring/JISDOR terfilter, sedangkan analisis memakai histori penuh.
    elif page == "Pemantauan Harga":
        render_monitoring_page(filtered_harga)
    elif page == "K-Means Clustering":
        render_clustering_page(harga)
    elif page == "Business Insight":
        render_insight_page(harga)
    elif page == "Informasi JISDOR":
        render_jisdor_page(filtered_jisdor)
    render_footer(("SIHATI Provinsi Jawa Tengah", "Bank Indonesia JISDOR"))


# Jalankan alur aplikasi ketika berkas ini menjadi titik masuk, bukan saat hanya diimpor.
if __name__ == "__main__":
    main()
