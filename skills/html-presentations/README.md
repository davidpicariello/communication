# HTML Presentation Builder

A Python tool for creating self-contained HTML slide decks from JSON source files and YAML layout templates. Template loading uses PyYAML's safe loader; generated decks need no dependencies.

## Quick start

### Set up Python

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r skills/html-presentations/requirements.txt
```

### Create presentation

Create a JSON source file containing a title, a required brand, optional theme and size, and slides identified by layout name and field values. A presentation may also include a logo path or theme-to-path map, alt text, and a position declared by its templates. Available brands are the `.css` filenames in `skills/html-presentations/styles/brands/`; use `"default"` for the neutral style.

```json
{
  "title": "Cats vs. Dogs",
  "brand": "default",
  "theme": "light",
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

From the repository root, generate the deck with `python3 skills/html-presentations/scripts/create.py presentation.json -o presentation.html`. Layout names and fields are listed in `skills/html-presentations/examples/index.html`. Bullet fields take arrays of strings; image fields take local image paths relative to the repository root, which are embedded into the finished deck. Shared image assets live in the root `assets/` directory. The selected brand stylesheet is embedded in the HTML after the theme and size styles.

For example, add `"logo": {"light": "assets/acme-inc-logo.svg", "dark": "assets/acme-inc-anvil-logo.svg"}`, `"logo_alt": "Acme Inc. logo"`, and `"logo_position": "bottom-left"` at the presentation level. The matching logo is embedded in the deck for offline use. All templates declare upper-right and bottom-left logo slots.

### Making edits

The generated HTML embeds the source JSON and image data in a non-executable `application/json` script element so decks can be edited and regenerated later. Keep the JSON source while you're editing and regenerating the deck. Delete the temporary JSON after editing is complete and you've confirmed the HTML; the embedded source can be recovered later with `skills/html-presentations/scripts/extract_source.py` if you need to revise the deck again.

Template field limits are hard input checks: the builder rejects strings over `max_chars`, or bullet lists over `max_items` / `max_item_chars`. Separately, generated decks wait for fonts and images, measure each declared fit region in the browser, and reduce its text toward per-field minimum font sizes when needed. Measurements use the actual rendered dimensions, so wrapped lines and list spacing count toward a list's height; character and item limits are not treated as fit predictions. Any remaining text or image overflow appears in an accessible warning that identifies the slide, layout, and field. Fitting is recalculated when the viewport is resized. The layout gallery shows the input limits.

To restore the embedded JSON for later edits, run `python3 skills/html-presentations/scripts/extract_source.py presentation.html`. The script prints the path to the randomly named JSON file it creates. It restores embedded images as data URIs, so regenerating the deck does not require the original image files. Edit the file and regenerate the presentation with `skills/html-presentations/scripts/create.py`; delete the extracted temporary JSON after editing is complete and you've confirmed the updated HTML.

Generated decks work offline and include keyboard navigation. Use the arrow keys, Page Up/Page Down, Home, or End to navigate.

## Layout gallery

Generate or refresh the local gallery with:

```sh
python3 skills/html-presentations/scripts/gallery.py
```

Open `skills/html-presentations/examples/index.html` in a browser to see the available layouts and their fields. Running `skills/html-presentations/scripts/build_examples.py` replaces this page with widescreen, default-brand title-slide previews for each available theme.

## Example decks

Each template field includes an example value. Running this command clears `skills/html-presentations/examples/` except for `index.html`, then generates self-contained HTML decks for every template and available theme, using the widescreen size and default brand:

```sh
python3 skills/html-presentations/scripts/build_examples.py
```

The generated decks are saved in `skills/html-presentations/examples/widescreen-<theme>-default/` folders. Themes are discovered from the CSS files in `skills/html-presentations/styles/themes/`; the size and brand are fixed to `widescreen` and `default`. Each folder contains an `index.html` with scaled iframe previews plus one deck per template, named by its layout ID. The root `skills/html-presentations/examples/index.html` shows a scaled preview of each variant's title slide and links to that folder's “Show all slides” index.

## Tests

Run the builder tests from the repository root with `python3 -m unittest discover -s skills/html-presentations/tests -v`. The wrapped-text fitting regression also runs in headless Chromium when `chromium`, `chromium-browser`, or `google-chrome` is available; it is skipped otherwise.

## Project structure

- `skills/html-presentations/templates/` — one YAML file per slide layout, with metadata and a multiline HTML `body`.
- `skills/html-presentations/examples/` — generated layout gallery and widescreen/default-brand sample decks grouped by theme.
- `assets/` — shared repository-level source images used by template examples and other skills.
- `skills/html-presentations/styles/` — shared CSS, themes, slide sizes, and brands.
- `skills/html-presentations/scripts/create.py` — JSON-driven deck generator.
- `skills/html-presentations/scripts/field_types/` — validation and rendering handlers for each field type.
- `skills/html-presentations/scripts/extract_source.py` — extracts embedded source JSON to a random filename for editing.
- `skills/html-presentations/scripts/gallery.py` — offline template gallery generator.
- `skills/html-presentations/scripts/build_examples.py` — builds one example deck for each template and theme.
- `skills/html-presentations/SKILL.md` — shared agent instructions.
- `.opencode/skills/html-presentations/SKILL.md` — OpenCode entry point referencing the shared skill.
