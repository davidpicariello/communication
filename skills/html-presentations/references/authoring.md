---
name: html-presentations-authoring-reference
description: Authoring guidance for maintaining the HTML Presentation Builder scripts, examples, styles, templates, and tests.
---


# HTML Presentation Builder Authoring Reference

Use this reference when changing the builder scripts, example decks, styles, templates, or tests. The source of truth is under `skills/html-presentations/`; generated HTML examples are outputs of that source.

## Scripts

The Python scripts under `skills/html-presentations/scripts/` build and support presentations:

- `create.py` loads YAML templates, validates JSON source data, renders slides, embeds styles and editable source data, and supplies the browser runtime for navigation, fit measurement, and warnings.
- `extract_source.py` recovers the editable JSON source (including embedded image data) from a generated deck.
- `remove_page.py` removes a 1-based page from a JSON source and regenerates its HTML deck.
- `build_examples.py` renders the checked-in `examples/showcase.json` source into one HTML showcase deck.
- `field_types/` contains the validation and rendering handlers for headings, text, bullets, and images.

### Script best practices

- Do not reference specific templates in scripts. The templates should define the content and overall presentation of the elements of the presentation, and the scripts should take the template definition and render it. It should be possible to create templates without modifying scripts.
- Keep template-specific structure and styling in YAML markup and CSS. Prefer declared metadata and shared rendering rules to conditionals on a layout ID or a template-specific class.
- When the runtime needs a new capability, define a reusable metadata contract that templates can use, then test it with multiple layouts. Avoid adding one-off JavaScript or Python behavior for a single template.
- Keep source validation, field rendering, and output generation separate. Put field-specific validation and escaping in the corresponding field type handler.
- To add a field type, subclass `FieldType` in its own module under `skills/html-presentations/scripts/field_types/`, register an instance in `skills/html-presentations/scripts/field_types/__init__.py` with `register_field_type()`, and test its value validation, optional-field default, and rendering. Update `skills/html-presentations/scripts/build_examples.py` as needed.
- Preserve safe YAML loading, HTML escaping, local asset validation, and safe JSON embedding when changing the rendering path.

## Examples

The `examples/` directory contains `showcase.json`, the editable source for one offline HTML showcase at `index.html`. It has one plain-background slide for each template, plus separate slides demonstrating each decorative background pattern; it does not generate every possible combination. The title-layout and edge-panel slides use the dark theme to demonstrate theme switching and the matching anvil logo.

Edit `showcase.json` directly when updating the example content. Regenerate the HTML after changing the JSON, templates, styles, or builder with:

```sh
python3 skills/html-presentations/scripts/build_examples.py
```

The script renders only the configured showcase source and writes the output selected by its `output` property. It leaves unrelated files in `examples/` untouched.

Inspect the combined deck in a browser; check required fields, field limits, image embedding, mixed themes, background patterns, and fit warnings.

## Styles

Styles live under `skills/html-presentations/styles/`:

- `base.css` supplies shared slide geometry, components, typography defaults, navigation, fit-warning styles, and print behavior.
- `themes/` defines light/dark presentation color schemes.
- `sizes/` defines supported slide aspect ratios using `--ratio: width / height`.
- `brands/` contains brand-specific styles, loaded after theme and size styles.
- `patterns/` contains optional slide background treatments selected by stylesheet filename.

The stylesheet filename stem is the value used for its theme, size, brand, or background pattern. Put common behavior in `base.css`, theme colors in theme stylesheets, brand identity in brand stylesheets, and only aspect-ratio-specific rules in size stylesheets. Theme CSS is bundled for every available theme: scope presentation controls with `body[data-theme="<theme>"]` and slide tokens with `.slide[data-theme="<theme>"]` so individual slides can override the deck default. Keep styles reusable and driven by shared slide metadata; avoid adding script-only visual behavior. Pattern CSS targets the validated `data-background-pattern` value on the shared slide wrapper, uses theme/brand tokens such as `--background`, `--surface`, `--accent`, and `--muted`, and must remain decorative and behind slide content. The reserved `none` value uses the theme or brand background and has no pattern stylesheet. Brand stylesheets use their filename stem as the brand ID; use `body[data-brand="<brand-id>"][data-theme="<theme>"]` for presentation-level tokens and `body[data-brand="<brand-id>"] .slide[data-theme="<theme>"]` for theme-specific slide tokens. Override shared tokens such as `--background`, `--foreground`, `--muted`, `--accent`, `--surface`, and `--rule`, and use `--brand-font-family` and `--brand-radius` for brand typography and component corners. Keep `default.css` available as the neutral brand.

