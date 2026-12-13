# Communication Suite Conventions

- Keep each communication tool self-contained under `skills/<tool>/`; put
  suite-wide conventions and shared assets at repository root.
- Shared theme tokens belong in `styles/themes/`. Skill-specific layout,
  styles, sizes, templates, scripts, fixtures, tests, and documentation remain
  within that skill.
- Generated HTML should be portable and offline: embed required
  styles/scripts/data, avoid remote assets, and escape user-provided content
  for its output context.
- Load YAML as data with `yaml.safe_load`; do not make templates executable
  code.
- Local user data should not be copied into agent context or diagnostics unless
  required and explicitly approved. Inspect with compact reports and preserve
  source files.
- Keep validation explicit and fail with actionable errors rather than
  silently dropping or changing data.
- Run the affected skill tests and relevant regression tests for suite-wide or
  shared changes; update both user docs and agent instructions when workflows
  change.
