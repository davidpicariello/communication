import base64
import json
import re
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import create as builder
from scripts.field_types import FieldType, register_field_type


class BuilderTests(unittest.TestCase):
    def example_source(self):
        return {
            "title": "Sample deck",
            "theme": "light",
            "size": "widescreen",
            "brand": "default",
            "slides": [
                {
                    "layout": "title",
                    "values": {"title": "Hello", "subtitle": "A sample", "presenter": ""},
                },
                {
                    "layout": "comparison",
                    "values": {
                        "title": "Compare",
                        "left_heading": "One",
                        "left_bullets": ["First", "Second"],
                        "right_heading": "Two",
                        "right_bullets": ["Third", "Fourth"],
                    },
                },
            ],
        }

    def test_all_templates_have_metadata_and_render(self):
        templates = builder.templates()
        self.assertEqual(len(templates), 10)
        self.assertTrue({"agenda", "timeline", "statistic"}.issubset({item["id"] for item in templates}))
        for template in templates:
            values = {}
            for field in template["fields"]:
                field_type = field.get("type")
                values[field["name"]] = ["First", "Second"] if field_type == "bullets" else "" if field_type == "image" else "Example"
            self.assertNotIn("{{", builder.render_slide(template, values))

    def test_template_index_and_template_files_stay_in_sync(self):
        index_path = ROOT / "templates" / "index.yaml"
        index = yaml.safe_load(index_path.read_text(encoding="utf-8"))
        indexed_ids = index["templates"]
        template_ids = {
            path.stem
            for path in (ROOT / "templates").glob("*.yaml")
            if path.name != index_path.name
        }
        templates = builder.templates()
        self.assertEqual(set(indexed_ids), template_ids)
        self.assertEqual([template["id"] for template in templates], indexed_ids)
        self.assertTrue(all("data-slide-label" in template["body"] for template in templates))

        runtime = builder.browser_runtime()
        self.assertIn('slide.querySelector("[data-slide-label]")', runtime)
        self.assertNotIn(".statistic-value", runtime)

    def test_template_loader_reports_both_directions_of_index_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            template_dir = Path(directory)
            template = "name: Layout\ndescription: A layout.\nfields: []\nbody: '<div></div>'\n"
            (template_dir / "actual.yaml").write_text(template, encoding="utf-8")
            (template_dir / "unlisted.yaml").write_text(template, encoding="utf-8")
            (template_dir / "index.yaml").write_text(
                "templates:\n  - actual\n  - missing\n",
                encoding="utf-8",
            )

            with mock.patch.object(builder, "TEMPLATE_DIR", template_dir):
                with self.assertRaisesRegex(
                    ValueError,
                    "index entries without template files: missing; "
                    "template files missing from index: unlisted",
                ):
                    builder.templates()

    def test_theme_and_size_names_come_from_stylesheets(self):
        self.assertEqual(builder.THEMES, {path.stem for path in (builder.STYLE_DIR / "themes").glob("*.css")})
        self.assertEqual(builder.SIZES, {path.stem for path in (builder.STYLE_DIR / "sizes").glob("*.css")})
        self.assertEqual(builder.BRANDS, {path.stem for path in (builder.STYLE_DIR / "brands").glob("*.css")})
        self.assertEqual(
            builder.BACKGROUND_PATTERNS,
            {"none"} | {path.stem for path in (builder.STYLE_DIR / "patterns").glob("*.css")},
        )
        self.assertIn("default", builder.BRANDS)

    def test_slide_theme_inherits_and_overrides_presentation_theme(self):
        source = self.example_source()
        source["theme"] = "light"
        source["slides"][1]["theme"] = "dark"

        normalized = builder.validate_source(source)
        self.assertNotIn("theme", normalized["slides"][0])
        self.assertEqual(normalized["slides"][1]["theme"], "dark")

        deck = builder.render_source(source)
        self.assertIn('<body data-theme="light" data-brand="default">', deck)
        self.assertIn('class="slide layout-title" data-theme="light"', deck)
        self.assertIn('class="slide layout-comparison" data-theme="dark"', deck)
        self.assertIn('.slide[data-theme="light"]', deck)
        self.assertIn('.slide[data-theme="dark"]', deck)

        source["slides"][1]["theme"] = "sepia"
        with self.assertRaisesRegex(ValueError, "Slide 2 'theme' must be one of"):
            builder.validate_source(source)

    def test_all_template_fields_have_examples(self):
        for template in builder.templates():
            for field in template["fields"]:
                with self.subTest(template=template["id"], field=field["name"]):
                    self.assertTrue(field.get("example"))
                    if field.get("type") == "bullets":
                        self.assertIn("max_items", field)
                        self.assertIn("max_item_chars", field)
                        example = field["example"]
                        self.assertIsInstance(example, list)
                        self.assertTrue(all(isinstance(item, str) for item in example))
                    elif field.get("type") == "image":
                        self.assertIn("max_chars", field)
                        self.assertTrue((REPOSITORY_ROOT / field["example"]).is_file())
                    else:
                        self.assertIn("max_chars", field)

        timeline = next(item for item in builder.templates() if item["id"] == "timeline")
        milestones = next(field for field in timeline["fields"] if field["name"] == "milestones")
        self.assertLessEqual(len(milestones["example"]), int(milestones["max_items"]))

    def test_yaml_templates_preserve_native_values_and_multiline_markup(self):
        template = builder.read_template(ROOT / "templates" / "title.yaml")
        self.assertEqual(template["id"], "title")
        subtitle = next(field for field in template["fields"] if field["name"] == "subtitle")
        self.assertIs(subtitle["required"], False)
        self.assertIsInstance(subtitle["max_chars"], int)
        self.assertIn('<div class="title-slide" data-fit-group="hero"', template["body"])
        self.assertIn('data-fit-field="title" data-fit-min="34"', template["body"])
        section = builder.read_template(ROOT / "templates" / "section.yaml")
        self.assertIn("<h2 class=\"logo-safe-heading\"", section["body"])
        self.assertFalse(list((ROOT / "templates").glob("*.html")))

    def test_yaml_loader_rejects_unsafe_tags_and_invalid_templates(self):
        cases = [
            ("!!python/object/apply:builtins.str [unsafe]", "invalid YAML"),
            ("name: [", "invalid YAML"),
            ("- not a template", "template must be a mapping"),
            ("name: Example\ndescription: Example\nfields: []", "'body'"),
            ("name: Example\ndescription: Example\nbody: <div></div>\nfields: {}", "'fields'"),
            (
                'name: Example\ndescription: Example\nbody: <div></div>\n'
                'fields: [{name: title, type: unknown}]',
                "Unsupported field type 'unknown'",
            ),
            (
                'name: Example\ndescription: Example\nbody: <div></div>\n'
                'fields: [{name: title, required: "false"}]',
                "boolean 'required'",
            ),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.yaml"
            for content, message in cases:
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        builder.read_template(path)

    def test_example_builder_uses_yaml_bullet_examples(self):
        examples = runpy.run_path(str(ROOT / "scripts" / "build_examples.py"), run_name="build_examples_test")
        for template in builder.templates():
            source = examples["source_for_template"](template, "light", "widescreen", "default")
            builder.render_source(source)
            for field in template["fields"]:
                if field.get("type") == "bullets":
                    self.assertEqual(
                        source["slides"][0]["values"][field["name"]],
                        field["example"],
                    )

    def test_showcase_source_groups_theme_layout_and_background_examples(self):
        source = json.loads(
            (ROOT / "examples" / "showcase.json").read_text(encoding="utf-8")
        )
        template_ids = [template["id"] for template in builder.templates()]
        slides = source["slides"]
        layout_start = 5
        background_intro_index = layout_start + len(template_ids)
        layout_slides = slides[layout_start:background_intro_index]
        background_slides = slides[background_intro_index + 1 :]
        layouts = [slide["layout"] for slide in layout_slides]
        effective_themes = [
            slide.get("theme", source["theme"]) for slide in slides
        ]

        self.assertEqual(slides[0]["layout"], "title")
        self.assertEqual(slides[0]["values"]["title"], source["title"])
        self.assertIn("themes, slide layouts", slides[0]["values"]["subtitle"])
        self.assertEqual(slides[1]["layout"], "section")
        self.assertNotIn(
            "There are themes: light and dark. The next slides show each one.",
            json.dumps(slides[1]),
        )
        self.assertEqual(
            [slide["theme"] for slide in slides[2:4]],
            ["light", "dark"],
        )
        self.assertEqual(slides[4]["layout"], "section")
        self.assertEqual(slides[4]["values"]["title"], "Slide layouts")
        self.assertEqual(
            slides[4]["values"]["subtitle"],
            "Layouts control where text and images are displayed.",
        )
        self.assertEqual(layouts, template_ids)
        self.assertTrue(
            all(slide["background_pattern"] == "none" for slide in layout_slides)
        )
        self.assertEqual(
            layout_slides[0]["values"]["title"],
            "layout: title -- Introduce a presentation",
        )
        self.assertEqual(layout_slides[2]["values"]["section_label"], "layout: section")
        self.assertEqual(
            slides[background_intro_index]["values"]["title"],
            "Background patterns",
        )
        self.assertEqual(
            slides[background_intro_index]["values"]["section_label"],
            "Patterns",
        )
        self.assertEqual(
            slides[background_intro_index]["values"]["subtitle"],
            "Use patterns to add flair to your presentation.",
        )
        self.assertEqual(source["theme"], "light")
        self.assertEqual(source["footer"], "Presentation examples")
        self.assertTrue(
            all(
                "footer" not in slide and "footer" not in slide["values"]
                for slide in slides
            )
        )
        self.assertEqual(set(effective_themes), builder.THEMES)
        self.assertEqual(effective_themes.count("dark"), 2)
        self.assertEqual(
            {slide["background_pattern"] for slide in background_slides},
            builder.BACKGROUND_PATTERNS - {"none"},
        )
        self.assertTrue(
            all(slide["layout"] == "section" for slide in background_slides)
        )
        self.assertTrue(
            all(
                slide["values"]["section_label"] == "Pattern example"
                for slide in background_slides
            )
        )
        self.assertEqual(source["output"], "index.html")
        self.assertEqual(
            {slide.get("logo_position", source["logo_position"]) for slide in slides},
            {"top-right", "bottom-left"},
        )
        edge_panel_slide = next(
            slide
            for slide in slides
            if slide["background_pattern"] == "edge-panel"
        )
        self.assertEqual(edge_panel_slide["theme"], "dark")
        self.assertEqual(edge_panel_slide["logo_position"], "top-right")

        deck = builder.render_source(source)
        self.assertEqual(
            deck.count('<section class="slide layout-'), len(slides)
        )
        self.assertEqual(
            re.findall(r'<section class="slide [^"]+" data-theme="([^"]+)"', deck),
            effective_themes,
        )
        self.assertEqual(deck.count(">Presentation examples</span>"), len(slides))
        self.assertIn("data-background-pattern=", deck)

    def test_build_examples_renders_source_without_cleaning_other_files(self):
        namespace = runpy.run_path(
            str(ROOT / "scripts" / "build_examples.py"),
            run_name="build_examples_test",
        )
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "examples"
            output_dir.mkdir()
            source_path = output_dir / "showcase.json"
            source = json.loads(
                (ROOT / "examples" / "showcase.json").read_text(encoding="utf-8")
            )
            source_path.write_text(json.dumps(source), encoding="utf-8")
            unrelated_path = output_dir / "keep.txt"
            unrelated_path.write_text("keep me", encoding="utf-8")

            with mock.patch.dict(
                namespace["main"].__globals__,
                {
                    "EXAMPLE_SOURCE": source_path,
                    "REPOSITORY_ROOT": REPOSITORY_ROOT,
                },
            ):
                with mock.patch("builtins.print"):
                    self.assertEqual(namespace["main"](), 0)

            output_path = output_dir / "index.html"
            self.assertTrue(output_path.is_file())
            self.assertEqual(unrelated_path.read_text(encoding="utf-8"), "keep me")
            self.assertEqual(
                output_path.read_text(encoding="utf-8"),
                builder.render_source(source),
            )

    def test_user_text_is_escaped_and_line_breaks_render(self):
        template = next(item for item in builder.templates() if item["id"] == "title")
        rendered = builder.render_slide(template, {"title": "<script>", "subtitle": "one\ntwo", "presenter": ""})
        self.assertIn("&lt;script&gt;", rendered)
        self.assertIn("one<br>two", rendered)
        self.assertNotIn("<script>", rendered)

    def test_section_label_is_customizable_optional_and_escaped(self):
        source = {
            "title": "Section label",
            "brand": "default",
            "slides": [
                {
                    "layout": "section",
                    "values": {
                        "title": "A new topic",
                        "section_label": "Part <two>",
                    },
                },
                {
                    "layout": "section",
                    "values": {"title": "Another topic"},
                },
            ],
        }

        deck = builder.render_source(source)

        self.assertIn(
            '<p class="eyebrow" data-fit-field="section_label" '
            'data-fit-min="12">Part &lt;two&gt;</p>',
            deck,
        )
        self.assertIn(
            '<p class="eyebrow" data-fit-field="section_label" data-fit-min="12"></p>',
            deck,
        )

    def test_slide_logo_position_overrides_presentation_default(self):
        source = self.example_source()
        source["logo"] = {
            "light": "assets/acme-inc-logo.svg",
            "dark": "assets/acme-inc-anvil-logo.svg",
        }
        source["logo_position"] = "top-right"
        source["slides"][1]["logo_position"] = "bottom-left"

        normalized = builder.validate_source(source)
        self.assertNotIn("logo_position", normalized["slides"][0])
        self.assertEqual(normalized["slides"][1]["logo_position"], "bottom-left")

        deck = builder.render_source(source)
        embedded = deck.split(
            '<script type="application/json" id="presentation-source">', 1
        )[1].split("</script>", 1)[0]
        logos = json.loads(embedded)["_embedded_logo"]
        title_slide = deck.split(
            '<section class="slide layout-title"', 1
        )[1].split("</section>", 1)[0]
        comparison_slide = deck.split(
            '<section class="slide layout-comparison"', 1
        )[1].split("</section>", 1)[0]
        self.assertIn(
            '<div class="slide-logo-slot slide-logo-slot--top-right">'
            '<img class="slide-logo" src="data:image/svg+xml;base64,',
            title_slide,
        )
        self.assertIn(f'src="{logos["light"]}"', title_slide)
        self.assertIn('<span class="slide-footer-logo"></span>', title_slide)
        self.assertIn(
            '<div class="slide-logo-slot slide-logo-slot--top-right"></div>',
            comparison_slide,
        )
        self.assertIn(
            '<span class="slide-footer-logo"><img class="slide-logo" '
            'src="data:image/svg+xml;base64,',
            comparison_slide,
        )
        self.assertIn(f'src="{logos["light"]}"', comparison_slide)

        source["slides"][1]["logo_position"] = "center"
        with self.assertRaisesRegex(ValueError, "Slide 2 .*logo_position"):
            builder.validate_source(source)

    def test_field_values_are_not_reprocessed_as_template_placeholders(self):
        template = {
            "id": "literal-placeholders",
            "fields": [
                {"name": "title", "type": "heading"},
                {"name": "subtitle", "type": "text"},
            ],
            "body": "<h1>{{title}}</h1><p>{{subtitle}}</p><h2>{{title}}</h2>",
        }

        rendered = builder.render_slide(
            template,
            {"title": "How to use {{subtitle}}", "subtitle": "This must not replace the title token"},
        )

        self.assertIn("<h1>How to use {{subtitle}}</h1>", rendered)
        self.assertIn("<p>This must not replace the title token</p>", rendered)
        self.assertIn("<h2>How to use {{subtitle}}</h2>", rendered)

    def test_bullet_content_is_escaped(self):
        template = next(item for item in builder.templates() if item["id"] == "text-bullets")
        rendered = builder.render_slide(template, {"title": "Notes", "intro": "", "bullets": ["<bad>", "Good"]})
        self.assertIn("<li>&lt;bad&gt;</li>", rendered)
        self.assertIn("<li>Good</li>", rendered)

    def test_source_is_embedded_as_safe_round_trip_json(self):
        source = self.example_source()
        source["slides"][0]["values"]["subtitle"] = "</script><img src=x onerror=alert(1)> & \"quotes\""
        deck = builder.render_source(source)
        self.assertIn('<script type="application/json" id="presentation-source">', deck)
        self.assertNotIn("</script><img", deck)
        embedded = deck.split('<script type="application/json" id="presentation-source">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(embedded), builder.validate_source(source))

    def test_background_patterns_inherit_override_and_load_only_used_styles(self):
        source = self.example_source()
        source["background_pattern"] = "wash"
        source["slides"][1]["background_pattern"] = "modular-blocks"

        normalized = builder.validate_source(source)
        self.assertEqual(normalized["background_pattern"], "wash")
        self.assertNotIn("background_pattern", normalized["slides"][0])
        self.assertEqual(normalized["slides"][1]["background_pattern"], "modular-blocks")

        deck = builder.render_source(source)
        self.assertEqual(
            deck.count(
                'class="slide layout-title" data-theme="light" '
                'data-background-pattern="wash"'
            ),
            1,
        )
        self.assertEqual(
            deck.count(
                'class="slide layout-comparison" data-theme="light" '
                'data-background-pattern="modular-blocks"'
            ),
            1,
        )
        self.assertIn('.slide[data-background-pattern="wash"]::before', deck)
        self.assertIn('.slide[data-background-pattern="modular-blocks"]::before', deck)
        self.assertNotIn('.slide[data-background-pattern="edge-panel"]::before', deck)

        source["slides"][0]["background_pattern"] = "none"
        normalized = builder.validate_source(source)
        self.assertEqual(normalized["slides"][0]["background_pattern"], "none")
        self.assertIn(
            'class="slide layout-title" data-theme="light" data-background-pattern="none"',
            builder.render_source(source),
        )

    def test_background_pattern_validation_rejects_unknown_or_non_string_values(self):
        source = self.example_source()
        source["background_pattern"] = "polka-dots"
        with self.assertRaisesRegex(ValueError, "'background_pattern' must be one of"):
            builder.validate_source(source)

        source = self.example_source()
        source["slides"][0]["background_pattern"] = None
        with self.assertRaisesRegex(ValueError, "Slide 1 'background_pattern' must be one of"):
            builder.validate_source(source)

    def test_templates_declare_logo_slots_and_logo_round_trips(self):
        templates = builder.templates()
        logo_templates = [template for template in templates if template["logo_slots"]]
        self.assertEqual(
            [template["id"] for template in logo_templates],
            [template["id"] for template in templates],
        )
        self.assertEqual(
            list(dict.fromkeys(slot for template in logo_templates for slot in template["logo_slots"])),
            ["top-right", "bottom-left"],
        )

        examples = runpy.run_path(str(ROOT / "scripts" / "build_examples.py"), run_name="build_examples_test")
        source = examples["source_for_template"](logo_templates[0], "light", "widescreen", "default")
        self.assertEqual(
            source["logo"],
            {
                "dark": "assets/acme-inc-anvil-logo.svg",
                "light": "assets/acme-inc-logo.svg",
            },
        )
        for position in ("top-right", "bottom-left"):
            with self.subTest(position=position):
                source["logo_position"] = position
                deck = builder.render_source(source)
                self.assertIn("data:image/svg+xml;base64,", deck)
                if position == "top-right":
                    self.assertIn(
                        '<div class="slide-logo-slot slide-logo-slot--top-right">'
                        '<img class="slide-logo" src="data:image/svg+xml;base64,',
                        deck,
                    )
                    self.assertIn('<span class="slide-footer-logo"></span>', deck)
                else:
                    self.assertIn(
                        '<div class="slide-logo-slot slide-logo-slot--top-right"></div>',
                        deck,
                    )
                    self.assertIn(
                        '<span class="slide-footer-logo"><img class="slide-logo" '
                        'src="data:image/svg+xml;base64,',
                        deck,
                    )

                embedded = deck.split(
                    '<script type="application/json" id="presentation-source">', 1
                )[1].split("</script>", 1)[0]
                embedded_source = json.loads(embedded)
                self.assertIn("_embedded_logo", embedded_source)
                self.assertEqual(set(embedded_source["_embedded_logo"]), {"light", "dark"})
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    html_path = root / "deck.html"
                    html_path.write_text(deck, encoding="utf-8")
                    namespace = runpy.run_path(
                        str(ROOT / "scripts" / "extract_source.py"),
                        run_name="extract_source_test",
                    )
                    extracted_path = namespace["extract_source"](html_path, root / "sources")
                    recovered = json.loads(extracted_path.read_text(encoding="utf-8"))
                    self.assertTrue(
                        all(
                            uri.startswith("data:image/svg+xml;base64,")
                            for uri in recovered["logo"].values()
                        )
                    )
                    self.assertNotIn("_embedded_logo", recovered)
                    regenerated = builder.render_source(recovered)
                    self.assertIn(recovered["logo"]["light"], regenerated)

    def test_example_logo_variant_matches_theme(self):
        examples = runpy.run_path(str(ROOT / "scripts" / "build_examples.py"), run_name="build_examples_test")
        template = next(item for item in builder.templates() if item["id"] == "title")
        expected_titles = {
            "light": "Acme Inc.",
            "dark": "Acme Inc. anvil logo",
        }
        for theme, expected_title in expected_titles.items():
            with self.subTest(theme=theme):
                source = examples["source_for_template"](template, theme, "widescreen", "default")
                deck = builder.render_source(source)
                embedded = deck.split(
                    '<script type="application/json" id="presentation-source">', 1
                )[1].split("</script>", 1)[0]
                source_data = json.loads(embedded)
                active_logo = source_data["_embedded_logo"][theme]
                self.assertIn(f'src="{active_logo}"', deck)
                svg = base64.b64decode(active_logo.split(",", 1)[1]).decode("utf-8")
                self.assertIn(f"<title id=\"title\">{expected_title}</title>", svg)

    def test_slide_theme_selects_matching_logo_variant(self):
        source = self.example_source()
        source["logo"] = {
            "light": "assets/acme-inc-logo.svg",
            "dark": "assets/acme-inc-anvil-logo.svg",
        }
        source["slides"][1]["theme"] = "dark"
        deck = builder.render_source(source)
        embedded = deck.split(
            '<script type="application/json" id="presentation-source">', 1
        )[1].split("</script>", 1)[0]
        logos = json.loads(embedded)["_embedded_logo"]
        light_slide = deck.split('<section class="slide layout-title"', 1)[1].split("</section>", 1)[0]
        dark_slide = deck.split('<section class="slide layout-comparison"', 1)[1].split("</section>", 1)[0]
        self.assertIn(f'src="{logos["light"]}"', light_slide)
        self.assertIn(f'src="{logos["dark"]}"', dark_slide)

        source["logo"] = {"light": "assets/acme-inc-logo.svg"}
        with self.assertRaisesRegex(ValueError, "slide theme\\(s\\): dark"):
            builder.validate_source(source)

    def test_all_templates_support_optional_escaped_footers(self):
        examples = runpy.run_path(str(ROOT / "scripts" / "build_examples.py"), run_name="build_examples_test")
        for template in builder.templates():
            with self.subTest(template=template["id"]):
                footer = next(field for field in template["fields"] if field["name"] == "footer")
                self.assertIs(footer["required"], False)
                self.assertEqual(footer["example"], "Department of Public Safety and Awareness and Concern")
                source = examples["source_for_template"](template, "light", "widescreen", "default")
                values = source["slides"][0]["values"]
                values["footer"] = "Public <Safety> & Awareness"
                rendered = builder.render_source(source)
                footer_text = 'data-fit-field="footer" data-fit-min="11">Public &lt;Safety&gt; &amp; Awareness</'
                if template.get("logo_slots"):
                    self.assertIn('<span class="slide-footer-logo"></span>', rendered)
                    self.assertIn(footer_text + "span>", rendered)
                else:
                    self.assertIn(
                        '<footer class="slide-footer" data-fit-group="footer" data-fit-boundary="footer" '
                        'data-fit-field="footer" data-fit-min="11">Public &lt;Safety&gt; &amp; Awareness</footer>',
                        rendered,
                    )
                del values["footer"]
                rendered = builder.render_source(source)
                if template.get("logo_slots"):
                    self.assertIn('<span class="slide-footer-text" data-fit-field="footer" data-fit-min="11"></span>', rendered)
                    self.assertIn('<span class="slide-footer-logo"></span>', rendered)
                else:
                    self.assertIn(
                        '<footer class="slide-footer" data-fit-group="footer" data-fit-boundary="footer" '
                        'data-fit-field="footer" data-fit-min="11"></footer>',
                        rendered,
                    )

    def test_presentation_footer_inherits_and_slide_footer_overrides(self):
        source = self.example_source()
        source["footer"] = "Company <Confidential> & staff"
        source["slides"][0]["values"]["footer"] = "Legacy title footer"
        source["slides"][1]["values"]["footer"] = "Legacy comparison footer"
        source["slides"][1]["footer"] = "Internal & external use"

        normalized = builder.validate_source(source)
        self.assertEqual(normalized["footer"], "Company <Confidential> & staff")
        self.assertNotIn("footer", normalized["slides"][0])
        self.assertEqual(normalized["slides"][1]["footer"], "Internal & external use")

        deck = builder.render_source(source)
        title_slide = deck.split(
            '<section class="slide layout-title"', 1
        )[1].split("</section>", 1)[0]
        comparison_slide = deck.split(
            '<section class="slide layout-comparison"', 1
        )[1].split("</section>", 1)[0]
        self.assertIn(
            '<span class="slide-footer-text" data-fit-field="footer" '
            'data-fit-min="11">Company &lt;Confidential&gt; &amp; staff</span>',
            title_slide,
        )
        self.assertIn(
            '<span class="slide-footer-text" data-fit-field="footer" '
            'data-fit-min="11">Internal &amp; external use</span>',
            comparison_slide,
        )

        source["slides"][0]["footer"] = ""
        deck = builder.render_source(source)
        title_slide = deck.split(
            '<section class="slide layout-title"', 1
        )[1].split("</section>", 1)[0]
        self.assertIn(
            '<span class="slide-footer-text" data-fit-field="footer" data-fit-min="11"></span>',
            title_slide,
        )

    def test_footer_attributes_validate_string_type_and_length(self):
        source = self.example_source()
        source["footer"] = 123
        with self.assertRaisesRegex(ValueError, "'footer' must be a string"):
            builder.validate_source(source)

        source = self.example_source()
        source["slides"][0]["footer"] = "x" * 161
        with self.assertRaisesRegex(ValueError, "Slide 1 'footer'.*maximum is 160"):
            builder.validate_source(source)

    def test_validation_rejects_unknown_fields_and_invalid_bullets(self):
        source = self.example_source()
        source["slides"][0]["values"]["extra"] = "Nope"
        with self.assertRaisesRegex(ValueError, "unknown field"):
            builder.validate_source(source)
        source = self.example_source()
        source["slides"][1]["values"]["left_bullets"] = "not an array"
        with self.assertRaisesRegex(ValueError, "array of strings"):
            builder.validate_source(source)

    def test_custom_field_type_can_be_registered_and_used(self):
        class LabelFieldType(FieldType):
            def validate(self, value, field, *, location):
                if not isinstance(value, dict) or not isinstance(value.get("label"), str):
                    raise ValueError(f"{location} must be an object with a string label")
                return value

            def render(self, value, field):
                return f'<strong>{builder.esc(value["label"])}</strong>'

        register_field_type("test-label", LabelFieldType())
        template = {
            "id": "custom",
            "fields": [{"name": "badge", "type": "test-label", "required": True}],
            "body": "<div>{{badge}}</div>",
        }
        source = {
            "title": "Custom field",
            "theme": "light",
            "size": "widescreen",
            "brand": "default",
            "slides": [{"layout": "custom", "values": {"badge": {"label": "A & B"}}}],
        }

        with mock.patch.object(builder, "templates", return_value=[template]):
            normalized = builder.validate_source(source)
            deck = builder.render_source(source)

        self.assertEqual(normalized["slides"][0]["values"]["badge"], {"label": "A & B"})
        self.assertIn("<strong>A &amp; B</strong>", deck)

    def test_omitted_optional_bullets_use_an_empty_list(self):
        template = {
            "id": "custom",
            "fields": [{"name": "points", "type": "bullets", "required": False}],
            "body": "<ul>{{points}}</ul>",
        }
        source = {
            "title": "Optional bullets",
            "theme": "light",
            "size": "widescreen",
            "brand": "default",
            "slides": [{"layout": "custom", "values": {}}],
        }

        with mock.patch.object(builder, "templates", return_value=[template]):
            normalized = builder.validate_source(source)
            deck = builder.render_source(source)

        self.assertEqual(normalized["slides"][0]["values"]["points"], [])
        self.assertIn("<ul></ul>", deck)

    def test_rendering_hard_fails_when_template_limits_are_exceeded(self):
        source = self.example_source()
        title_template = next(item for item in builder.templates() if item["id"] == "title")
        title_limit = next(int(field["max_chars"]) for field in title_template["fields"] if field["name"] == "title")
        source["slides"][0]["values"]["title"] = "x" * (title_limit + 1)
        with self.assertRaisesRegex(ValueError, f"field 'title'.*maximum is {title_limit}"):
            builder.render_source(source)

        source = self.example_source()
        comparison = next(item for item in builder.templates() if item["id"] == "comparison")
        left_bullets = next(field for field in comparison["fields"] if field["name"] == "left_bullets")
        item_limit = int(left_bullets["max_items"])
        source["slides"][1]["values"]["left_bullets"] = ["Point"] * (item_limit + 1)
        with self.assertRaisesRegex(
            ValueError, f"field 'left_bullets' has {item_limit + 1} items; maximum is {item_limit}"
        ):
            builder.render_source(source)

        source = self.example_source()
        char_limit = int(left_bullets["max_item_chars"])
        source["slides"][1]["values"]["left_bullets"] = ["x" * (char_limit + 1)]
        with self.assertRaisesRegex(
            ValueError, f"left_bullets' item 1 has {char_limit + 1} characters; maximum is {char_limit}"
        ):
            builder.render_source(source)

    def test_every_layout_declares_measurable_fit_regions(self):
        for template in builder.templates():
            values = {}
            for field in template["fields"]:
                field_type = field.get("type")
                if field_type == "image":
                    values[field["name"]] = field["example"]
                elif field_type == "bullets":
                    values[field["name"]] = field["example"]
                else:
                    values[field["name"]] = field["example"]

            rendered = builder.render_slide(template, values)
            with self.subTest(layout=template["id"]):
                fields = re.findall(r'data-fit-field="[^"]+"', rendered)
                minimums = re.findall(
                    r'data-fit-field="[^"]+" data-fit-min="\d+(?:\.\d+)?"',
                    rendered,
                )
                boundaries = set(re.findall(r'data-fit-boundary="([^"]+)"', rendered))
                self.assertIn("data-fit-group=", rendered)
                self.assertIn("data-fit-boundary=", rendered)
                self.assertIn("data-fit-field=", rendered)
                self.assertEqual(len(fields), len(minimums))
                self.assertTrue(boundaries.issubset({"slide-content", "region", "footer"}))

    def test_generated_deck_includes_bounded_browser_overflow_checks(self):
        deck = builder.render_source(self.example_source())
        self.assertIn("data-fit-group=", deck)
        self.assertIn("data-fit-min=", deck)
        self.assertIn("function fitRecord(record)", deck)
        self.assertIn("function groupFailures(record)", deck)
        self.assertIn("node.scrollHeight > node.clientHeight", deck)
        self.assertIn("item ${itemIndex}", deck)
        self.assertIn("document.fonts?.ready", deck)
        self.assertIn("image.decode()", deck)
        self.assertIn('window.addEventListener("resize"', deck)
        self.assertIn('<aside id="fit-warning" class="fit-warning" role="alert"', deck)
        self.assertIn("Shorten the content or split it across slides.", deck)
        self.assertIn('id="slide-picker"', deck)
        self.assertIn("const choices = slides.map", deck)
        self.assertIn('slide.querySelector("[data-slide-label]")', deck)
        self.assertIn('image.closest("[data-fit-image-region]")', deck)
        self.assertNotIn(".image-text", builder.browser_runtime())
        self.assertNotIn(".statistic-value", builder.browser_runtime())
        self.assertIn('if (event.target.closest("button")) return;', deck)
        self.assertIn('counter.addEventListener("keydown"', deck)

    def test_source_requires_title_and_slides(self):
        with self.assertRaisesRegex(ValueError, "title"):
            builder.validate_source({"slides": []})
        with self.assertRaisesRegex(ValueError, "non-empty array"):
            builder.validate_source({"title": "Empty", "brand": "default", "slides": []})

    def test_output_path_is_validated_but_not_embedded_as_presentation_data(self):
        source = self.example_source()
        source["output"] = "presentations/sample.html"

        normalized = builder.validate_source(source)

        self.assertNotIn("output", normalized)
        deck = builder.render_source(source)
        embedded = deck.split(
            '<script type="application/json" id="presentation-source">', 1
        )[1].split("</script>", 1)[0]
        self.assertNotIn("output", json.loads(embedded))

        for invalid_output in ("", "  ", None, 123, ["sample.html"]):
            with self.subTest(output=invalid_output):
                source["output"] = invalid_output
                with self.assertRaisesRegex(ValueError, "'output' must be a non-empty path string"):
                    builder.validate_source(source)

    def test_brand_is_required_and_must_match_a_stylesheet(self):
        source = self.example_source()
        del source["brand"]
        with self.assertRaisesRegex(ValueError, "'brand' is required"):
            builder.validate_source(source)

        source = self.example_source()
        source["brand"] = "missing"
        with self.assertRaisesRegex(ValueError, "'brand' must be one of"):
            builder.validate_source(source)

    def test_generated_deck_loads_selected_brand_stylesheet(self):
        source = self.example_source()
        source["brand"] = "google"
        deck = builder.render_source(source)
        self.assertIn('data-theme="light" data-brand="google"', deck)
        self.assertIn("--accent: #1a73e8;", deck)
        embedded = deck.split(
            '<script type="application/json" id="presentation-source">', 1
        )[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(embedded)["brand"], "google")

    def test_yahoo_brand_stylesheet_is_discovered_for_both_themes(self):
        self.assertIn("yahoo", builder.BRANDS)
        source = self.example_source()
        source["brand"] = "yahoo"

        source["theme"] = "light"
        light_deck = builder.render_source(source)
        self.assertIn('data-theme="light" data-brand="yahoo"', light_deck)
        self.assertIn("--accent: #6001d2;", light_deck)

        source["theme"] = "dark"
        dark_deck = builder.render_source(source)
        self.assertIn('data-theme="dark" data-brand="yahoo"', dark_deck)
        self.assertIn("--accent: #a595f8;", dark_deck)

    def test_cli_generates_html_from_json(self):
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "deck.json"
            output_path = Path(directory) / "custom.html"
            source_path.write_text(json.dumps(self.example_source()), encoding="utf-8")
            with mock.patch("sys.argv", ["create.py", str(source_path), "--output", str(output_path)]):
                self.assertEqual(builder.main(), 0)
            self.assertIn('id="presentation-source"', output_path.read_text(encoding="utf-8"))

    def test_cli_uses_json_output_relative_to_source_and_creates_parent_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_dir = root / "sources"
            source_path = source_dir / "deck.json"
            output_path = source_dir / "presentations" / "custom.html"
            source_dir.mkdir()
            source = self.example_source()
            source["output"] = "presentations/custom.html"
            source_path.write_text(json.dumps(source), encoding="utf-8")

            with mock.patch("sys.argv", ["create.py", str(source_path)]):
                self.assertEqual(builder.main(), 0)

            self.assertTrue(output_path.is_file())
            self.assertIn('id="presentation-source"', output_path.read_text(encoding="utf-8"))

    def test_cli_output_option_overrides_json_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "deck.json"
            configured_output = root / "from-json.html"
            cli_output = root / "from-cli.html"
            source = self.example_source()
            source["output"] = str(configured_output)
            source_path.write_text(json.dumps(source), encoding="utf-8")

            with mock.patch(
                "sys.argv",
                ["create.py", str(source_path), "--output", str(cli_output)],
            ):
                self.assertEqual(builder.main(), 0)

            self.assertTrue(cli_output.is_file())
            self.assertFalse(configured_output.exists())

    def test_extract_source_writes_random_json_that_round_trips(self):
        source = self.example_source()
        source["slides"][0]["values"]["subtitle"] = "Closing tag </script> stays data"
        source["slides"][0]["theme"] = "dark"
        source["background_pattern"] = "wash"
        source["slides"][0]["background_pattern"] = "modular-blocks"
        deck = builder.render_source(source)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            html_path = root / "deck.html"
            html_path.write_text(deck, encoding="utf-8")
            namespace = runpy.run_path(str(ROOT / "scripts" / "extract_source.py"), run_name="extract_source_test")
            extracted_path = namespace["extract_source"](html_path, root / "sources")
            self.assertRegex(extracted_path.name, r"^presentation-source-[0-9a-f]{12}\.json$")
            self.assertEqual(json.loads(extracted_path.read_text(encoding="utf-8")), builder.validate_source(source))

    def test_extracted_image_source_is_independent_of_original_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "original.svg"
            image_path.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
            source = {
                "title": "Image deck",
                "brand": "default",
                "slides": [
                    {
                        "layout": "image-text",
                        "values": {
                            "title": "Example image",
                            "image": str(image_path),
                            "alt": "A stop sign",
                            "content": "The image should remain recoverable.",
                        },
                    }
                ],
            }
            deck = builder.render_source(source)
            embedded = deck.split(
                '<script type="application/json" id="presentation-source">', 1
            )[1].split("</script>", 1)[0]
            source_with_assets = json.loads(embedded)
            self.assertIn("_embedded_images", source_with_assets)
            self.assertEqual(source_with_assets["slides"][0]["values"]["image"], str(image_path))

            html_path = root / "deck.html"
            html_path.write_text(deck, encoding="utf-8")
            image_path.unlink()
            namespace = runpy.run_path(str(ROOT / "scripts" / "extract_source.py"), run_name="extract_source_test")
            extracted_path = namespace["extract_source"](html_path, root / "sources")
            recovered = json.loads(extracted_path.read_text(encoding="utf-8"))
            image_data_uri = recovered["slides"][0]["values"]["image"]
            self.assertTrue(image_data_uri.startswith("data:image/svg+xml;base64,"))
            regenerated = builder.render_source(recovered)
            self.assertIn(f'<img src="{image_data_uri}"', regenerated)

    def test_extract_source_errors_when_embedded_source_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            html_path = Path(directory) / "legacy.html"
            html_path.write_text("<html><body>No source</body></html>", encoding="utf-8")
            namespace = runpy.run_path(str(ROOT / "scripts" / "extract_source.py"), run_name="extract_source_test")
            with self.assertRaisesRegex(ValueError, "No embedded presentation source"):
                namespace["extract_source"](html_path, Path(directory))

    def test_extract_source_adds_default_brand_to_legacy_decks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            html_path = root / "legacy.html"
            html_path.write_text(
                '<script type="application/json" id="presentation-source">'
                '{"title":"Legacy","theme":"light","size":"widescreen","slides":[]}'
                "</script>",
                encoding="utf-8",
            )
            namespace = runpy.run_path(str(ROOT / "scripts" / "extract_source.py"), run_name="extract_source_test")
            extracted_path = namespace["extract_source"](html_path, root / "sources")
            recovered = json.loads(extracted_path.read_text(encoding="utf-8"))
            self.assertEqual(recovered["brand"], "default")


if __name__ == "__main__":
    unittest.main()
