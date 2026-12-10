"""Autentikasi sederhana berbasis session state Streamlit."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import streamlit as st


# Simpan identitas dan peran pengguna dalam objek tetap; kata sandi tidak menjadi bagian objek sesi.
@dataclass(frozen=True)
class User:
    """Representasi pengguna yang sedang masuk."""

    username: str
    role: str


# Baca akun dari st.secrets, bukan kredensial yang ditulis langsung dalam kode sumber.
def _load_users() -> dict[str, tuple[str, str]]:
    """Membaca kredensial pengguna dari ``st.secrets``.

    Kredensial TIDAK pernah ditulis di dalam kode, sehingga repo aman dipublikasikan
    dan perilaku lokal maupun Streamlit Cloud identik. Bila secrets belum diisi,
    aplikasi berhenti dengan pesan yang menjelaskan cara memperbaikinya.
    """

    try:
        configured = st.secrets["auth"]["users"]
    except Exception:  # noqa: BLE001 - secrets belum dibuat
        configured = None

    # Normalisasi nama pengguna dan abaikan entri tanpa password/role yang dapat dibaca.
    users: dict[str, tuple[str, str]] = {}
    if configured:
        for username, record in configured.items():
            try:
                users[str(username).strip().lower()] = (
                    str(record["password"]),
                    str(record["role"]),
                )
            except (KeyError, TypeError):
                continue

    # Tanpa akun valid, hentikan pemuatan autentikasi dengan petunjuk konfigurasi, bukan akun bawaan.
    if not users:
        raise RuntimeError(
            "Kredensial pengguna belum dikonfigurasi. "
            "Lokal: salin .streamlit/secrets.toml.example menjadi .streamlit/secrets.toml "
            "lalu isi password. Streamlit Cloud: isi pada Settings > Secrets."
        )
    return users


# Akun dimuat saat modul diimpor; secrets harus tersedia sebelum formulir login dapat ditampilkan.
USERS: Final[dict[str, tuple[str, str]]] = _load_users()


# Baca username dan role dari sesi; kembalikan User hanya jika kedua nilai tersedia.
def current_user() -> User | None:
    """Mengembalikan pengguna aktif, atau ``None`` jika belum login."""

    username = st.session_state.get("username")
    role = st.session_state.get("role")
    if not username or not role:
        return None
    return User(username=username, role=role)


# Cocokkan nama pengguna yang dinormalisasi dan password persis; hasilnya User atau None.
def authenticate(username: str, password: str) -> User | None:
    """Memvalidasi kredensial demo dan mengembalikan objek pengguna."""

    record = USERS.get(username.strip().lower())
    if record is None or record[0] != password:
        return None
    return User(username=username.strip().lower(), role=record[1])


# Tampilkan formulir login; validasi masukan hanya setelah pengguna menekan tombol kirim.
def login_form() -> None:
    """Merender halaman login dan menangani submit form."""

    from dashboard.components import render_login_page

    render_login_page()
    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Username", placeholder="Masukkan username")
        password = st.text_input("Password", type="password", placeholder="Masukkan password")
        submitted = st.form_submit_button("Masuk ke dashboard", width="stretch")

    # Login gagal menampilkan pesan; login berhasil menyimpan identitas dan memulai ulang tampilan.
    if submitted:
        user = authenticate(username, password)
        if user is None:
            st.error("Username atau password belum sesuai.")
        else:
            st.session_state.username = user.username
            st.session_state.role = user.role
            # Nama halaman awal ini akan dipetakan ke halaman bawaan jika tidak ada di menu sidebar.
            st.session_state.page = "Ringkasan"
            st.rerun()


# Hapus identitas serta halaman sesi, lalu rerun; kunci filter lain tidak dihapus oleh fungsi ini.
def logout() -> None:
    """Menghapus sesi pengguna aktif."""

    for key in ("username", "role", "page"):
        st.session_state.pop(key, None)
    st.rerun()
