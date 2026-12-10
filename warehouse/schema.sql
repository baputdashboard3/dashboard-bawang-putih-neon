-- PostgreSQL reference schema for a NEW, EMPTY dedicated warehouse only.
-- The database must already exist; this script never creates a database.
-- Use the guarded ETL --dry-run, then --apply --confirm-schema bawang_putih_dashboard.
-- The loader enforces an empty target and executes equivalent DDL transactionally.
-- No objects in public are created or modified. Never rerun over existing objects.
CREATE SCHEMA IF NOT EXISTS bawang_putih_dashboard;

CREATE TABLE bawang_putih_dashboard.dim_waktu (
    waktukey INTEGER PRIMARY KEY,
    tanggal DATE NOT NULL,
    hari INTEGER NOT NULL,
    bulan INTEGER NOT NULL,
    namabulan VARCHAR(20) NOT NULL,
    kuartal INTEGER NOT NULL,
    tahun INTEGER NOT NULL,
    CONSTRAINT uq_dim_waktu_tanggal UNIQUE (tanggal),
    CONSTRAINT ck_dim_waktu_hari CHECK (hari BETWEEN 1 AND 31),
    CONSTRAINT ck_dim_waktu_bulan CHECK (bulan BETWEEN 1 AND 12),
    CONSTRAINT ck_dim_waktu_kuartal CHECK (kuartal BETWEEN 1 AND 4),
    CONSTRAINT ck_dim_waktu_tahun CHECK (tahun BETWEEN 1 AND 9999),
    CONSTRAINT ck_dim_waktu_key CHECK (waktukey = tahun * 10000 + bulan * 100 + hari),
    CONSTRAINT ck_dim_waktu_calendar CHECK (
        hari = EXTRACT(DAY FROM tanggal) AND bulan = EXTRACT(MONTH FROM tanggal)
        AND tahun = EXTRACT(YEAR FROM tanggal) AND kuartal = EXTRACT(QUARTER FROM tanggal)
    )
);
CREATE TABLE bawang_putih_dashboard.dim_wilayah (
    wilayahkey INTEGER PRIMARY KEY,
    namakabupaten VARCHAR(100) NOT NULL,
    provinsi VARCHAR(50) NOT NULL,
    CONSTRAINT uq_dim_wilayah_nama UNIQUE (namakabupaten),
    CONSTRAINT ck_dim_wilayah_key CHECK (wilayahkey > 0),
    CONSTRAINT ck_dim_wilayah_nama CHECK (length(trim(namakabupaten)) > 0),
    CONSTRAINT ck_dim_wilayah_provinsi CHECK (provinsi = 'Jawa Tengah')
);
CREATE TABLE bawang_putih_dashboard.fact_harga (
    waktukey INTEGER NOT NULL REFERENCES bawang_putih_dashboard.dim_waktu(waktukey),
    wilayahkey INTEGER NOT NULL REFERENCES bawang_putih_dashboard.dim_wilayah(wilayahkey),
    harga INTEGER NOT NULL,
    PRIMARY KEY (waktukey, wilayahkey),
    CONSTRAINT ck_fact_harga_positive CHECK (harga > 0)
);
CREATE TABLE bawang_putih_dashboard.fact_jisdor (
    waktukey INTEGER PRIMARY KEY REFERENCES bawang_putih_dashboard.dim_waktu(waktukey),
    kurs INTEGER NOT NULL,
    CONSTRAINT ck_fact_jisdor_positive CHECK (kurs > 0)
);
