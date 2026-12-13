---
name: html-presentations
description: Create and refine HTML slide decks from JSON source files.
---

# HTML Presentation Builder

Create self-contained HTML presentations using the project's Python, JSON-based builder. It uses YAML layout templates to structure clear, concise content for the requested topic. Template loading uses PyYAML's safe loader; generated decks work without Python dependencies.

## How it works

The builder takes a JSON source file and generates a self-contained HTML presentation with its styles, slide content, navigation controls, and any supplied local images embedded in the output. The JSON describes the presentation title, required brand, optional theme and slide size, an optional background pattern, footer, and logo (single image or theme-specific image map) and position, and an ordered list of slides. The presentation theme and footer are slide-wide defaults; each slide may override its theme, background pattern, and footer.

The generated HTML also embeds the presentation data in a non-executable `<script type="application/json">` element. The optional `output` setting is generation metadata and is not embedded. Before inserting source data, the builder serializes it as JSON and replaces `<` with the JSON escape `\u003c`; this prevents values such as `</script>` from ending the element during HTML parsing. The browser can still read and parse the original JSON data, but it is not executed as JavaScript.

This embedded source makes the HTML a portable copy of both the presentation and its editable data. Image bytes are embedded with the source, so extracted decks do not depend on the original image files. To revise a deck, run `python3 skills/html-presentations/scripts/extract_source.py PRESENTATION.html` to write the embedded source to a randomly named JSON file. Edit that file and run `python3 skills/html-presentations/scripts/create.py SOURCE.json -o PRESENTATION.html` to regenerate the deck. The extraction script prints the path it created. Keep the source JSON while you're editing and regenerating the deck. After editing is complete and you've confirmed the HTML, delete the temporary JSON; its data remains embedded in the deck and can be recovered when needed.

## Create a presentation

Run commands from the repository root. Set up a virtual environment and install the Python dependencies before running the builder:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

YAML templates are loaded with PyYAML's safe loader; presentation source files remain JSON.

1. Create a temporary JSON source file from the user's requested presentation. It must contain `title`, required `brand`, optional default `theme` (an available theme ID; current themes are `light` and `dark`), optional `size` (`widescreen` or `standard`), optional `background_pattern` and `footer`, and a non-empty `slides` array. Optionally include `output` (the destination HTML path), a `logo` image path or a theme-to-image-path object, and `logo_alt` description. Set `logo_position` at the presentation level for a default slot, or on individual slides to override it; each position must be declared by that slide's layout. Brand IDs are filenames (without `.css`) in `skills/html-presentations/styles/brands/`; use `default` when no specific branding is requested.
2. Each slide specifies a `layout` ID and a `values` object, and may override the default `theme` for the entire slide or override `background_pattern`. Layout IDs, field names, and field types are listed in `skills/html-presentations/examples/index.html`. Use the available layouts to structure concise content that directly addresses the user's requested topic. If a theme-to-image logo map is used, provide a logo for every theme used by a slide.
3. Run `python3 skills/html-presentations/scripts/create.py presentation-source.json`.
4. Confirm the HTML was created successfully. Keep the temporary JSON source while making further edits; after editing is complete, delete it. Its source data is embedded in the HTML.
5. Open the generated HTML in a browser. It works offline and supports keyboard and on-screen navigation.

To revise a deck later, recover its latest source JSON into a randomly named file with `python3 skills/html-presentations/scripts/extract_source.py presentation.html`. The script prints the created JSON path. Edit that JSON file and regenerate with `python3 skills/html-presentations/scripts/create.py RECOVERED.json -o presentation.html`. Delete the recovered JSON after editing is complete and you've confirmed the updated HTML.

Example source:

```json
{
  "title": "Cats vs. Dogs",
  "brand": "default",
  "output": "presentations/cats-vs-dogs.html",
  "theme": "light",
  "background_pattern": "wash",
  "size": "widescreen",
  "slides": [
    {
      "layout": "title",
      "values": {
        "title": "Cats vs. Dogs",
        "subtitle": "Two beloved companions",
        "presenter": "A quick comparison"
      }
    }
  ]
}
```

The optional `output` value chooses the generated file path and name. Relative paths are resolved from the source JSON's folder; use forward slashes so the same JSON path works on Windows and Linux. Absolute paths are also accepted but are specific to the current machine. The `-o/--output` command-line option overrides this setting. If neither is provided, the builder writes beside the JSON using its filename with a `.html` extension.

For example, add `"logo": {"light": "assets/acme-inc-logo.svg", "dark": "assets/acme-inc-anvil-logo.svg"}`, `"logo_alt": "Acme Inc. logo"`, and `"logo_position": "top-right"` at the presentation level. A slide may override the default with `"logo_position": "bottom-left"`. The matching local logo variant is selected from the slide's theme and embedded in the deck for offline use. Logo positions must be declared by the slide's template.

### Presentation and slide footers

Set an optional `footer` string at the presentation level to display the same footer on each slide. A slide-level `footer` string overrides it; use an empty string to hide the footer on that slide. Footer attributes support up to 160 characters. For existing sources, `values.footer` remains supported when neither the presentation nor slide has a `footer` attribute.

