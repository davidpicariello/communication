# HTML Presentation Builder Backlog

## Text fitting

The browser fitter measures rendered content and warns when it still overflows at the minimum font size. It takes starting sizes from CSS and shrinks fields in a group together.

- [ ] Define which fields shrink first, such as supporting copy before headings. Make starting sizes and priorities explicit, and verify that resizing can restore starting sizes without ever shrinking text below its minimum.

## Browser regression coverage

Headless Chromium tests already cover wrapped bullets, image-cell containment, mixed themes, and background patterns.

- [ ] Cover dense content across all layouts and both slide sizes. Check that content stays within its region and that overflow warnings name the correct slide, layout, and field.
- [ ] Compare lists with the same item count but different amounts of wrapping. Verify that one fits while the other still overflows at its minimum size.
- [ ] Test keyboard navigation and on-screen controls. Capture screenshots only on failure.

## Preflight diagnostics

- [ ] Add a non-writing `--check` option to validate a deck and report missing or unreadable assets, fields near their limits, and browser-measured overflow when Chromium is available.
- [ ] Include the slide, layout, and field where applicable. Distinguish warnings from errors, return a nonzero exit code for errors, and test the CLI behavior.
