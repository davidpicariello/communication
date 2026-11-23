# HTML Graph Tool

Create portable, offline HTML from local CSV, TSV, JSON arrays of flat records, or JSON Lines. The Python tool has three MVP outputs: single-series line graphs, single-series bar graphs, and grouped data summaries (rows grouped by selected columns with metric columns; no column pivots).

## Setup

The graph tool uses Python's standard library and PyYAML, which is also used by the presentation builder:

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r skills/html-graphs/requirements.txt
```

## Agent workflow and commands

From the repository root, inspect first. The report is compact and contains no raw records:

```sh
python3 skills/html-graphs/scripts/graph.py discover
python3 skills/html-graphs/scripts/graph.py inspect skills/html-graphs/examples/data/sales.csv
```

The inspection reports inferred type, candidate roles, missing/invalid counts, cardinality/duplicates, valid graph types, available themes and sizes. These are recommendations; users choose the semantic meaning of columns and aggregation.

Create output after confirming graph type, columns, aggregation, filters/binning or top-N/Other choice, title, theme, size, and output path:

```sh
python3 skills/html-graphs/scripts/graph.py create \
  skills/html-graphs/examples/data/sales.csv \
  --spec skills/html-graphs/examples/specs/line.json \
  -o revenue-by-month.html
```

Existing outputs are not replaced unless `--force` is explicitly provided. Extract the graph specification from an HTML file for regeneration with a newly supplied data file:

```sh
python3 skills/html-graphs/scripts/graph.py extract revenue-by-month.html -o graph-source.json
```

## Graph specification

Specifications are JSON and are separate from data. See `examples/specs/`. All output records a versioned selection under `<script type="application/json" id="graph-source">`; it excludes source paths and the full input dataset. YAML-configured limits are also embedded. Extracted specifications can lower but cannot raise configured limits.

Common fields are `version` (currently 1), `type`, `title`, optional `description`, `theme` (`light`/`dark`), `size` (`standard`/`wide`), `columns`, and optional scalar `filters` (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`). Ordering filters accept finite numeric or ISO-date values; incompatible values fail rather than being compared lexically. Input paths are command-line arguments, never specification fields.

Line example:

```json
{
  "version": 1,
  "type": "line",
  "title": "Revenue by month",
  "columns": {"x": "Month", "y": "Revenue"},
  "duplicate_policy": "sum",
  "sort": "ascending"
}
```

Line x values must be finite numbers or ISO-8601 dates/times. Dates sort as parsed dates, with ascending default. Duplicates are rejected by default; choose `sum` or `average` explicitly. `x_range` may contain ISO or numeric `start` and `end` bounds. To reduce a long line, specify `binning: {"interval": "day"|"week"|"month"}` for dates or a positive numeric interval for numeric x values, plus explicit `duplicate_policy: "sum"` or `"average"`. The tool never silently samples or discards points.

Bar specifications use `columns: {"category": "...", "value": "..."}` and an explicit `duplicate_policy` of `reject`, `sum`, or `average`. For more than the YAML category limit, use `top_n`, `include_other: true`, and `other_approved: true`; omitted categories otherwise produce an error. Because an Other bar combines distinct categories, it also requires explicit `sum` or `average` selection. “Other” is recomputed from source records so averages are weighted correctly.

Summary specifications use `columns: {"group_by": ["..."]}` and one or more `metrics` with an operation `count`, `sum`, `average`, `minimum`, or `maximum`. `count` can use `"column": "*"` for filtered row count or name a column to count non-missing values. Optional `headline_metrics` aggregate across all filtered records. Optional `top_n`/Other behavior follows the same explicit approval rule. Missing strings/JSON null display as `<blank>` when relevant; summary numeric aggregates skip missing values, show a companion missing-count column, and display `<blank>` when a group has no numeric values.

## Limits and validation

Per-graph YAML is in `config/` and safely loaded. Defaults are a 100 MB (100,000,000 byte) input file, at most 1,000 line points, 30 bar categories, 50 summary rows, and 100,000 distinct processing groups. A line over its display cap must be filtered or explicitly binned. Bars/summaries over display caps require user-approved top-N/Other aggregation or filters. Selected limits can be lowered in a spec but not raised above YAML defaults.

The CSV/TSV/JSONL readers stream records. JSON arrays are decoded incrementally and must contain flat objects with consistent keys; any individual JSON record still occupies memory while parsed. Files must be UTF-8. CSV/TSV headers and JSON object keys must be unique. Empty input, malformed records, unsupported nested JSON, invalid selected dates/numbers, and missing required values fail with actionable errors. Empty strings and JSON null are missing; literal text such as `NA` remains ordinary text. Ambiguous dates must be converted to ISO-8601 or handled through a deliberately prepared supported input.

All processing is local, with no telemetry or external network requests. Generated HTML is self-contained and works separately from the source file. It includes only graph/table values displayed, not the entire input. Never treat that output as anonymized.

## Themes, sizes, accessibility

Shared light/dark color, typography, and background tokens live in repository `styles/themes/`; skill-specific CSS lives under `skills/html-graphs/styles/`. Theme precedence is shared tokens, then graph theme rules, then graph size rules. `scripts/sizes.py` is authoritative for standard (800 × 500) and wide (1200 × 600) canvases and margins; CSS derives matching dimensions. Narrow screens retain graph dimensions and allow horizontal scrolling to preserve readable labels and touch targets; tables scroll horizontally when needed.

Line/bar outputs use inline SVG, accessible title/description, and a semantic table of displayed values. Hover/focus/tap shows point values; Escape and outside tap dismiss; arrow keys navigate points. Summary output is a semantic HTML table. No standalone SVG export, chart editor, multiple series, column pivots, diagrams, BPM tools, or direct presentation embedding is included in this MVP.

## Examples and tests

Shared example data and specifications are in `examples/data/` and `examples/specs/`; generated self-contained examples are in `examples/outputs/`.

Run tests from the repository root:

```sh
.venv/bin/python -m unittest discover -s skills/html-graphs/tests -v
.venv/bin/python -m unittest discover -s skills/html-presentations/tests -v
```

## Acceptance check map

- Compact inspection and compatible graph/column discovery: `test_inspection_is_compact_and_infers_roles`, `test_inspection_reports_mixed_numeric_values_as_invalid`, plus the manual CLI inspection command above.
- Generation for line, bar, and summary across every light/dark and standard/wide combination: `test_every_graph_theme_and_size_combination_renders` and the three files in `examples/outputs/`.
- Validation, actionable limits, safe YAML/spec parsing, correct grouping/aggregation, and no silent point loss: the input, duplicate, limit, filter, missing-value, binning, and Other-group tests in `tests/test_graph.py`.
- Safe and portable output, option extraction/regeneration, and source-data preservation: the escaping, round-trip, offline CSS, and source-preservation tests. Open a generated example after moving it away from the repository and source file for a manual offline check.
- Shared theme compatibility: `skills/html-presentations/tests/test_builder.py` runs the presentation regression suite, including a check that generated decks embed shared theme tokens.
- Large-file baseline: results and caveats are recorded in repository-root `outstanding-questions-graphs.md`; repeat on target deployment machines before treating them as performance guarantees.
