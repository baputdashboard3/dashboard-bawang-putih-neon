"""Validate first, then load once into an empty dedicated PostgreSQL schema."""
from numbers import Number

import numpy as np
import pandas as pd
from sqlalchemy import (
    CheckConstraint, Column, Date, ForeignKey, Integer, MetaData, String,
    Table, UniqueConstraint, select, text,
)
from sqlalchemy.schema import CreateSchema

from warehouse.connection import SCHEMA, create_db_engine

# Compatibility only: never captures credentials or chooses a default database.
URL = ""

metadata = MetaData(schema=SCHEMA)
dim_waktu = Table(
    "dim_waktu", metadata,
    Column("waktukey", Integer, primary_key=True, autoincrement=False),
    Column("tanggal", Date, nullable=False),
    Column("hari", Integer, nullable=False),
    Column("bulan", Integer, nullable=False),
    Column("namabulan", String(20), nullable=False),
    Column("kuartal", Integer, nullable=False),
    Column("tahun", Integer, nullable=False),
    UniqueConstraint("tanggal", name="uq_dim_waktu_tanggal"),
    CheckConstraint("hari BETWEEN 1 AND 31", name="ck_dim_waktu_hari"),
    CheckConstraint("bulan BETWEEN 1 AND 12", name="ck_dim_waktu_bulan"),
    CheckConstraint("kuartal BETWEEN 1 AND 4", name="ck_dim_waktu_kuartal"),
    CheckConstraint("tahun BETWEEN 1 AND 9999", name="ck_dim_waktu_tahun"),
    CheckConstraint("waktukey = tahun * 10000 + bulan * 100 + hari", name="ck_dim_waktu_key"),
    CheckConstraint(
        "hari = EXTRACT(DAY FROM tanggal) AND bulan = EXTRACT(MONTH FROM tanggal) "
        "AND tahun = EXTRACT(YEAR FROM tanggal) "
        "AND kuartal = EXTRACT(QUARTER FROM tanggal)",
        name="ck_dim_waktu_calendar",
    ),
)
dim_wilayah = Table(
    "dim_wilayah", metadata,
    Column("wilayahkey", Integer, primary_key=True, autoincrement=False),
    Column("namakabupaten", String(100), nullable=False),
    Column("provinsi", String(50), nullable=False),
    UniqueConstraint("namakabupaten", name="uq_dim_wilayah_nama"),
    CheckConstraint("wilayahkey > 0", name="ck_dim_wilayah_key"),
    CheckConstraint("length(trim(namakabupaten)) > 0", name="ck_dim_wilayah_nama"),
    CheckConstraint("provinsi = 'Jawa Tengah'", name="ck_dim_wilayah_provinsi"),
)
fact_harga = Table(
    "fact_harga", metadata,
    Column("waktukey", Integer, ForeignKey(f"{SCHEMA}.dim_waktu.waktukey"), primary_key=True, autoincrement=False),
    Column("wilayahkey", Integer, ForeignKey(f"{SCHEMA}.dim_wilayah.wilayahkey"), primary_key=True, autoincrement=False),
    Column("harga", Integer, nullable=False),
    CheckConstraint("harga > 0", name="ck_fact_harga_positive"),
)
fact_jisdor = Table(
    "fact_jisdor", metadata,
    Column("waktukey", Integer, ForeignKey(f"{SCHEMA}.dim_waktu.waktukey"), primary_key=True, autoincrement=False),
    Column("kurs", Integer, nullable=False),
    CheckConstraint("kurs > 0", name="ck_fact_jisdor_positive"),
)
TABLES = (dim_waktu, dim_wilayah, fact_harga, fact_jisdor)


def _validated_source(frame, columns, numeric, duplicate_key, label):
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError(f"{label}: an input DataFrame with rows is required.")
    if not frame.columns.is_unique or not set(columns).issubset(frame.columns):
        raise ValueError(f"{label}: required columns are missing or duplicated.")
    out = frame.loc[:, columns].copy()
    try:
        if out["Tanggal"].map(lambda value: isinstance(value, Number)).any():
            raise ValueError
        dates = pd.to_datetime(out["Tanggal"], errors="raise", format="mixed")
        if dates.isna().any() or dates.dt.tz is not None or not dates.eq(dates.dt.normalize()).all():
            raise ValueError
        out["Tanggal"] = dates.dt.date
    except (TypeError, ValueError, AttributeError, OverflowError):
        raise ValueError(f"{label}: dates must be non-null, timezone-free calendar dates.") from None
    try:
        values = pd.to_numeric(out[numeric], errors="raise")
        if (
            values.isna().any() or not np.isfinite(values).all()
            or (values <= 0).any() or (values > 2147483647).any()
            or (values % 1 != 0).any()
        ):
            raise ValueError
        out[numeric] = values.astype("int64")
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label}: values must be positive PostgreSQL integers; no imputation is performed.") from None
    if "Kabupaten" in out:
        valid_names = out["Kabupaten"].map(
            lambda name: isinstance(name, str) and 0 < len(name) <= 100 and name == name.strip()
        )
        if not valid_names.all():
            raise ValueError(f"{label}: county names must be nonempty, trimmed strings of at most 100 characters.")
    if out.duplicated(duplicate_key).any():
        raise ValueError(f"{label}: duplicate fact keys are not allowed.")
    return out


