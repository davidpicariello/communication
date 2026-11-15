# Plan: presentation branding

## Goal

Allow each generated presentation to select a named brand stylesheet while keeping the output self-contained and working offline.

## Source format

Every presentation source must explicitly select a brand:

```json
{
  "title": "Company presentation",
  "brand": "default",
  "theme": "light",
  "size": "widescreen",
  "slides": []
}
```

The brand value is the filename stem of a stylesheet in
`skills/html-presentations/styles/brands/`. It is required and must match the
available stylesheet stem exactly, including case. `default` is a real,
selectable neutral brand; it is not silently applied when the brand property is
omitted.

## Rendering

The builder discovers brands from the brand stylesheet directory, validates the
selected value as an exact, case-sensitive match for an available stylesheet
stem and preserves it unchanged, embeds the selected brand stylesheet in the
generated HTML, and writes it as `data-brand` on the document body. Styles are
bundled in this order:

1. Shared base styles
2. Selected light or dark theme
3. Selected slide size
4. Selected brand

Brand styles can override shared color variables and set typography or component
tokens. Theme-specific brand selectors allow a brand to use different colors in
light and dark presentations. The generated deck embeds its source JSON,
including the selected brand, so extraction and regeneration preserve it.

## Stylesheet conventions

- Keep `default.css` available as the neutral built-in brand.
- Use selectors such as `body[data-brand="google"][data-theme="light"]` and
  `body[data-brand="google"][data-theme="dark"]` for theme-aware brand values.
- Prefer shared variables such as `--background`, `--foreground`, `--muted`,
  `--accent`, `--surface`, `--rule`, `--brand-font-family`, and `--brand-radius`.
- Brand styles must not introduce external network dependencies.

## Verification

- Test required-brand and unknown-brand validation.
- Test brand discovery, CSS bundling, body attributes, and embedded-source
  round-tripping.
- Include the brand in generated example sources and build examples for each
  size, theme, and brand combination.
- Document brand selection and stylesheet conventions in the builder README and
  presentation skill guide.
