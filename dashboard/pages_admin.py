"""Halaman konfigurasi admin."""

from __future__ import annotations

import streamlit as st

from dashboard.config import load_config, save_config


# Hubungkan kunci konfigurasi internal dengan label kotak centang yang dibaca administrator.
VISIBILITY_LABELS = {
    "kpi": "Kartu KPI",
    "peta": "Peta sebaran harga",
    "tren": "Tren harga",
    "perbandingan": "Perbandingan antarwilayah",
    "kmeans": "K-Means clustering",
    "insight": "Business insight",
    "jisdor": "Informasi JISDOR",
}


# Tampilkan pengaturan tersimpan dan simpan perubahan saat formulir dikirim; pemeriksaan peran dilakukan di app.py.
def render_admin_page(available_years: list[int] | None = None) -> None:
    """Merender kontrol konfigurasi yang hanya tersedia untuk admin."""

    st.markdown('<div class="eyebrow">Administrator</div>', unsafe_allow_html=True)
    st.markdown("# Konfigurasi dashboard")
    st.markdown('<p class="page-lead">Atur tampilan modul dan tahun awal yang digunakan saat dashboard dibuka.</p>', unsafe_allow_html=True)
    config = load_config()
    if st.session_state.pop("_admin_config_saved", False):
        st.success("Konfigurasi berhasil disimpan. Tahun default diterapkan pada filter monitoring sesi ini.")
    # Kumpulkan tahun awal dan visibilitas modul dalam satu formulir agar perubahan diterapkan bersama saat disimpan.
    with st.form("dashboard_config_form"):
        default_year = st.number_input("Tahun default", min_value=2017, max_value=2100, value=int(config.get("default_year", 2025)), step=1)
        st.markdown("### Modul yang ditampilkan")
        visibility = config.get("visibility", {})
        updated_visibility: dict[str, bool] = {}
        for key, label in VISIBILITY_LABELS.items():
            updated_visibility[key] = st.checkbox(label, value=bool(visibility.get(key, True)))
        submitted = st.form_submit_button("Simpan konfigurasi", width="stretch")
    # Tulis JSON melalui save_config lalu rerun agar menu dan tampilan membaca pengaturan terbaru.
    if submitted:
        # Tahun di luar data tidak disimpan agar dashboard tidak diam-diam memakai tahun lain.
        if available_years is not None and int(default_year) not in available_years:
            years_text = ", ".join(str(year) for year in sorted(set(available_years)))
            st.error(f"Tahun {int(default_year)} tidak tersedia dalam data. Pilih tahun: {years_text or 'belum tersedia'}.")
            return
        config["default_year"] = int(default_year)
        config["visibility"] = updated_visibility
        save_config(config)
        # Tandai tahun baru untuk diterapkan oleh render_filters pada rerun.
        # Tidak mengubah data, ETL, database, atau hasil analisis.
        st.session_state["_apply_default_year"] = int(default_year)
        st.session_state["_admin_config_saved"] = True
        st.rerun()
    # Catatan UI membedakan cakupan peta historis penuh dari komponen monitoring yang mengikuti filter.
    st.markdown('<div class="callout" style="margin-top:1rem;"><b>Akses:</b> Halaman ini hanya tersedia untuk role administrator. Pengguna biasa akan diarahkan kembali ke ringkasan dashboard.<br><b>Catatan:</b> Peta sebaran harga memakai rata-rata historis penuh, bukan periode terfilter.</div>', unsafe_allow_html=True)
