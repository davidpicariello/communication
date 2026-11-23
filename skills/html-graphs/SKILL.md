---
name: HTML Graphs
description: Inspect local tabular data and create offline HTML graphs and grouped summaries.
---

# HTML Graph Tool

Create self-contained HTML output from local CSV, TSV, flat JSON-array, or JSON Lines data. The tool processes data locally, does not use network services, and does not print raw records during inspection.

## Agent workflow

1. Ask for the local data path and invoke `python3 skills/html-graphs/scripts/graph.py inspect DATA`.
2. Use only the compact inspection report in the conversation. It includes row count, inferred column types, candidate roles, missing/invalid/duplicate counts, compatible graph types, themes, sizes, and graph-specific choices. Do not open or dump the raw input into agent context.
3. Explain which columns are suggested for each role; inference is only a hint (for example, a numeric identifier may not be a meaningful measure). Explain duplicate dates/categories, missing required values, valid ISO date expectations, and any uncertain date format.
4. Present graph type, column mapping, aggregation, filters/binning or top-N/Other grouping, title/description, theme, size, output path, and applicable limits. Require explicit user choices for sum/average aggregation and explicit approval before combining omitted categories/groups into Other.
5. Write a compact JSON graph specification without a source path or dataset, then run the `create` command. Report validation errors and let the user choose corrections rather than guessing.
6. Never overwrite an existing output unless the user explicitly approves replacement; only then pass `--force`.

## Commands

Run from the repository root:

```sh
python3 skills/html-graphs/scripts/graph.py discover
python3 skills/html-graphs/scripts/graph.py inspect path/to/data.csv
python3 skills/html-graphs/scripts/graph.py create path/to/data.csv --spec graph.json -o graph.html
python3 skills/html-graphs/scripts/graph.py extract graph.html -o recovered-graph.json
```

Read [`README.md`](README.md) for specification fields, supported formats, defaults, and examples. The output contains only values used for the selected graph/table, not the complete dataset or local source path. It embeds the versioned graph specification in a non-executable JSON script element so options can be extracted and reused with a newly supplied local file.

## Safety and accessibility

- YAML configurations are loaded with `yaml.safe_load`; user text is escaped for HTML/SVG, and embedded JSON escapes `<`.
- Generated files embed CSS/JavaScript and have no remote assets or network requests.
- Line/bar graphs include a semantic table of displayed values, keyboard focus/navigation, pointer tooltips, and touch tap support. The first data mark is the graph's only Tab stop; arrow keys move among marks.
- Do not imply that a visualization anonymizes values: points, labels, and displayed tables are part of the output.
