"""Offline migration safety tests: no PostgreSQL server or credentials required."""
import contextlib
import importlib
import io
import json
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from warehouse import connection, loader
from etl import run_etl
from analytics.features import build_features

# Reserved .invalid domain, deliberately without real credentials.
FAKE_URL = "postgresql://warehouse.invalid/offline_unit_test"


def sample_sources():
    harga = pd.DataFrame({
        "Tanggal": pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-01"]).date,
        "Kabupaten": ["Alpha", "Alpha", "Beta"],
        "Harga": [10000, 12000, 15000],
    })
    jisdor = pd.DataFrame({
        "Tanggal": pd.to_datetime(["2024-01-01", "2024-01-02"]).date,
        "Kurs": [15000, 15001],
    })
    return harga, jisdor


class ConnectionTests(unittest.TestCase):
    def test_import_does_not_resolve_configuration_or_connect(self):
        try:
            with patch.dict(os.environ, {}, clear=True), patch("sqlalchemy.create_engine") as create:
                importlib.reload(connection)
            create.assert_not_called()
        finally:
            # Restore the real factory so this import test cannot affect other suites.
            importlib.reload(connection)

    def test_environment_precedes_secrets_and_normalizes_aliases(self):
        for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
            with self.subTest(prefix=prefix), patch.dict(os.environ, {"DATABASE_URL": prefix + "warehouse.invalid/offline_unit_test"}):
                self.assertEqual(
                    connection.get_database_url(),
                    "postgresql+psycopg2://warehouse.invalid/offline_unit_test?sslmode=require",
                )

    def test_root_streamlit_secret_is_lazy_fallback(self):
        fake_streamlit = types.ModuleType("streamlit")
        fake_streamlit.secrets = {"DATABASE_URL": FAKE_URL}
        fake_errors = types.ModuleType("streamlit.errors")
        fake_errors.StreamlitSecretNotFoundError = type("MissingSecret", (Exception,), {})
        with patch.dict(os.environ, {}, clear=True), patch.dict(sys.modules, {"streamlit": fake_streamlit, "streamlit.errors": fake_errors}):
            self.assertIn("sslmode=require", connection.get_database_url())
            fake_streamlit.secrets = MagicMock()
            fake_streamlit.secrets.get.side_effect = fake_errors.StreamlitSecretNotFoundError("secret path hidden")
            with self.assertRaises(ValueError) as raised:
                connection.get_database_url()
            self.assertNotIn("secret path hidden", str(raised.exception))

    def test_missing_and_malformed_configuration_never_echoes_input(self):
        bad_urls = [
            "", "mysql://warehouse.invalid/database", "postgresql://", "postgresql://warehouse.invalid/",
            "postgresql://warehouse.invalid:wrong/db", "postgresql://warehouse.invalid:99999/db",
            "postgresql://warehouse.invalid/db/nested", "psql '" + FAKE_URL + "'",
            "postgresql://embedded://warehouse.invalid/db", FAKE_URL + "\n",
            FAKE_URL + "#fragment", FAKE_URL + "?sslmode=disable", FAKE_URL + "?sslmode=prefer",
            FAKE_URL + "?sslmode=allow", FAKE_URL + "?options=-csearch_path%3Dpublic",
            FAKE_URL + "?host=elsewhere.invalid", FAKE_URL + "?dbname=another",
            "postgresql://example%zz@warehouse.invalid/db", "postgresql://example@@warehouse.invalid/db",
        ]
        for url in bad_urls:
            with self.subTest(url=url), self.assertRaises(ValueError) as raised:
                connection.create_db_engine(url)
            if url:
                self.assertNotIn(url, str(raised.exception))
            self.assertIsNone(raised.exception.__cause__)

    def test_engine_always_sets_dedicated_search_path(self):
        with patch.object(connection, "create_engine") as create:
            result = connection.create_db_engine(FAKE_URL)
        self.assertIs(result, create.return_value)
        args, kwargs = create.call_args
        self.assertTrue(args[0].startswith("postgresql+psycopg2://"))
        self.assertIn("sslmode=require", args[0])
        self.assertEqual(kwargs["connect_args"]["options"], "-csearch_path=bawang_putih_dashboard,public")
        self.assertTrue(kwargs["hide_parameters"])
        create.return_value.connect.assert_not_called()

    def test_stronger_ssl_is_preserved(self):
        for mode in ("verify-ca", "verify-full"):
            with patch.object(connection, "create_engine") as create:
                connection.create_db_engine(FAKE_URL + "?sslmode=" + mode)
            self.assertIn("sslmode=" + mode, create.call_args.args[0])


