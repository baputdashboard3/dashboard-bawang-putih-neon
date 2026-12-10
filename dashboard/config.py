"""Konfigurasi dashboard dan kontrol visibilitas halaman."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


# Lokasi JSON ditentukan relatif terhadap akar proyek agar tidak bergantung pada direktori kerja.
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "dashboard_config.json"

# Nilai awal menyediakan tahun, wilayah, dan sakelar tampilan saat pengaturan tersimpan belum tersedia.
DEFAULT_CONFIG: dict[str, Any] = {
    "default_year": 2025,
    "default_wilayah": [],
    "visibility": {
        "kpi": True,
        "peta": True,
        "tren": True,
        "perbandingan": True,
        "kmeans": True,
        "insight": True,
        "jisdor": True,
    },
}


# Baca JSON jika tersedia; gabungkan pengaturan tersimpan dengan nilai bawaan dan kembalikan kamus baru.
def load_config() -> dict[str, Any]:
    """Membaca konfigurasi JSON dengan fallback konfigurasi bawaan."""

    try:
        with CONFIG_PATH.open(encoding="utf-8") as file:
            loaded = json.load(file)
    except (OSError, json.JSONDecodeError):
        loaded = {}
    # Salin hingga kamus bersarang agar penggabungan visibility tidak mengubah DEFAULT_CONFIG.
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    config.update({key: value for key, value in loaded.items() if key != "visibility"})
    # Gabungkan sakelar per modul sehingga kunci visibility yang belum disimpan tetap memakai nilai bawaan.
    config["visibility"].update(loaded.get("visibility", {}))
    return config


# Terima kamus konfigurasi dan tulis ulang JSON; perubahan ini berlaku untuk dashboard secara bersama.
def save_config(config: dict[str, Any]) -> None:
    """Menyimpan konfigurasi dashboard ke file JSON."""

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG_PATH.open("w", encoding="utf-8") as file:
        json.dump(config, file, ensure_ascii=False, indent=2)
