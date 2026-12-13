import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import remove_page


class RemovePageTests(unittest.TestCase):
    def example_source(self):
        return {
            "title": "Sample deck",
            "brand": "default",
            "slides": [
                {"layout": "title", "values": {"title": "First"}},
                {
                    "layout": "section",
                    "values": {"title": "Remove this page"},
                },
                {"layout": "section", "values": {"title": "Last"}},
            ],
        }

    def test_without_page_removes_the_requested_one_based_page(self):
        source = self.example_source()

        updated = remove_page.without_page(source, 2)

        self.assertEqual(
            [slide["values"]["title"] for slide in updated["slides"]],
            ["First", "Last"],
        )
        self.assertEqual(len(source["slides"]), 3)

    def test_without_page_rejects_invalid_inputs(self):
        cases = [
            ([], 1, "must be an object"),
            ({"slides": "not a list"}, 1, "must be an array"),
            ({"slides": [{}]}, 2, "out of range"),
            ({"slides": [{}]}, 1, "only page"),
        ]
        for source, page_number, message in cases:
            with self.subTest(source=source, page_number=page_number):
                with self.assertRaisesRegex(ValueError, message):
                    remove_page.without_page(source, page_number)

    def test_cli_updates_json_and_regenerates_html(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "deck.json"
            source_path.write_text(json.dumps(self.example_source()), encoding="utf-8")

            with mock.patch("sys.argv", ["remove_page.py", str(source_path), "2"]):
                self.assertEqual(remove_page.main(), 0)

            updated = json.loads(source_path.read_text(encoding="utf-8"))
            self.assertEqual(
                [slide["values"]["title"] for slide in updated["slides"]],
                ["First", "Last"],
            )
            html_path = source_path.with_suffix(".html")
            html = html_path.read_text(encoding="utf-8")
            embedded = html.split(
                '<script type="application/json" id="presentation-source">', 1
            )[1].split("</script>", 1)[0]
            self.assertEqual(len(json.loads(embedded)["slides"]), 2)

    def test_cli_leaves_json_unchanged_when_page_is_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "deck.json"
            original = json.dumps(self.example_source())
            source_path.write_text(original, encoding="utf-8")

            with mock.patch("sys.argv", ["remove_page.py", str(source_path), "99"]):
                self.assertEqual(remove_page.main(), 1)

            self.assertEqual(source_path.read_text(encoding="utf-8"), original)
            self.assertFalse(source_path.with_suffix(".html").exists())


if __name__ == "__main__":
    unittest.main()