```json
{
  "title": "Quarterly Review",
  "brand": "default",
  "footer": "Acme Inc. | Confidential",
  "slides": [
    {
      "layout": "title",
      "values": { "title": "Quarterly Review" }
    },
    {
      "layout": "section",
      "footer": "Internal planning session",
      "values": { "title": "Product momentum" }
    }
  ]
}
```

### Per-slide theme overrides

The presentation-level `theme` sets the slide-wide default theme for the deck. A slide may set its own `theme` to override that default for the entire slide, including its background, text, and theme-dependent brand styling. Any available theme can be used; `"light"` and `"dark"` are current examples. If you use a theme-to-image logo map, include a logo variant for every theme used by a slide.

```json
{
  "title": "Quarterly Review",
  "brand": "default",
  "theme": "light",
  "slides": [
    {
      "layout": "title",
      "values": { "title": "Quarterly Review" }
    },
    {
      "layout": "section",
      "theme": "dark",
      "values": { "title": "Product momentum" }
    }
  ]
}
```

### Remove a page

Remove a 1-based page number from the JSON source and regenerate the HTML deck beside it:

```sh
python3 skills/html-presentations/scripts/remove_page.py presentation.json 3
```

The script updates the JSON in place and writes `presentation.html` by default. Use `-o updated-deck.html` to choose another output path. A presentation must retain at least one page.

## Entering content

- Fields with type `heading` or `text` take strings. Include actual `\n` newline escapes in JSON strings for line breaks.
- Fields with type `bullets` take arrays of strings, one item per bullet.
- Fields with type `image` take local image file paths, normally relative to the repository root. Shared image assets live in the repository-level `assets/` directory. Images are embedded so the output remains portable and offline.
- Background patterns are `none` (Plain, the default), `wash` (Quiet Wash), `edge-panel` (Edge Panel), `corner-arc` (Corner Arc), `angled-edge` (Angled Edge), `modular-blocks` (Modular Blocks), `folded-ribbon` (Folded Ribbon), or `overlapping-discs` (Overlapping Discs). A slide-level `background_pattern` overrides the presentation default; use `none` to restore that slide's effective theme or brand background. Patterns are embedded CSS and use the selected theme and brand colors. See the combined showcase at `skills/html-presentations/examples/index.html`.
- The presentation-level `theme` is the slide-wide default; a slide-level `theme` may be any available theme ID (`"light"` and `"dark"` are current examples) and applies to the whole slide, including its palette and theme-specific logo variant.
- Set `background_pattern` at the presentation level for a deck-wide pattern or on a slide to override it. Omitting it is equivalent to `"none"`; setting a slide to `"none"` restores that slide's effective theme or brand background. For example:

  ```json
  {
    "title": "Quarterly Review",
    "brand": "default",
    "background_pattern": "wash",
    "slides": [
      {
        "layout": "title",
        "values": { "title": "Quarterly Review" }
      },
      {
        "layout": "section",
        "background_pattern": "modular-blocks",
        "values": { "title": "Product momentum" }
      }
    ]
  }
  ```
- Text is escaped before insertion into HTML. Do not enter HTML markup expecting it to be interpreted.
- Template field limits are hard input checks: the builder rejects strings over `max_chars`, or bullet lists over `max_items` / `max_item_chars`. Keep slide content brief. Generated decks measure declared fit regions in the browser after fonts and images load, then reduce their text toward per-field minimum font sizes when needed. Measurements use actual rendered geometry; wrapped lines and CSS spacing contribute to list height. These fit checks are independent of the template's hard character and item limits.
- If content still exceeds its fit region at the minimum font size, the deck displays an accessible warning naming the slide, layout, and field (and the affected list item when identifiable). Broken or out-of-bounds images are also reported. Fit checks run on initial load and viewport resize.

## Presentation controls and styling

- Use the left/right arrow keys, Page Up/Page Down, or the on-screen buttons to navigate. Home and End go to the first and last slides.
- Inspect the CSS files in `skills/html-presentations/styles/themes/`, `skills/html-presentations/styles/sizes/`, `skills/html-presentations/styles/brands/`, and `skills/html-presentations/styles/patterns/`. Use each filename (without `.css`) to determine the available theme, size, brand, and background pattern values. The selected brand stylesheet is embedded after the theme and size styles. Theme and brand styles are scoped to each slide's selected theme, so mixed light/dark decks retain matching colors.
- Use the shared repository-level `assets/` directory for images and system fonts; avoid external network dependencies to keep the file portable.

Templates declare logo slots in their YAML metadata and markup. The builder embeds a supplied logo and fills the selected slot; all layouts currently declare `top-right` and `bottom-left` slots. A slide-level `logo_position` overrides the presentation default. A theme-to-image map selects the matching logo variant for each slide's effective theme and must include every theme used by the deck.

## Development Conventions

- When changing or creating builder scripts, examples, styles, templates, or tests, also read and follow `skills/html-presentations/references/authoring.md`.