class WarehouseValidationTests(unittest.TestCase):
    def test_dimension_and_fact_parity_without_missing_date_imputation(self):
        harga, jisdor = sample_sources()
        original = harga.copy(deep=True)
        with patch.object(loader, "create_db_engine") as create:
            frames = loader.prepare_warehouse(harga, jisdor)
        create.assert_not_called()
        pd.testing.assert_frame_equal(original, harga)
        self.assertEqual({name: len(frame) for name, frame in frames.items()}, {
            "dim_waktu": 3, "dim_wilayah": 2, "fact_harga": 3, "fact_jisdor": 2,
        })
        self.assertEqual(frames["fact_harga"]["harga"].tolist(), [10000, 12000, 15000])
        self.assertEqual(frames["fact_harga"]["waktukey"].tolist(), [20240101, 20240103, 20240101])
        self.assertEqual(loader.warehouse_summary(frames)["imputed_rows"], 0)

    def test_invalid_data_rejected_before_engine_creation(self):
        mutations = [
            lambda h, j: (h.iloc[:0], j),
            lambda h, j: (h.assign(Harga=0), j),
            lambda h, j: (h.assign(Harga=-1), j),
            lambda h, j: (h.assign(Harga=1.5), j),
            lambda h, j: (h.assign(Harga=float("inf")), j),
            lambda h, j: (h.assign(Harga=2147483648), j),
            lambda h, j: (h.assign(Tanggal=None), j),
            lambda h, j: (h.assign(Tanggal=0), j),
            lambda h, j: (h.assign(Tanggal="not a date"), j),
            lambda h, j: (h.assign(Tanggal="2024-01-01 12:00:00"), j),
            lambda h, j: (h.assign(Kabupaten=" "), j),
            lambda h, j: (pd.concat([h, h.iloc[:1]]), j),
            lambda h, j: (h, pd.concat([j, j.iloc[:1]])),
            lambda h, j: (h, j.assign(Kurs=0)),
        ]
        for mutate in mutations:
            with self.subTest(mutate=mutate), patch.object(loader, "create_db_engine") as create:
                harga, jisdor = mutate(*sample_sources())
                with self.assertRaises(ValueError):
                    loader.load_warehouse(harga, jisdor, confirm_schema=connection.SCHEMA)
                create.assert_not_called()

    def test_no_write_without_exact_confirmation(self):
        for confirmation in (None, "", "public", "another_schema"):
            with self.subTest(confirmation=confirmation), patch.object(loader, "create_db_engine") as create:
                with self.assertRaises(ValueError):
                    loader.load_warehouse(*sample_sources(), confirm_schema=confirmation)
                create.assert_not_called()

    def test_schema_constraints_use_lowercase_qualified_postgresql_names(self):
        for table in loader.TABLES:
            ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
            self.assertIn("bawang_putih_dashboard." + table.name, ddl)
            self.assertEqual(table.name, table.name.lower())
            self.assertTrue(all(c.name == c.name.lower() for c in table.columns))
            self.assertNotIn("DROP", ddl.upper())
            self.assertNotIn("CASCADE", ddl.upper())
        self.assertEqual(len(loader.fact_harga.foreign_keys), 2)
        self.assertEqual(len(loader.fact_jisdor.foreign_keys), 1)
        self.assertEqual({c.name for c in loader.dim_waktu.primary_key}, {"waktukey"})

    def test_nonempty_target_is_refused_without_table_ddl_or_inserts(self):
        engine = MagicMock()
        db = engine.begin.return_value.__enter__.return_value
        db.execute.return_value.first.return_value = ("existing_table",)
        with patch.object(loader, "create_db_engine", return_value=engine), patch.object(loader.metadata, "create_all") as ddl, patch.object(pd.DataFrame, "to_sql") as insert:
            with self.assertRaisesRegex(ValueError, "not empty"):
                loader.load_warehouse(*sample_sources(), confirm_schema=connection.SCHEMA)
        ddl.assert_not_called()
        insert.assert_not_called()
        self.assertIs(engine.begin.return_value.__exit__.call_args.args[0], ValueError)
        engine.dispose.assert_called_once()
        statements = [str(call.args[0]) for call in db.execute.call_args_list]
        self.assertTrue(all("DROP" not in statement.upper() for statement in statements))

    def test_one_transaction_for_ddl_inserts_and_full_readback(self):
        harga, jisdor = sample_sources()
        frames = loader.prepare_warehouse(harga, jisdor)
        engine = MagicMock()
        db = engine.begin.return_value.__enter__.return_value
        db.execute.return_value.first.return_value = None
        with patch.object(loader, "create_db_engine", return_value=engine), patch.object(loader.metadata, "create_all") as ddl, patch.object(pd.DataFrame, "to_sql") as insert, patch.object(loader.pd, "read_sql", side_effect=list(frames.values())) as read:
            report = loader.load_warehouse(harga, jisdor, confirm_schema=connection.SCHEMA)
        engine.begin.assert_called_once()
        ddl.assert_called_once_with(db, checkfirst=False)
        self.assertEqual(insert.call_count, 4)
        for call in insert.call_args_list:
            self.assertIs(call.args[1], db)
            self.assertEqual(call.kwargs["schema"], connection.SCHEMA)
            self.assertEqual(call.kwargs["if_exists"], "append")
        for call in read.call_args_list:
            self.assertIs(call.args[1], db)
        self.assertTrue(report["transformed_extract_parity"])
        engine.dispose.assert_called_once()

    def test_readback_mismatch_rolls_back_all_work(self):
        frames = loader.prepare_warehouse(*sample_sources())
        engine = MagicMock()
        db = engine.begin.return_value.__enter__.return_value
        db.execute.return_value.first.return_value = None
        broken = [frame.copy() for frame in frames.values()]
        broken[2].loc[0, "harga"] = 99999
        with patch.object(loader, "create_db_engine", return_value=engine), patch.object(loader.metadata, "create_all"), patch.object(pd.DataFrame, "to_sql"), patch.object(loader.pd, "read_sql", side_effect=broken):
            with self.assertRaisesRegex(RuntimeError, "rolled back"):
                loader.load_warehouse(*sample_sources(), confirm_schema=connection.SCHEMA)
        self.assertIs(engine.begin.return_value.__exit__.call_args.args[0], AssertionError)
        engine.dispose.assert_called_once()