## Templates

Templates are YAML files in `skills/html-presentations/templates/`. The filename stem is the layout ID used in presentation JSON. `templates/index.yaml` lists every template exactly once and determines their display order. Each template declares its name, description, fields, example values, and static HTML body. The body uses placeholders such as `{{title}}`; field handlers escape text and render supported field types.

When adding or changing a template:

- Declare every input in `fields`, including its type, whether it is required, a representative example, and the appropriate limits. String fields use `max_chars`; bullet fields use `max_items` and `max_item_chars`, with examples written as native YAML lists of strings.
- Keep `templates/index.yaml` synchronized: include every template filename stem exactly once and do not list IDs without a matching template file.
- Keep the markup self-contained and semantic. Put layout structure and element classes in the template, and matching visual rules in CSS.
- Declare `data-slide-label` on the element that should identify the slide in navigation. Declare fit groups, boundaries, and eligible text fields in the markup so the shared runtime can measure actual rendered bounds. Use the currently supported `data-fit-boundary` values (`slide-content`, `region`, and `footer`) and a safe `data-fit-min` for each fitted field. Mark image fit cells with `data-fit-image-region`.
- Do not use character counts or list item counts as a substitute for rendered fit checks. List spacing, padding, margins, and wrapped lines affect capacity.
- If a template needs behavior the shared runtime cannot express, first generalize the metadata/runtime contract rather than adding a template-ID check to a script.

Templates are loaded with PyYAML's safe loader, not executed as Python. User-provided content should remain data; do not make field values executable HTML.

## Tests

Tests live under `skills/html-presentations/tests/`. `test_builder.py` covers template metadata and rendering, input validation and escaping, source round-tripping, and example generation. `test_overflow_browser.py` launches headless Chromium to exercise browser-measured fit behavior; it skips when Chromium is unavailable.

For changes, add tests at the layer where behavior lives:

- Test field validation, escaping, template loading, and generated source with unit tests.
- Test the showcase JSON against every discovered template, theme, and background pattern without building a permutation matrix.
- Test mixed-theme decks for slide-level palette selection and matching theme-specific logos.
- For visual or fit behavior, use a real browser and assert rendered bounds, image loading, responsive resize behavior, and actionable warnings. Include wrapped-list cases with different line wrapping and CSS spacing.
- Keep browser tests template-agnostic where possible, and add coverage for every layout that declares fit regions; checking that markup renders is not the same as verifying rendered fit.

Run the suite from the repository root with:

```sh
python3 -m unittest discover -s skills/html-presentations/tests -v
```

Install the Python dependencies from the repository-level `requirements.txt`. The browser-level regression runs in headless Chromium when `chromium`, `chromium-browser`, or `google-chrome` is available, and skips otherwise.

## Repository map

- `skills/html-presentations/SKILL.md` is the canonical guide for creating and editing decks.
- `skills/html-presentations/templates/` contains the YAML layout definitions; `templates/index.yaml` controls their display order.
- `skills/html-presentations/styles/` contains shared CSS, themes, slide sizes, brands, and background patterns.
- `skills/html-presentations/examples/showcase.json` is the source for the combined HTML showcase in `examples/index.html`.
- `skills/html-presentations/scripts/create.py` generates decks; `remove_page.py` removes a page and regenerates; `extract_source.py` recovers editable source; `build_examples.py` renders the showcase JSON.
- `skills/html-presentations/scripts/field_types/` contains validation and rendering handlers for each field type.
- `skills/html-presentations/tests/` contains the unit and browser regression tests.
- Repository-level `requirements.txt` lists Python dependencies for the communication suite.
- Repository-level `assets/` contains shared source images used by this and other skills.
