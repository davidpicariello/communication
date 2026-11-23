from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import data, graph


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name: str, content: str) -> Path:
        path = self.directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def line_spec(self, **changes):
        spec = {
            "version": 1,
            "type": "line",
            "title": "Revenue",
            "description": "Monthly revenue",
            "theme": "light",
            "size": "standard",
            "columns": {"x": "Date", "y": "Amount"},
            "duplicate_policy": "sum",
        }
        spec.update(changes)
        return spec

    def test_all_supported_formats_read_equivalent_records(self):
        paths = [
            self.write("data.csv", "Date,Amount\n2026-01-01,10\n2026-02-01,12\n"),
            self.write("data.tsv", "Date\tAmount\n2026-01-01\t10\n2026-02-01\t12\n"),
            self.write("data.json", '[{"Date":"2026-01-01","Amount":10},{"Date":"2026-02-01","Amount":12}]'),
            self.write("data.jsonl", '{"Date":"2026-01-01","Amount":10}\n{"Date":"2026-02-01","Amount":12}\n'),
        ]
        expected = [{"Date": "2026-01-01", "Amount": "10"}, {"Date": "2026-02-01", "Amount": "12"}]
        for path in paths:
            with self.subTest(path=path.name):
                records = list(data.iter_records(path, 10_000))
                self.assertEqual(records, expected if path.suffix in {".csv", ".tsv"} else [{"Date": "2026-01-01", "Amount": 10}, {"Date": "2026-02-01", "Amount": 12}])

    def test_json_array_is_incremental_flat_and_requires_valid_commas(self):
        path = self.write("large.json", '[{"a":1}, {"a":2}]')
        self.assertEqual(len(list(data.iter_records(path, 1000))), 2)
        invalid = self.write("bad.json", '[{"a":1} {"a":2}]')
        with self.assertRaisesRegex(ValueError, "comma"):
            list(data.iter_records(invalid, 1000))
        nested = self.write("nested.json", '[{"a":{"b":1}}]')
        with self.assertRaisesRegex(ValueError, "nested"):
            list(data.iter_records(nested, 1000))

    def test_rejects_duplicate_headers_keys_inconsistent_rows_and_empty_files(self):
        cases = [
            ("duplicate.csv", "x,x\n1,2\n", "unique"),
            ("ragged.csv", "x,y\n1\n", "expected 2"),
            ("duplicate.jsonl", '{"x":1,"x":2}\n', "Duplicate JSON object key"),
            ("inconsistent.jsonl", '{"x":1}\n{"y":2}\n', "inconsistent fields"),
            ("empty.csv", "x,y\n", "at least one data record"),
        ]
        for filename, text, error in cases:
            with self.subTest(filename=filename):
                with self.assertRaisesRegex(ValueError, error):
                    list(data.iter_records(self.write(filename, text), 10_000))

    def test_rejects_unsupported_encoding_format_and_size(self):
        with self.assertRaisesRegex(ValueError, "Unsupported input format"):
            data.check_file(self.write("data.xlsx", "not supported"), 1000)
        with self.assertRaisesRegex(ValueError, "limit"):
            data.check_file(self.write("too-big.csv", "x\n12345\n"), 2)
        path = self.directory / "invalid.csv"
        path.write_bytes(b"x\n\xff\n")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            list(data.iter_records(path, 1000))

    def test_json_array_duplicate_keys_are_rejected(self):
        path = self.write("duplicate.json", '[{"x":1,"x":2}]')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON object key"):
            list(data.iter_records(path, 1000))

    def test_inspection_is_compact_and_infers_roles(self):
        path = self.write("inspect.csv", "Date,Name,Value\n2026-01-01,A,10\n2026-02-01,B,\n")
        report = graph.inspect(path)
        self.assertEqual(report["row_count"], 2)
        by_name = {column["name"]: column for column in report["columns"]}
        self.assertEqual(by_name["Date"]["inferred_type"], "date")
        self.assertEqual(by_name["Name"]["candidate_roles"], ["category", "grouping"])
        self.assertEqual(by_name["Value"]["missing_count"], 1)
        self.assertEqual(by_name["Date"]["duplicate_count"], 0)
        self.assertNotIn("2026-01-01", json.dumps(report))

    def test_inspection_reports_mixed_numeric_values_as_invalid(self):
        path = self.write("mixed.csv", "Amount\n10\nnot-number\n")
        profile = graph.inspect(path)["columns"][0]
        self.assertEqual(profile["inferred_type"], "category")
        self.assertEqual(profile["invalid_numeric_count"], 1)

    def test_date_sorting_aggregation_and_accessible_line_output(self):
        path = self.write("line.csv", "Date,Amount\n2026-03-01,4\n2026-01-01,1\n2026-01-01,2\n")
        original = path.read_bytes()
        html = graph.build(path, self.line_spec())
        self.assertEqual(path.read_bytes(), original)
        self.assertIn('<script type="application/json" id="graph-source">', html)
        self.assertIn('role="group"', html)
        self.assertIn('role="button"', html)
        self.assertEqual(html.count('tabindex="0"'), 1)
        self.assertIn("Monthly revenue", html)
        self.assertIn("2026-01-01: 3", html)
        self.assertLess(html.index("2026-01-01</td>"), html.index("2026-03-01</td>"))
        self.assertIn("aria-live=\"polite\"", html)
        self.assertIn("ArrowRight", html)
        self.assertNotIn("line.csv", html)
        self.assertNotIn("2026-03-01,4", html)

    def test_duplicate_line_values_rejected_without_explicit_aggregation(self):
        path = self.write("dupes.csv", "Date,Amount\n2026-01-01,1\n2026-01-01,2\n")
        with self.assertRaisesRegex(ValueError, "Duplicate x-axis"):
            graph.build(path, self.line_spec(duplicate_policy="reject"))
        html = graph.build(path, self.line_spec(duplicate_policy="average"))
        self.assertIn("1.5", html)

    def test_duplicate_value_diagnostics_do_not_echo_sensitive_values(self):
        secret = "account-PRIVATE-824"
        path = self.write("private.csv", f"Group,Value\n{secret},1\n{secret},2\n")
        spec = {"type": "bar", "title": "Private", "columns": {"category": "Group", "value": "Value"}}
        with self.assertRaisesRegex(ValueError, "Duplicate bar category values") as raised:
            graph.build(path, spec)
        self.assertNotIn(secret, str(raised.exception))

    def test_line_limits_do_not_silently_sample(self):
        path = self.write("line.csv", "Date,Amount\n2026-01-01,1\n2026-01-02,2\n")
        config = copy.deepcopy(graph.load_config("line"))
        config["display"]["max_points"] = 1
        with mock.patch.object(graph, "load_config", return_value=config):
            with self.assertRaisesRegex(ValueError, "never silently sampled"):
                graph.build(path, self.line_spec(duplicate_policy="reject"))

    def test_embedded_limits_may_be_reduced_but_not_increased(self):
        path = self.write("line.csv", "Date,Amount\n2026-01-01,1\n2026-01-02,2\n")
        spec = self.line_spec(duplicate_policy="reject", limits={"max_points": 1})
        with self.assertRaisesRegex(ValueError, "limit is 1"):
            graph.build(path, spec)
        with self.assertRaisesRegex(ValueError, "no greater than its YAML default"):
            graph.validate_spec(self.line_spec(limits={"max_points": 1001}))

    def test_invalid_iso_dates_and_nonfinite_selected_numbers_fail(self):
        invalid_dates = self.write("invalid-date.csv", "Date,Amount\n01/02/2026,5\n")
        with self.assertRaisesRegex(ValueError, "ISO dates"):
            graph.build(invalid_dates, self.line_spec(duplicate_policy="reject"))
        nonfinite = self.write("infinite.csv", "Date,Amount\n2026-01-01,Infinity\n")
        with self.assertRaisesRegex(ValueError, "finite numeric"):
            graph.build(nonfinite, self.line_spec(duplicate_policy="reject"))

    def test_missing_selected_columns_are_reported(self):
        path = self.write("missing-column.csv", "Date,Amount\n2026-01-01,5\n")
        with self.assertRaisesRegex(ValueError, "missing column.*Unknown"):
            graph.build(path, self.line_spec(columns={"x": "Date", "y": "Unknown"}))

    def test_line_single_point_and_timezone_dates_render(self):
        path = self.write("time.csv", "Date,Amount\n2026-01-01T00:00:00+02:00,5\n")
        html = graph.build(path, self.line_spec())
        self.assertIn("2025-12-31 22:00", html)
        self.assertEqual(html.count('class="graph-point"'), 1)

    def test_timestamp_precision_and_selected_x_axis_title_are_preserved(self):
        path = self.write("timestamps.csv", "Timestamp,Value\n2026-01-01T00:00:01.125,5\n2026-01-01T00:00:02.250,6\n")
        spec = self.line_spec(columns={"x": "Timestamp", "y": "Value"}, duplicate_policy="reject")
        html = graph.build(path, spec)
        self.assertIn(">Timestamp</text>", html)
        self.assertIn("2026-01-01 00:00:01.125000", html)
        self.assertIn("2026-01-01 00:00:02.250000", html)

    def test_constant_line_values_have_a_nonzero_plot_range(self):
        path = self.write("constant.csv", "Date,Amount\n2026-01-01,5\n2026-01-02,5\n")
        html = graph.build(path, self.line_spec(duplicate_policy="reject"))
        self.assertIn('class="graph-line"', html)
        self.assertIn(">5</td>", html)

    def test_line_binning_requires_explicit_aggregation_and_reduces_points(self):
        path = self.write("line.csv", "Date,Amount\n2026-01-01,1\n2026-01-02,2\n2026-02-01,4\n")
        with self.assertRaisesRegex(ValueError, "choose duplicate_policy"):
            graph.validate_spec(self.line_spec(binning={"interval": "month"}, duplicate_policy="reject"))
        html = graph.build(path, self.line_spec(binning={"interval": "month"}, duplicate_policy="sum"))
        self.assertIn("Values are aggregated into month bins", html)

    def test_bar_other_uses_selected_aggregation_and_is_approved(self):
        path = self.write("bar.csv", "Group,Value\nA,100\nA,300\nB,10\nC,0\n")
        spec = {"version": 1, "type": "bar", "title": "Grouped", "theme": "dark", "size": "standard", "columns": {"category": "Group", "value": "Value"}, "duplicate_policy": "average", "top_n": 1, "include_other": True, "other_approved": True}
        html = graph.build(path, spec)
        self.assertIn("Other", html)
        self.assertIn("5", html)
        with self.assertRaisesRegex(ValueError, "explicit other_approved"):
            graph.validate_spec({**spec, "other_approved": False})

    def test_bar_other_requires_explicit_sum_or_average(self):
        spec = {"type": "bar", "title": "Other", "columns": {"category": "Group", "value": "Value"}, "top_n": 1, "include_other": True, "other_approved": True}
        with self.assertRaisesRegex(ValueError, "choose duplicate_policy sum or average"):
            graph.validate_spec(spec)

    def test_bar_duplicate_categories_require_policy_and_limits_are_checked(self):
        path = self.write("bar.csv", "Group,Value\nA,2\nA,3\n")
        spec = {"type": "bar", "title": "Grouped", "columns": {"category": "Group", "value": "Value"}}
        with self.assertRaisesRegex(ValueError, "Duplicate bar category"):
            graph.build(path, spec)
        html = graph.build(path, {**spec, "duplicate_policy": "sum"})
        self.assertIn("5", html)

    def test_bar_handles_negative_zero_and_long_category_labels(self):
        label = "A very long category label that remains available in the table"
        path = self.write("negative.csv", f"Group,Value\n{label},-5\nZero,0\n")
        spec = {"type": "bar", "title": "Balance", "columns": {"category": "Group", "value": "Value"}}
        html = graph.build(path, spec)
        self.assertIn("-5", html)
        self.assertIn(label, html)
        self.assertIn(">Group</text>", html)
        self.assertIn("Zero", html)

    def test_category_limit_requires_explicit_top_n_and_counts_other(self):
        path = self.write("categories.csv", "Group,Value\nA,9\nB,5\nOther,1\nC,0\n")
        config = copy.deepcopy(graph.load_config("bar"))
        config["display"]["max_categories"] = 2
        with mock.patch.object(graph, "load_config", return_value=config):
            base = {"type": "bar", "title": "Categories", "columns": {"category": "Group", "value": "Value"}, "duplicate_policy": "sum"}
            with self.assertRaisesRegex(ValueError, "Choose an approved top_n/Other"):
                graph.build(path, base)
            approved = {**base, "top_n": 1, "include_other": True, "other_approved": True}
            html = graph.build(path, approved)
            self.assertIn("Other (2)", html)
            self.assertIn("Showing 2 category/categories", html)

    def test_summary_group_cap_is_enforced(self):
        path = self.write("groups.csv", "Group,Value\nA,1\nB,2\n")
        config = copy.deepcopy(graph.load_config("summary"))
        config["display"]["max_groups"] = 1
        spec = {"type": "summary", "title": "Groups", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Value", "operation": "sum"}]}
        with mock.patch.object(graph, "load_config", return_value=config):
            with self.assertRaisesRegex(ValueError, "distinct-group processing cap"):
                graph.build(path, spec)

    def test_summary_other_row_counts_toward_display_limit(self):
        path = self.write("summary-limited.csv", "Group,Value\nA,3\nB,2\nC,1\n")
        config = copy.deepcopy(graph.load_config("summary"))
        config["display"]["max_rows"] = 2
        spec = {"type": "summary", "title": "Limited", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Value", "operation": "sum"}], "top_n": 1, "include_other": True, "other_approved": True}
        with mock.patch.object(graph, "load_config", return_value=config):
            html = graph.build(path, spec)
        self.assertIn("Showing 2 group(s)", html)
        self.assertIn("Other", html)

    def test_summary_metrics_missing_values_headlines_and_other_weighting(self):
        path = self.write("summary.csv", "Group,Amount\nA,100\nA,300\nB,10\nC,0\nD,\n")
        spec = {
            "type": "summary", "title": "Summary", "columns": {"group_by": ["Group"]},
            "metrics": [
                {"column": "Amount", "operation": "sum", "label": "Total"},
                {"column": "Amount", "operation": "average", "label": "Average"},
                {"column": "Amount", "operation": "count", "label": "Values"},
                {"column": "*", "operation": "count", "label": "Rows"},
                {"column": "Amount", "operation": "minimum", "label": "Min"},
                {"column": "Amount", "operation": "maximum", "label": "Max"},
            ],
            "headline_metrics": [{"column": "Amount", "operation": "sum", "label": "All total"}],
            "top_n": 1, "include_other": True, "other_approved": True,
        }
        html = graph.build(path, spec)
        self.assertIn("Other", html)
        self.assertIn(">5</td>", html)  # The missing Amount is excluded from the average.
        self.assertIn("410", html)

    def test_summary_all_missing_numeric_group_uses_blank_not_zero(self):
        path = self.write("missing.csv", "Group,Amount\nA,\nA,\n")
        spec = {"type": "summary", "title": "Summary", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Amount", "operation": "sum"}, {"column": "Amount", "operation": "count"}]}
        html = graph.build(path, spec)
        self.assertIn("&lt;blank&gt;", html)
        self.assertIn(">0</td>", html)

    def test_minimum_metric_does_not_overflow_an_unused_sum(self):
        path = self.write("large-values.csv", "Group,Value\nA,1e308\nA,1e308\n")
        spec = {"type": "summary", "title": "Minimum", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Value", "operation": "minimum"}]}
        html = graph.build(path, spec)
        self.assertIn("1e+308", html)

    def test_literal_na_is_text_and_empty_group_is_blank(self):
        path = self.write("missing-groups.csv", "Group,Amount\nNA,5\n,4\n")
        spec = {"type": "summary", "title": "Missing groups", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Amount", "operation": "sum"}]}
        html = graph.build(path, spec)
        self.assertIn(">NA</td>", html)
        self.assertIn("&lt;blank&gt;", html)

    def test_literal_blank_label_does_not_merge_with_missing_group(self):
        path = self.write("blank-label.csv", "Group,Amount\n<blank>,2\n,1\n")
        spec = {"type": "summary", "title": "Blank labels", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Amount", "operation": "sum"}]}
        html = graph.build(path, spec)
        self.assertIn("&lt;blank&gt; (literal)", html)
        self.assertIn("&lt;blank&gt;</td>", html)
        self.assertEqual(html.count("<tr><td>"), 2)

    def test_filters_are_type_aware_and_unknown_columns_fail(self):
        path = self.write("filtered.csv", "Group,Value\nA,10\nB,20\nC,30\n")
        spec = {"type": "summary", "title": "Filtered", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Value", "operation": "sum"}], "filters": [{"column": "Value", "op": "gte", "value": 20}]}
        html = graph.build(path, spec)
        self.assertNotIn(">A</td>", html)
        self.assertIn(">B</td>", html)
        with self.assertRaisesRegex(ValueError, "missing column"):
            graph.build(path, {**spec, "filters": [{"column": "Nope", "op": "eq", "value": "x"}]})
        mixed = self.write("mixed-filter.csv", "Group,Value\nA,25\nB,not-a-number\n")
        with self.assertRaisesRegex(ValueError, "requires finite numeric values"):
            graph.build(mixed, {**spec, "filters": [{"column": "Value", "op": "gt", "value": 20}]})

    def test_markup_and_script_strings_are_escaped_everywhere(self):
        path = self.write("evil.csv", "Group,Value\n</script><img src=x onerror=alert(1)>,10\n")
        spec = {"type": "bar", "title": "</script><script>alert(1)</script>", "columns": {"category": "Group", "value": "Value"}, "duplicate_policy": "sum"}
        html = graph.build(path, spec)
        self.assertNotIn("</script><script>alert", html)
        self.assertIn("\\u003c/script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn('<img src=x', html)

    def test_spec_round_trip_rejects_version_and_unknown_options(self):
        path = self.write("line.csv", "Date,Amount\n2026-01-01,2\n")
        html = graph.build(path, self.line_spec())
        html_path = self.write("graph.html", html)
        recovered = graph.extract_spec(html_path)
        self.assertEqual(recovered, graph.validate_spec(self.line_spec()))
        replacement = self.write("replacement.csv", "Date,Amount\n2026-02-01,9\n")
        self.assertIn("2026-02-01: 9", graph.build(replacement, recovered))
        with self.assertRaisesRegex(ValueError, "version"):
            graph.validate_spec(self.line_spec(version=9))
        with self.assertRaisesRegex(ValueError, "Unknown"):
            graph.validate_spec(self.line_spec(unrecognized=True))

    def test_html_is_self_contained_and_uses_shared_themes(self):
        path = self.write("bar.csv", "Group,Value\nA,1\n")
        html = graph.build(path, {"type": "bar", "title": "Bar", "columns": {"category": "Group", "value": "Value"}})
        self.assertIn("--background: #f4f6fa", html)
        self.assertIn("--graph-max-width: 800px", html)
        self.assertNotRegex(html, r"(?:src|href)=['\"]https?://")
        self.assertNotIn(str(path), html)
        self.assertIn("pointer-events: none", html)
        self.assertIn("function setTabStop", html)
        self.assertIn("event.key === 'Escape') hide()", html)

    def test_every_graph_theme_and_size_combination_renders(self):
        line_data = self.write("line.csv", "Date,Value\n2026-01-01,1\n2026-02-01,2\n")
        bar_data = self.write("bar.csv", "Group,Value\nA,1\nB,2\n")
        summary_data = self.write("summary.csv", "Group,Value\nA,1\nB,2\n")
        examples = [
            (line_data, self.line_spec(duplicate_policy="reject", columns={"x": "Date", "y": "Value"})),
            (bar_data, {"type": "bar", "title": "Bar", "columns": {"category": "Group", "value": "Value"}}),
            (summary_data, {"type": "summary", "title": "Summary", "columns": {"group_by": ["Group"]}, "metrics": [{"column": "Value", "operation": "sum"}]}),
        ]
        for theme in ("light", "dark"):
            for size in ("standard", "wide"):
                for data_path, source in examples:
                    with self.subTest(theme=theme, size=size, type=source["type"]):
                        html = graph.build(data_path, {**source, "theme": theme, "size": size})
                        self.assertIn(f'body data-theme="{theme}" data-size="{size}"', html)
                        self.assertIn("--font-family:", html)
                        expected_width = 800 if size == "standard" else 1200
                        self.assertIn(f"--graph-max-width: {expected_width}px", html)

    def test_multiple_series_is_rejected_as_unsupported(self):
        with self.assertRaisesRegex(ValueError, "Unknown graph specification option"):
            graph.validate_spec(self.line_spec(series=[{"column": "Other"}]))

    def test_extreme_finite_values_fail_cleanly_instead_of_emitting_nonfinite_svg(self):
        line = self.write("wide-line.csv", "Date,Value\n2026-01-01,-8e307\n2026-01-02,8e307\n")
        line_html = graph.build(line, self.line_spec(columns={"x": "Date", "y": "Value"}, duplicate_policy="reject"))
        self.assertNotRegex(line_html, r'(?:x|y)="(?:nan|inf|-inf)"')
        bar = self.write("wide-bar.csv", "Group,Value\nA,-8e307\nB,8e307\n")
        with self.assertRaisesRegex(ValueError, "axis scale cannot be represented safely"):
            graph.build(bar, {"type": "bar", "title": "Range", "columns": {"category": "Group", "value": "Value"}})

    def test_configs_are_safe_yaml_and_display_limits_are_loaded(self):
        self.assertEqual(graph.load_config("line")["input"]["max_bytes"], 100000000)
        with tempfile.TemporaryDirectory() as directory:
            config_dir = Path(directory)
            (config_dir / "line.yaml").write_text("!!python/object/apply:os.system ['echo unsafe']", encoding="utf-8")
            with mock.patch.object(graph, "CONFIG_DIR", config_dir):
                with self.assertRaises(ValueError):
                    graph.load_config("line")

    def test_atomic_write_refuses_overwrite_without_force(self):
        output = self.directory / "output.html"
        output.write_text("original", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already exists"):
            graph.atomic_write(output, "replacement")
        self.assertEqual(output.read_text(encoding="utf-8"), "original")
        graph.atomic_write(output, "replacement", force=True)
        self.assertEqual(output.read_text(encoding="utf-8"), "replacement")


if __name__ == "__main__":
    unittest.main()