class FeatureTests(unittest.TestCase):
    def test_qualified_lowercase_query_preserves_feature_column_names(self):
        engine = MagicMock()
        db = engine.connect.return_value.__enter__.return_value
        observations = pd.DataFrame({"Kabupaten": ["Alpha", "Alpha"], "Harga": [10000, 12000]})
        with patch("analytics.features.pd.read_sql", return_value=observations) as read:
            features = build_features(engine)
        query, actual_connection = read.call_args.args
        self.assertIs(actual_connection, db)
        self.assertIn("bawang_putih_dashboard.fact_harga", str(query))
        self.assertIn('AS "Kabupaten"', str(query))
        self.assertIn('AS "Harga"', str(query))
        self.assertEqual(features.columns.tolist(), ["Kabupaten", "Mean_Harga", "Std_Harga", "N_Observasi"])
        self.assertEqual(features.iloc[0]["Mean_Harga"], 11000)
        self.assertEqual(features.iloc[0]["N_Observasi"], 2)
        self.assertAlmostEqual(features.iloc[0]["Std_Harga"], 1414.213562373095)


class CommandLineTests(unittest.TestCase):
    def run_with_sources(self, argv):
        harga, jisdor = sample_sources()
        output = io.StringIO()
        with patch.object(run_etl, "extract_harga", return_value="harga_raw"), patch.object(run_etl, "extract_jisdor", return_value="jisdor_raw"), patch.object(run_etl, "transform_harga", return_value=harga), patch.object(run_etl, "transform_jisdor", return_value=jisdor), patch.object(run_etl, "load") as load, patch.object(loader, "create_db_engine") as create, contextlib.redirect_stdout(output):
            status = run_etl.main(argv)
        return status, output.getvalue(), load, create

    def test_default_and_explicit_dry_run_never_resolve_or_connect_database(self):
        for argv in ([], ["--dry-run"]):
            with self.subTest(argv=argv), patch.object(connection, "get_database_url", side_effect=AssertionError("No config allowed")):
                status, output, load, create = self.run_with_sources(argv)
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output)["mode"], "dry-run")
            self.assertFalse(json.loads(output)["database_connected"])
            load.assert_not_called()
            create.assert_not_called()

    def test_apply_requires_schema_confirmation_before_extract(self):
        for argv in (["--apply"], ["--apply", "--confirm-schema", "public"], ["--dry-run", "--apply"]):
            with self.subTest(argv=argv), patch.object(run_etl, "extract_harga") as extract, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    run_etl.main(argv)
                self.assertEqual(raised.exception.code, 2)
            extract.assert_not_called()

    def test_apply_passes_confirmation_to_guarded_wrapper(self):
        status, output, load, create = self.run_with_sources(["--apply", "--confirm-schema", connection.SCHEMA])
        self.assertEqual(status, 0)
        self.assertEqual(load.call_args.kwargs, {"confirm_schema": connection.SCHEMA})
        create.assert_not_called()  # load is mocked: no server is used.


if __name__ == "__main__":
    unittest.main()