def prepare_warehouse(harga, jisdor):
    """Build every dimension/fact and validate parity without a DB connection."""
    harga = _validated_source(harga, ["Tanggal", "Kabupaten", "Harga"], "Harga", ["Tanggal", "Kabupaten"], "Harga")
    jisdor = _validated_source(jisdor, ["Tanggal", "Kurs"], "Kurs", ["Tanggal"], "JISDOR")
    dates = pd.Series(sorted(set(harga["Tanggal"]) | set(jisdor["Tanggal"])))
    dt = pd.to_datetime(dates)
    waktu = pd.DataFrame({
        "waktukey": dt.dt.strftime("%Y%m%d").astype("int64"),
        "tanggal": dates,
        "hari": dt.dt.day,
        "bulan": dt.dt.month,
        "namabulan": dt.dt.strftime("%B"),
        "kuartal": dt.dt.quarter,
        "tahun": dt.dt.year,
    })
    names = sorted(harga["Kabupaten"].unique())
    wilayah = pd.DataFrame({
        "wilayahkey": range(1, len(names) + 1),
        "namakabupaten": names,
        "provinsi": "Jawa Tengah",
    })
    time_keys = waktu.set_index("tanggal")["waktukey"]
    county_keys = wilayah.set_index("namakabupaten")["wilayahkey"]
    fh = pd.DataFrame({
        "waktukey": harga["Tanggal"].map(time_keys),
        "wilayahkey": harga["Kabupaten"].map(county_keys),
        "harga": harga["Harga"],
    }).reset_index(drop=True)
    fj = pd.DataFrame({
        "waktukey": jisdor["Tanggal"].map(time_keys),
        "kurs": jisdor["Kurs"],
    }).reset_index(drop=True)
    if fh.isna().any().any() or fj.isna().any().any():
        raise ValueError("Warehouse keys do not cover every transformed observation.")
    if len(fh) != len(harga) or len(fj) != len(jisdor):
        raise ValueError("Warehouse row counts must exactly match the transformed extracts.")
    # Reverse keys and compare every value: no missing-date expansion or filling.
    recovered_harga = fh.merge(waktu[["waktukey", "tanggal"]], validate="many_to_one").merge(
        wilayah[["wilayahkey", "namakabupaten"]], validate="many_to_one"
    ).rename(columns={"tanggal": "Tanggal", "namakabupaten": "Kabupaten", "harga": "Harga"})
    recovered_jisdor = fj.merge(waktu[["waktukey", "tanggal"]], validate="one_to_one").rename(
        columns={"tanggal": "Tanggal", "kurs": "Kurs"}
    )
    for expected, actual, keys in (
        (harga, recovered_harga, ["Tanggal", "Kabupaten"]),
        (jisdor, recovered_jisdor, ["Tanggal"]),
    ):
        pd.testing.assert_frame_equal(
            expected.sort_values(keys).reset_index(drop=True),
            actual[expected.columns].sort_values(keys).reset_index(drop=True),
            check_dtype=False,
        )
    return {"dim_waktu": waktu, "dim_wilayah": wilayah, "fact_harga": fh, "fact_jisdor": fj}


def warehouse_summary(frames):
    """Safe validation summary for dry-run output (never includes a URL)."""
    dates = frames["dim_waktu"]["tanggal"]
    return {
        "schema": SCHEMA,
        "rows": {name: len(frame) for name, frame in frames.items()},
        "date_min": str(dates.min()),
        "date_max": str(dates.max()),
        "positive_values": True,
        "transformed_extract_parity": True,
        "imputed_rows": 0,
    }


def load_warehouse(harga, jisdor, url=None, *, confirm_schema=None):
    """Write only with confirmation, into an entirely empty dedicated schema.

    All validation occurs before opening a transaction. DDL, inserts and full
    readback use the same connection; any failure rolls the whole load back.
    Existing objects (even empty tables) are rejected rather than replaced.
    """
    if confirm_schema != SCHEMA:
        raise ValueError(f"Writing requires explicit confirm_schema={SCHEMA!r}; use ETL dry-run first.")
    frames = prepare_warehouse(harga, jisdor)
    engine = create_db_engine(url)
    try:
        with engine.begin() as connection:
            # Serialize competing instances of this loader; the lock is transactional.
            connection.execute(text(
                "SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtext(:schema))"
            ), {"schema": SCHEMA})
            connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
            existing = connection.execute(text(
                "SELECT d.objid FROM pg_catalog.pg_depend d "
                "JOIN pg_catalog.pg_namespace n ON n.oid = d.refobjid "
                "WHERE d.refclassid = 'pg_catalog.pg_namespace'::regclass "
                "AND n.nspname = :schema LIMIT 1"
            ), {"schema": SCHEMA}).first()
            if existing is not None:
                raise ValueError(
                    f"Target schema {SCHEMA} is not empty. No existing objects were changed; "
                    "choose a separate database with an empty dedicated schema."
                )
            metadata.create_all(connection, checkfirst=False)
            for table in TABLES:
                frames[table.name].to_sql(
                    table.name, connection, schema=SCHEMA, if_exists="append",
                    index=False, chunksize=1000, method="multi",
                )
            for table in TABLES:
                actual = pd.read_sql(select(table), connection)
                expected = frames[table.name]
                keys = [column.name for column in table.primary_key]
                pd.testing.assert_frame_equal(
                    expected.sort_values(keys).reset_index(drop=True),
                    actual[expected.columns].sort_values(keys).reset_index(drop=True),
                    check_dtype=False,
                )
    except ValueError:
        raise
    except Exception:
        # Driver exceptions may include credentials, bound values or the URL.
        raise RuntimeError(
            "Warehouse load failed and was rolled back. Check schema permissions, "
            "connectivity and input validity; connection details are intentionally hidden."
        ) from None
    finally:
        engine.dispose()
    return warehouse_summary(frames)
