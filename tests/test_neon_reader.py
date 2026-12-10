"""Offline reader contract tests: stdlib/AST/mocks only, no secrets or DB access."""

from __future__ import annotations

import ast
from pathlib import Path
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "dashboard" / "data.py"
PAGES_PATH = ROOT / "dashboard" / "pages_dashboard.py"


def reader_functions(*names: str, path: Path = DATA_PATH) -> dict:
    """Run actual selected function bodies without importing app dependencies."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if len(functions) != len(names):
        raise AssertionError("Requested function missing from source")
    for function in functions:
        function.decorator_list = []
    module = ast.Module(
        body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), *functions],
        type_ignores=[],
    )
    namespace = {"pd": Mock(), "st": Mock(), "text": lambda query: query}
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), namespace)
    return namespace


class NeonReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ns = reader_functions(
            "load_harga_from_warehouse", "load_jisdor_from_warehouse", "load_all_data"
        )
        self.ns["get_database_url"] = Mock(return_value="postgresql://placeholder.invalid/dashboard")
        self.ns["create_db_engine"] = Mock()
        self.ns["_normalise_dates"] = Mock(side_effect=lambda data: data)

    def mock_fact_loaders(self, *, harga_empty=False, jisdor_empty=False) -> None:
        self.harga = SimpleNamespace(empty=harga_empty)
        self.jisdor = SimpleNamespace(empty=jisdor_empty)
        self.ns["load_harga_from_warehouse"] = Mock(return_value=self.harga)
        self.ns["load_jisdor_from_warehouse"] = Mock(return_value=self.jisdor)
        self.ns["load_harga_from_excel"] = Mock(side_effect=AssertionError("No runtime Excel"))
        self.ns["load_jisdor_from_excel"] = Mock(side_effect=AssertionError("No runtime Excel"))

    def assert_no_excel(self) -> None:
        self.ns["load_harga_from_excel"].assert_not_called()
        self.ns["load_jisdor_from_excel"].assert_not_called()

    def test_source_label_and_both_fact_frames(self) -> None:
        self.mock_fact_loaders()
        result = self.ns["load_all_data"]()
        self.assertEqual(result, (self.harga, self.jisdor, "PostgreSQL Neon warehouse"))
        url = self.ns["get_database_url"].return_value
        self.ns["load_harga_from_warehouse"].assert_called_once_with(url)
        self.ns["load_jisdor_from_warehouse"].assert_called_once_with(url)
        self.assert_no_excel()

    def test_either_empty_fact_fails_without_fallback(self) -> None:
        for harga_empty, jisdor_empty in [(True, False), (False, True), (True, True)]:
            with self.subTest(harga_empty=harga_empty, jisdor_empty=jisdor_empty):
                self.mock_fact_loaders(harga_empty=harga_empty, jisdor_empty=jisdor_empty)
                with self.assertRaisesRegex(RuntimeError, "PostgreSQL Neon"):
                    self.ns["load_all_data"]()
                self.assert_no_excel()

    def test_configuration_error_is_sanitized(self) -> None:
        self.mock_fact_loaders()
        self.ns["get_database_url"].side_effect = ValueError("PRIVATE_CONFIG_CREDENTIAL")
        self.assert_sanitized_error("PRIVATE_CONFIG_CREDENTIAL")
        self.ns["load_harga_from_warehouse"].assert_not_called()
        self.assert_no_excel()

    def assert_sanitized_error(self, secret: str) -> None:
        try:
            self.ns["load_all_data"]()
        except RuntimeError as error:
            self.assertNotIn(secret, str(error))
            self.assertNotIn(secret, "".join(traceback.format_exception(error)))
            self.assertIsNone(error.__cause__)
            self.assertTrue(error.__suppress_context__)
        else:
            self.fail("Expected sanitized runtime failure")

    def test_failure_in_either_reader_is_sanitized(self) -> None:
        for name in ["load_harga_from_warehouse", "load_jisdor_from_warehouse"]:
            with self.subTest(reader=name):
                self.mock_fact_loaders()
                self.ns[name].side_effect = RuntimeError("postgresql://PRIVATE_PASSWORD@private.invalid/db")
                self.assert_sanitized_error("PRIVATE_PASSWORD")
                self.assert_no_excel()

    def test_active_url_is_resolved_on_every_call(self) -> None:
        self.mock_fact_loaders()
        urls = ["postgresql://first.invalid/db", "postgresql://second.invalid/db"]
        self.ns["get_database_url"].side_effect = urls
        self.ns["load_all_data"]()
        self.ns["load_all_data"]()
        for name in ["load_harga_from_warehouse", "load_jisdor_from_warehouse"]:
            self.assertEqual([call.args[0] for call in self.ns[name].call_args_list], urls)

    def configure_engine(self) -> Mock:
        engine = Mock()
        connection = Mock()
        engine.connect.return_value = Mock(
            __enter__=Mock(return_value=connection), __exit__=Mock(return_value=False)
        )
        self.ns["create_db_engine"].return_value = engine
        return engine

    def test_queries_are_read_only_lowercase_with_dashboard_aliases(self) -> None:
        for name, tables, aliases in [
            ("load_harga_from_warehouse", ["fact_harga", "dim_waktu", "dim_wilayah"],
             ["Tanggal", "Tahun", "Bulan", "NamaBulan", "Kabupaten", "Harga"]),
            ("load_jisdor_from_warehouse", ["fact_jisdor", "dim_waktu"],
             ["Tanggal", "Tahun", "Bulan", "NamaBulan", "Kurs"]),
        ]:
            with self.subTest(reader=name):
                engine = self.configure_engine()
                self.ns["pd"].read_sql.reset_mock()
                result = self.ns[name]("postgresql://placeholder.invalid/db")
                query = self.ns["pd"].read_sql.call_args.args[0]
                self.assertTrue(query.lstrip().startswith("SELECT"))
                for table in tables:
                    self.assertIn(table, query)
                for alias in aliases:
                    self.assertIn(f'AS "{alias}"', query)
                self.assertIn("d.waktukey", query)
                self.assertNotIn("WaktuKey", query)
                self.assertIs(result, self.ns["pd"].read_sql.return_value)
                engine.dispose.assert_called_once_with()

    def test_engines_are_disposed_on_read_failure(self) -> None:
        for name in ["load_harga_from_warehouse", "load_jisdor_from_warehouse"]:
            with self.subTest(reader=name):
                engine = self.configure_engine()
                self.ns["pd"].read_sql.side_effect = OSError("Simulated failure")
                with self.assertRaises(OSError):
                    self.ns[name]()
                engine.dispose.assert_called_once_with()

    def test_connection_import_and_lazy_configuration_contract(self) -> None:
        tree = ast.parse(DATA_PATH.read_text(encoding="utf-8-sig"))
        imports = [node for node in tree.body if isinstance(node, ast.ImportFrom)]
        self.assertFalse(any(node.module == "warehouse.loader" for node in imports))
        imported = {
            name.name for node in imports if node.module == "warehouse.connection" for name in node.names
        }
        self.assertEqual(imported, {"create_db_engine", "get_database_url"})
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.endswith("_from_warehouse"):
                self.assertIsNone(ast.literal_eval(node.args.defaults[0]))
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                self.assertFalse(any(
                    isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
                    and child.func.id in {"get_database_url", "create_db_engine"}
                    for child in ast.walk(node)
                ))
        load_all = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "load_all_data")
        self.assertEqual(load_all.decorator_list, [], "Resolve current URL before fact-level caches")

    def test_header_does_not_mislabel_neon_as_excel(self) -> None:
        namespace = reader_functions("render_header", path=PAGES_PATH)
        namespace["render_header"](2025, "PostgreSQL Neon warehouse", "Semua bulan")
        html = namespace["st"].markdown.call_args.args[0]
        self.assertIn("SIHATI · PostgreSQL Neon warehouse", html)
        self.assertNotIn("Excel fallback", html)
        self.assertNotIn("MySQL", html)


if __name__ == "__main__":
    unittest.main()
