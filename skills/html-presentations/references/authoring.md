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
- `build_examples.py` generates full HTML example decks and preview indexes for each template and available theme.
- `field_types/` contains the validation and rendering handlers for headings, text, bullets, and images.

### Script best practices

- Do not reference specific templates in scripts. The templates should define the content and overall presentation of the elements of the presentation, and the scripts should take the template definition and render it. It should be possible to create templates without modifying scripts.
- Keep template-specific structure and styling in YAML markup and CSS. Prefer declared metadata and shared rendering rules to conditionals on a layout ID or a template-specific class.
- When the runtime needs a new capability, define a reusable metadata contract that templates can use, then test it with multiple layouts. Avoid adding one-off JavaScript or Python behavior for a single template.
- Keep source validation, field rendering, and output generation separate. Put field-specific validation and escaping in the corresponding field type handler.
- Preserve safe YAML loading, HTML escaping, local asset validation, and safe JSON embedding when changing the rendering path.
- Treat `examples/` as generated output. **Currently, `build_examples.py` removes its contents except for the root `index.html` before rebuilding**, so do not store user-authored files there.

## Examples

The `examples/` directory contains generated, offline HTML output. `index.html` is the presentation-variant index; theme variant directories such as `widescreen-light-default/` contain one deck per template and an index page with scaled previews. These decks demonstrate the current template field examples and shared styling.

Never edit files in `examples/` directly. For content or layout changes, edit the YAML templates and regenerate the decks and previews with `python3 skills/html-presentations/scripts/build_examples.py`. Put styling changes in the stylesheets and builder behavior changes in the scripts, then regenerate the affected outputs. The example builder currently cleans the output directory before generating files, so keep unrelated or user-owned files elsewhere.

## Styles

Styles live under `skills/html-presentations/styles/`:

- `base.css` supplies shared slide geometry, components, typography defaults, navigation, fit-warning styles, and print behavior.
- `themes/` defines light/dark presentation color schemes.
- `sizes/` defines supported slide aspect ratios using `--ratio: width / height`.
- `brands/` supplies brand tokens such as colors, font family, and component radius; brand styles load after theme and size styles.

The stylesheet filename stem is the value used for its theme, size, or brand. Put common behavior in `base.css`, theme colors in theme stylesheets, brand identity in brand stylesheets, and only aspect-ratio-specific rules in size stylesheets. Keep styles reusable and driven by classes placed in template markup; avoid adding script-only visual behavior.

## Templates

Templates are YAML files in `skills/html-presentations/templates/`. The filename stem is the layout ID used in presentation JSON. `templates/index.yaml` lists every template exactly once and determines their display order. Each template declares its name, description, fields, example values, and static HTML body. The body uses placeholders such as `{{title}}`; field handlers escape text and render supported field types.

When adding or changing a template:

- Declare every input in `fields`, including its type, whether it is required, a representative example, and the appropriate character or item limits.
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
- Test example generation against every discovered template and theme, without relying on hand-maintained generated markup.
- For visual or fit behavior, use a real browser and assert rendered bounds, image loading, responsive resize behavior, and actionable warnings. Include wrapped-list cases with different line wrapping and CSS spacing.
- Keep browser tests template-agnostic where possible, and add coverage for every layout that declares fit regions; checking that markup renders is not the same as verifying rendered fit.

Run the suite with `python3 -m unittest discover -s skills/html-presentations/tests`. Install the Python dependencies from `skills/html-presentations/requirements.txt`; browser-level tests also require Chromium.
