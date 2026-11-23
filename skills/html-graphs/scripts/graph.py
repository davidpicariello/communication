#!/usr/bin/env python3
"""Inspect local tabular data and generate portable, accessible graph HTML."""

from __future__ import annotations

import argparse
import copy
import html
import json
import math
import os
import re
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

if __package__:
    from . import data
    from .sizes import SIZES
else:
    SCRIPT_DIR = Path(__file__).resolve().parent
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import data
    from sizes import SIZES

ROOT = Path(__file__).resolve().parents[3]
SKILL_ROOT = ROOT / "skills" / "html-graphs"
CONFIG_DIR = SKILL_ROOT / "config"
STYLE_DIR = SKILL_ROOT / "styles"
SHARED_THEME_DIR = ROOT / "styles" / "themes"
THEMES = {path.stem for path in SHARED_THEME_DIR.glob("*.css")}
THEMES &= {path.stem for path in (STYLE_DIR / "themes").glob("*.css")}
AVAILABLE_SIZES = set(SIZES)
VERSION = 1
MISSING_LABEL = "<blank>"


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def load_config(graph_type: str) -> dict[str, Any]:
    if graph_type not in {"line", "bar", "summary"}:
        raise ValueError("Graph type must be line, bar, or summary")
    path = CONFIG_DIR / f"{graph_type}.yaml"
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f"Could not load {graph_type} graph YAML: {error}") from error
    if not isinstance(config, dict) or config.get("type") != graph_type:
        raise ValueError(f"Invalid {graph_type} graph YAML configuration")
    if not isinstance(config.get("name"), str) or not config["name"].strip():
        raise ValueError(f"Invalid graph name in {path.name}")
    input_config = config.get("input")
    if not isinstance(input_config, dict):
        raise ValueError(f"Invalid input settings in {path.name}")
    limits = input_config.get("max_bytes")
    if not isinstance(limits, int) or isinstance(limits, bool) or limits <= 0:
        raise ValueError(f"Invalid input byte limit in {path.name}")
    formats = input_config.get("formats")
    if not isinstance(formats, list) or not formats or any(not isinstance(item, str) for item in formats) or set(formats) - data.SUPPORTED:
        raise ValueError(f"Invalid supported formats in {path.name}")
    if not isinstance(config.get("columns"), dict) or not config["columns"]:
        raise ValueError(f"Invalid column roles in {path.name}")
    display = config.get("display")
    if not isinstance(display, dict) or not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for k, v in display.items() if k.startswith("max_")):
        raise ValueError(f"Invalid display limits in {path.name}")
    if not any(key.startswith("max_") for key in display):
        raise ValueError(f"No display limits are defined in {path.name}")
    layout = config.get("layout")
    if not isinstance(config.get("missing"), dict) or not isinstance(layout, dict) or layout.get("template") != graph_type:
        raise ValueError(f"Invalid missing-value or layout settings in {path.name}")
    for field in ("y_tick_count", "x_tick_count", "point_hit_radius", "point_radius", "line_width", "minimum_hit_height"):
        if field in layout and (not isinstance(layout[field], (int, float)) or isinstance(layout[field], bool) or not math.isfinite(layout[field]) or layout[field] <= 0):
            raise ValueError(f"Invalid layout value {field!r} in {path.name}")
    if "y_tick_count" in layout and layout["y_tick_count"] < 2:
        raise ValueError(f"A line graph requires at least two y-axis ticks in {path.name}")
    if "bar_fraction" in layout and (not isinstance(layout["bar_fraction"], (int, float)) or isinstance(layout["bar_fraction"], bool) or not 0 < layout["bar_fraction"] <= 1):
        raise ValueError(f"Invalid bar fraction in {path.name}")
    if any(key in layout and not isinstance(layout[key], bool) for key in ("axis_labels", "zero_baseline", "group_columns_first", "headline_metrics")):
        raise ValueError(f"Invalid layout flags in {path.name}")
    if graph_type in {"line", "bar"}:
        duplicate = config.get("duplicates")
        if not isinstance(duplicate, dict) or duplicate.get("otherwise") != "reject" or not isinstance(duplicate.get("allowed"), list) or set(duplicate["allowed"]) - {"sum", "average"}:
            raise ValueError(f"Invalid duplicate-value policy in {path.name}")
    sort_config = config.get("sort")
    if graph_type == "line" and (not isinstance(sort_config, dict) or sort_config.get("default") not in {"ascending", "descending"}):
        raise ValueError(f"Invalid date sort default in {path.name}")
    if graph_type == "summary" and (not isinstance(config.get("metrics"), dict) or set(config["metrics"].get("allowed", [])) - {"count", "sum", "average", "minimum", "maximum"}):
        raise ValueError(f"Invalid summary metric settings in {path.name}")
    return config


def discovery() -> dict[str, Any]:
    graphs = []
    for graph_type in ("line", "bar", "summary"):
        config = load_config(graph_type)
        graph = {
            "type": graph_type,
            "name": config["name"],
            "columns": config["columns"],
            "missing": config["missing"],
            "layout": config["layout"],
            "limits": config["display"],
        }
        for key in ("duplicates", "sort", "dates", "metrics"):
            if key in config:
                graph[key] = config[key]
        graphs.append(graph)
    return {"graphs": graphs, "themes": sorted(THEMES), "sizes": SIZES, "formats": ["csv", "tsv", "json", "jsonl"]}


def inspect(path: Path) -> dict[str, Any]:
    # Inspection accepts the common suite cap; the report deliberately contains no rows.
    config = load_config("line")
    report = data.inspect(path, config["input"]["max_bytes"])
    report["themes"] = sorted(THEMES)
    report["sizes"] = SIZES
    report["graph_options"] = discovery()["graphs"]
    return report


def read_spec(path: Path) -> dict[str, Any]:
    try:
        source = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=data._unique_object, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number {value}")))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"Could not read graph specification: {error}") from error
    return source


def validate_spec(source: Any, graph_type: str | None = None) -> dict[str, Any]:
    if not isinstance(source, dict):
        raise ValueError("Graph specification must be a JSON object")
    allowed = {"version", "type", "title", "description", "theme", "size", "columns", "sort", "duplicate_policy", "x_range", "binning", "filters", "top_n", "include_other", "other_approved", "rank_by", "metrics", "headline_metrics", "limits"}
    unknown = set(source) - allowed
    if unknown:
        raise ValueError(f"Unknown graph specification option(s): {', '.join(sorted(unknown))}")
    version = source.get("version", VERSION)
    if not isinstance(version, int) or isinstance(version, bool) or version != VERSION:
        raise ValueError(f"Unsupported graph specification version {version!r}")
    kind = source.get("type", graph_type)
    if not isinstance(kind, str) or kind not in {"line", "bar", "summary"} or (graph_type and kind != graph_type):
        raise ValueError("Specification type must match line, bar, or summary output")
    title = source.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("'title' must be a non-empty string")
    description = source.get("description", "")
    if not isinstance(description, str):
        raise ValueError("'description' must be a string")
    theme = source.get("theme", "light")
    if not isinstance(theme, str) or theme not in THEMES:
        raise ValueError(f"'theme' must be one of: {', '.join(sorted(THEMES))}")
    size = source.get("size", "standard")
    if not isinstance(size, str) or size not in AVAILABLE_SIZES:
        raise ValueError(f"'size' must be one of: {', '.join(sorted(AVAILABLE_SIZES))}")
    columns = source.get("columns")
    if not isinstance(columns, dict):
        raise ValueError("'columns' must be an object")
    if kind in {"line", "bar"}:
        expected = {"x", "y"} if kind == "line" else {"category", "value"}
        if set(columns) != expected or any(not isinstance(value, str) or not value for value in columns.values()):
            raise ValueError(f"'{kind}' columns must contain exactly: {', '.join(sorted(expected))}")
    else:
        if set(columns) != {"group_by"}:
            raise ValueError("'summary' columns must contain only 'group_by'")
        groups = columns["group_by"]
        if not isinstance(groups, list) or any(not isinstance(value, str) or not value for value in groups) or len(groups) != len(set(groups)):
            raise ValueError("'columns.group_by' must be an array of unique column names (it may be empty)")
    normalized = dict(source)
    normalized.update({"version": VERSION, "type": kind, "theme": theme, "size": size, "description": description, "columns": columns})
    config_limits = load_config(kind)
    base_limits = {"max_bytes": config_limits["input"]["max_bytes"]}
    base_limits.update({key: value for key, value in config_limits["display"].items() if key.startswith("max_")})
    selected_limits = source.get("limits", {})
    if not isinstance(selected_limits, dict) or set(selected_limits) - set(base_limits):
        raise ValueError("'limits' must contain only the graph's YAML-defined numeric limits")
    normalized_limits = dict(base_limits)
    for limit_name, value in selected_limits.items():
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0 or value > base_limits[limit_name]:
            raise ValueError(f"Limit {limit_name!r} must be a positive integer no greater than its YAML default ({base_limits[limit_name]:,})")
        normalized_limits[limit_name] = value
    normalized["limits"] = normalized_limits
    if kind in {"line", "bar"}:
        policy = source.get("duplicate_policy", "reject")
        allowed_policies = {"reject", *load_config(kind)["duplicates"]["allowed"]}
        if not isinstance(policy, str) or policy not in allowed_policies:
            raise ValueError("'duplicate_policy' must be reject, sum, or average")
        normalized["duplicate_policy"] = policy
    if kind == "line":
        sort = source.get("sort", load_config("line")["sort"]["default"])
        if not isinstance(sort, str) or sort not in {"ascending", "descending"}:
            raise ValueError("'sort' must be ascending or descending")
        normalized["sort"] = sort
        x_range = source.get("x_range")
        if x_range is not None:
            if not isinstance(x_range, dict) or set(x_range) != {"start", "end"}:
                raise ValueError("'x_range' must contain 'start' and 'end'")
        binning = source.get("binning")
        if binning is not None:
            if not isinstance(binning, dict) or set(binning) != {"interval"}:
                raise ValueError("'binning' must contain only an 'interval'")
            if not isinstance(binning["interval"], (str, int, float)) or isinstance(binning["interval"], bool):
                raise ValueError("Binning interval must be a positive number or day/week/month")
            if isinstance(binning["interval"], (int, float)) and (data.number(binning["interval"]) is None or binning["interval"] <= 0):
                raise ValueError("Numeric binning interval must be positive and finite")
            if isinstance(binning["interval"], str) and binning["interval"] not in {"day", "week", "month"}:
                raise ValueError("Date binning interval must be day, week, or month")
            if source.get("duplicate_policy", "reject") == "reject":
                raise ValueError("Line binning combines values; choose duplicate_policy sum or average explicitly")
    filters = source.get("filters", [])
    if not isinstance(filters, list):
        raise ValueError("'filters' must be an array")
    for index, condition in enumerate(filters, 1):
        if not isinstance(condition, dict) or set(condition) != {"column", "op", "value"}:
            raise ValueError(f"Filter {index} must contain column, op, and value")
        if not isinstance(condition["column"], str) or not isinstance(condition["op"], str) or condition["op"] not in {"eq", "ne", "gt", "gte", "lt", "lte", "in"}:
            raise ValueError(f"Filter {index} has an unsupported column or operator")
        if condition["op"] == "in" and not isinstance(condition["value"], list):
            raise ValueError(f"Filter {index} 'in' value must be an array")
        targets = condition["value"] if condition["op"] == "in" else [condition["value"]]
        if any(not (target is None or isinstance(target, (str, int, float, bool))) for target in targets):
            raise ValueError(f"Filter {index} values must be scalar")
        if any(isinstance(target, float) and not math.isfinite(target) for target in targets):
            raise ValueError(f"Filter {index} numeric values must be finite")
    if kind in {"bar", "summary"}:
        top_n = source.get("top_n")
        if top_n is not None and (not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0):
            raise ValueError("'top_n' must be a positive integer")
        include_other = source.get("include_other", False)
        approved = source.get("other_approved", False)
        if not isinstance(include_other, bool) or not isinstance(approved, bool):
            raise ValueError("'include_other' and 'other_approved' must be booleans")
        if include_other and not (top_n and approved):
            raise ValueError("Grouping additional categories as Other requires top_n and explicit other_approved: true")
        if kind == "bar" and include_other and normalized.get("duplicate_policy") == "reject":
            raise ValueError("Bar Other grouping combines categories; choose duplicate_policy sum or average explicitly")
        normalized.update({"include_other": include_other, "other_approved": approved})
    if kind == "summary":
        metrics = source.get("metrics")
        if not isinstance(metrics, list) or not metrics:
            raise ValueError("Summary 'metrics' must be a non-empty array")
        normalized["metrics"] = [_validate_metric(item, "metrics") for item in metrics]
        allowed_metrics = set(load_config("summary")["metrics"]["allowed"])
        if any(metric["operation"] not in allowed_metrics for metric in normalized["metrics"]):
            raise ValueError("A selected metric is not enabled by the summary YAML")
        labels = [metric["label"] for metric in normalized["metrics"]]
        if len(labels) != len(set(labels)):
            raise ValueError("Summary metric labels must be unique")
        headlines = source.get("headline_metrics", [])
        if not isinstance(headlines, list):
            raise ValueError("'headline_metrics' must be an array")
        normalized["headline_metrics"] = [_validate_metric(item, "headline_metrics") for item in headlines]
        if any(metric["operation"] not in allowed_metrics for metric in normalized["headline_metrics"]):
            raise ValueError("A headline metric is not enabled by the summary YAML")
        rank_by = source.get("rank_by")
        if rank_by is not None:
            normalized["rank_by"] = _validate_metric(rank_by, "rank_by")
            if normalized["rank_by"]["operation"] not in allowed_metrics:
                raise ValueError("rank_by operation is not enabled by the summary YAML")
    return normalized


def _validate_metric(metric: Any, where: str) -> dict[str, str]:
    if not isinstance(metric, dict) or set(metric) - {"column", "operation", "label"} or not isinstance(metric.get("operation"), str):
        raise ValueError(f"Each {where} item must contain an operation and optional column/label")
    operation = metric["operation"]
    if operation not in {"count", "sum", "average", "minimum", "maximum"}:
        raise ValueError(f"Unsupported metric operation {operation!r}")
    column = metric.get("column", "*") if operation == "count" else metric.get("column")
    if not isinstance(column, str) or not column:
        raise ValueError(f"Metric {operation!r} requires a column name")
    if operation != "count" and column == "*":
        raise ValueError(f"Metric {operation!r} requires a numeric column")
    label = metric.get("label", f"{operation.title()} of {column}" if column != "*" else "Row count")
    if not isinstance(label, str) or not label.strip():
        raise ValueError("Metric labels must be non-empty strings")
    return {"column": column, "operation": operation, "label": label}


def _matches_filter(record: dict[str, Any], filters: list[dict[str, Any]]) -> bool:
    def equal(left: Any, right: Any) -> bool:
        if data.is_missing(left) or data.is_missing(right):
            return data.is_missing(left) and data.is_missing(right)
        left_number, right_number = data.number(left), data.number(right)
        if left_number is not None and right_number is not None:
            return left_number == right_number
        left_date, right_date = data.iso_date(left), data.iso_date(right)
        if left_date is not None and right_date is not None:
            if left_date.tzinfo:
                left_date = left_date.astimezone(timezone.utc).replace(tzinfo=None)
            if right_date.tzinfo:
                right_date = right_date.astimezone(timezone.utc).replace(tzinfo=None)
            return left_date == right_date
        return left == right

    for condition in filters:
        column, op, target = condition["column"], condition["op"], condition["value"]
        if column not in record:
            raise ValueError(f"Filter refers to unknown column {column!r}")
        value = record[column]
        if op == "in":
            if not any(equal(value, candidate) for candidate in target):
                return False
            continue
        if op in {"gt", "gte", "lt", "lte"}:
            rhs_num = data.number(target)
            if rhs_num is not None:
                if data.is_missing(value):
                    return False
                lhs_num = data.number(value)
                if lhs_num is None:
                    raise ValueError(f"Filter on {column!r} requires finite numeric values; found a non-numeric value")
                lhs, rhs = lhs_num, rhs_num
            else:
                rhs_date = data.iso_date(target)
                if rhs_date is not None:
                    if data.is_missing(value):
                        return False
                    lhs_date = data.iso_date(value)
                    if lhs_date is None:
                        raise ValueError(f"Filter on {column!r} requires valid ISO dates")
                    if lhs_date.tzinfo:
                        lhs_date = lhs_date.astimezone(timezone.utc).replace(tzinfo=None)
                    if rhs_date.tzinfo:
                        rhs_date = rhs_date.astimezone(timezone.utc).replace(tzinfo=None)
                    lhs, rhs = lhs_date, rhs_date
                else:
                    raise ValueError(f"Filter operator {op!r} requires a finite number or ISO date comparison value")
            try:
                if op == "gt" and not lhs > rhs: return False
                if op == "gte" and not lhs >= rhs: return False
                if op == "lt" and not lhs < rhs: return False
                if op == "lte" and not lhs <= rhs: return False
            except TypeError as error:
                raise ValueError(f"Filter on {column!r} compares incompatible values") from error
        elif op == "eq" and not equal(value, target):
            return False
        elif op == "ne" and equal(value, target):
            return False
    return True


def _metric_states(metrics: list[dict[str, str]]) -> list[dict[str, Any]]:
    return [{"rows": 0, "count": 0, "sum": 0.0, "min": None, "max": None} for _ in metrics]


def _update_metrics(states: list[dict[str, Any]], metrics: list[dict[str, str]], record: dict[str, Any]) -> None:
    for state, metric in zip(states, metrics):
        state["rows"] += 1
        operation, column = metric["operation"], metric["column"]
        if operation == "count" and column == "*":
            state["count"] += 1
            continue
        value = record.get(column, data.MISSING)
        if value is data.MISSING:
            raise ValueError(f"Metric refers to unknown column {column!r}")
        if data.is_missing(value):
            continue
        if operation == "count":
            state["count"] += 1
            continue
        numeric = data.number(value)
        if numeric is None:
            raise ValueError(f"Metric column {column!r} contains a non-numeric or non-finite value")
        state["count"] += 1
        if operation in {"sum", "average"}:
            state["sum"] += numeric
            if not math.isfinite(state["sum"]):
                raise ValueError(f"Aggregate for numeric column {column!r} exceeds the finite numeric range")
        if operation in {"minimum", "maximum"}:
            state["min"] = numeric if state["min"] is None else min(state["min"], numeric)
            state["max"] = numeric if state["max"] is None else max(state["max"], numeric)


def _finish_metric(state: dict[str, Any], metric: dict[str, str]) -> int | float | str:
    operation = metric["operation"]
    if operation == "count":
        return state["count"]
    if state["count"] == 0:
        return MISSING_LABEL
    if operation == "sum":
        return state["sum"]
    if operation == "average":
        return state["sum"] / state["count"]
    if operation == "minimum":
        return state["min"]
    return state["max"]


def _display_value(value: Any) -> str:
    if value == MISSING_LABEL:
        return MISSING_LABEL
    if isinstance(value, float):
        if not math.isfinite(value):
            return MISSING_LABEL
        return f"{value:,.6g}"
    return str(value)


def _key_value(value: Any) -> str:
    if data.is_missing(value):
        return MISSING_LABEL
    if isinstance(value, (dict, list)):
        raise ValueError("Nested values are not supported")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite values are not supported")
    label = str(value)
    return f"{label} (literal)" if label == MISSING_LABEL else label


def _axis_value(value: Any) -> tuple[str, Any]:
    parsed_date = data.iso_date(value)
    if parsed_date is not None:
        if parsed_date.tzinfo is not None:
            parsed_date = parsed_date.astimezone(timezone.utc).replace(tzinfo=None)
        return "date", parsed_date
    numeric = data.number(value)
    if numeric is not None:
        return "number", numeric
    raise ValueError("Line graph x-axis values must all be finite numbers or documented ISO dates")


def _parse_range(axis_type: str, value: Any) -> Any:
    if axis_type == "date":
        parsed = data.iso_date(value)
        if parsed is None:
            raise ValueError(f"Date x_range bound {value!r} must be a valid ISO date/time")
        return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
    parsed = data.number(value)
    if parsed is None:
        raise ValueError(f"Numeric x_range bound {value!r} must be finite")
    return parsed


def _bin_key(axis_type: str, x: Any, interval: Any) -> tuple[Any, Any]:
    if axis_type == "number":
        width = float(interval)
        ratio = x / width
        if not math.isfinite(ratio):
            raise ValueError("Numeric x value is too large for the selected bin interval")
        start = math.floor(ratio) * width
        if not math.isfinite(start):
            raise ValueError("Numeric bin boundary exceeds the finite number range")
        return start, start
    if interval == "month":
        start = datetime(x.year, x.month, 1)
    elif interval == "week":
        day = x.date() - timedelta(days=x.weekday())
        start = datetime.combine(day, datetime.min.time())
    elif interval == "day":
        start = datetime(x.year, x.month, x.day)
    else:
        raise ValueError("Date x-values require day, week, or month binning")
    return start, start


def _load_line(path: Path, spec: dict[str, Any], config: dict[str, Any]) -> tuple[list[dict[str, Any]], str, int]:
    x_name, y_name = spec["columns"]["x"], spec["columns"]["y"]
    groups: dict[Any, dict[str, Any]] = {}
    axis_type: str | None = None
    filtered = 0
    start_bound = end_bound = None
    for record in data.iter_records(path, config["input"]["max_bytes"]):
        if not _matches_filter(record, spec.get("filters", [])):
            continue
        if x_name not in record or y_name not in record:
            raise ValueError("Selected line graph column was not found in the input")
        if data.is_missing(record[x_name]) or data.is_missing(record[y_name]):
            raise ValueError(f"Line graph requires non-missing x/y values (record {filtered + 1})")
        current_type, x = _axis_value(record[x_name])
        if axis_type is None:
            axis_type = current_type
            if spec.get("x_range"):
                start_bound = _parse_range(axis_type, spec["x_range"]["start"])
                end_bound = _parse_range(axis_type, spec["x_range"]["end"])
                if start_bound > end_bound:
                    raise ValueError("x_range start must not be after end")
        elif current_type != axis_type:
            raise ValueError("Line graph x-axis mixes date and numeric values")
        if start_bound is not None and not (start_bound <= x <= end_bound):
            continue
        y = data.number(record[y_name])
        if y is None:
            raise ValueError(f"Line graph measure {y_name!r} must contain finite numeric values")
        filtered += 1
        if spec.get("binning"):
            key, plotted_x = _bin_key(axis_type, x, spec["binning"]["interval"])
        else:
            key, plotted_x = x, x
        if key not in groups:
            if len(groups) >= config["display"]["max_groups"]:
                raise ValueError(f"Line input exceeds the {config['display']['max_groups']:,} group processing cap; apply a range or coarser binning")
            groups[key] = {"x": plotted_x, "sum": 0.0, "count": 0}
        elif not spec.get("binning") and spec["duplicate_policy"] == "reject":
            raise ValueError(f"Duplicate x-axis values in column {x_name!r}; choose sum/average aggregation or reject duplicates in the graph specification")
        groups[key]["sum"] += y
        if not math.isfinite(groups[key]["sum"]):
            raise ValueError(f"Line aggregation for {y_name!r} exceeds the finite numeric range")
        groups[key]["count"] += 1
    if not filtered:
        raise ValueError("No records remain after applying filters")
    points = []
    for group in groups.values():
        if not spec.get("binning") and spec["duplicate_policy"] == "reject" and group["count"] > 1:
            raise ValueError("Duplicate x-axis values are not allowed in as-is mode")
        y = group["sum"] if spec["duplicate_policy"] == "sum" else group["sum"] / group["count"]
        points.append({"x": group["x"], "y": y})
    points.sort(key=lambda item: item["x"], reverse=spec["sort"] == "descending")
    limit = config["display"]["max_points"]
    if len(points) > limit:
        action = "choose a narrower x_range or explicit binning" if not spec.get("binning") else "choose a narrower x_range or coarser binning"
        raise ValueError(f"Line graph has {len(points):,} points; limit is {limit:,}. Please {action}; points are never silently sampled")
    return points, axis_type or "number", filtered


def _load_bar(path: Path, spec: dict[str, Any], config: dict[str, Any]) -> tuple[list[dict[str, Any]], int, bool]:
    category_name, value_name = spec["columns"]["category"], spec["columns"]["value"]
    groups: dict[str, dict[str, Any]] = {}
    filtered = 0
    for record in data.iter_records(path, config["input"]["max_bytes"]):
        if not _matches_filter(record, spec.get("filters", [])):
            continue
        if category_name not in record or value_name not in record:
            raise ValueError("Selected bar graph column was not found in the input")
        category = _key_value(record[category_name])
        value = data.number(record[value_name])
        if value is None:
            raise ValueError(f"Bar graph measure {value_name!r} must contain finite numeric values")
        filtered += 1
        if category not in groups:
            if len(groups) >= config["display"]["max_groups"]:
                raise ValueError(f"Bar input exceeds the {config['display']['max_groups']:,} category processing cap")
            groups[category] = {"sum": 0.0, "count": 0}
        elif spec["duplicate_policy"] == "reject":
            raise ValueError(f"Duplicate bar category values in column {category_name!r}; choose sum or average aggregation in the graph specification")
        groups[category]["sum"] += value
        if not math.isfinite(groups[category]["sum"]):
            raise ValueError(f"Bar aggregation for {value_name!r} exceeds the finite numeric range")
        groups[category]["count"] += 1
    if not filtered:
        raise ValueError("No records remain after applying filters")
    entries = [{"label": label, "value": group["sum"] if spec["duplicate_policy"] == "sum" else group["sum"] / group["count"], "sum": group["sum"], "count": group["count"]} for label, group in groups.items()]
    limit = config["display"]["max_categories"]
    top_n = spec.get("top_n")
    other_added = False
    if len(entries) > limit and not top_n:
        raise ValueError(f"Bar graph has {len(entries):,} categories; limit is {limit}. Choose an approved top_n/Other grouping")
    if top_n:
        if spec.get("include_other") and top_n >= limit:
            raise ValueError(f"top_n must be less than {limit} when an Other category is included")
        if top_n > limit:
            raise ValueError(f"top_n cannot exceed the {limit} category limit")
        entries.sort(key=lambda item: (-item["value"], item["label"]))
        remainder = entries[top_n:]
        entries = entries[:top_n]
        if remainder and spec.get("include_other"):
            label = _other_label(set(groups))
            total_sum = sum(item["sum"] for item in remainder)
            total_count = sum(item["count"] for item in remainder)
            val = total_sum if spec["duplicate_policy"] == "sum" else total_sum / total_count
            entries.append({"label": label, "value": val, "sum": total_sum, "count": total_count})
            other_added = True
        elif remainder:
            raise ValueError("top_n would omit categories; set include_other true and confirm other_approved, or use filters")
    entries.sort(key=lambda item: (-item["value"], item["label"]))
    return entries, filtered, other_added


def _other_label(existing: set[str]) -> str:
    label = "Other"
    suffix = 2
    while label in existing:
        label = f"Other ({suffix})"
        suffix += 1
    return label


def _summary_key(record: dict[str, Any], group_by: list[str]) -> tuple[str, ...]:
    values = []
    for column in group_by:
        if column not in record:
            raise ValueError(f"Summary grouping column {column!r} was not found")
        values.append(_key_value(record[column]))
    return tuple(values) if values else ("All records",)


def _load_summary(path: Path, spec: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    group_by = spec["columns"]["group_by"]
    metrics = spec["metrics"]
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    totals = _metric_states(spec["headline_metrics"])
    rows = 0
    for record in data.iter_records(path, config["input"]["max_bytes"]):
        if not _matches_filter(record, spec.get("filters", [])):
            continue
        key = _summary_key(record, group_by)
        if key not in groups:
            if len(groups) >= config["display"]["max_groups"]:
                raise ValueError(f"Summary exceeds the {config['display']['max_groups']:,} distinct-group processing cap")
            groups[key] = _metric_states(metrics)
        _update_metrics(groups[key], metrics, record)
        _update_metrics(totals, spec["headline_metrics"], record)
        rows += 1
    if rows == 0:
        raise ValueError("No records remain after applying filters")
    entries = [{
        "group": key,
        "states": states,
        "values": [_finish_metric(state, metric) for state, metric in zip(states, metrics)],
        "missing": [state["rows"] - state["count"] if metric["column"] != "*" else None for state, metric in zip(states, metrics)],
    } for key, states in groups.items()]
    limit = config["display"]["max_rows"]
    top_n = spec.get("top_n")
    other_added = False
    if len(entries) > limit and not top_n:
        raise ValueError(f"Summary has {len(entries):,} groups; limit is {limit}. Choose an approved top_n/Other grouping")
    if top_n:
        if spec.get("include_other") and top_n >= limit:
            raise ValueError(f"top_n must be less than {limit} when an Other row is included")
        if top_n > limit:
            raise ValueError(f"top_n cannot exceed the {limit} summary row limit")
        rank = spec.get("rank_by", metrics[0])
        rank_index = next((index for index, metric in enumerate(metrics) if metric["operation"] == rank["operation"] and metric["column"] == rank["column"]), None)
        if rank_index is None:
            raise ValueError("rank_by must match one of the selected summary metrics")
        entries.sort(key=lambda item: (_rank_value(item["values"][rank_index]), item["group"]))
        remainder = entries[top_n:]
        entries = entries[:top_n]
        if remainder and spec.get("include_other"):
            combined = _metric_states(metrics)
            for entry in remainder:
                for state, other_state in zip(combined, entry["states"]):
                    state["rows"] += other_state["rows"]
                    state["count"] += other_state["count"]
                    state["sum"] += other_state["sum"]
                    if not math.isfinite(state["sum"]):
                        raise ValueError("Other summary aggregate exceeds the finite numeric range")
                    if other_state["min"] is not None:
                        state["min"] = other_state["min"] if state["min"] is None else min(state["min"], other_state["min"])
                        state["max"] = other_state["max"] if state["max"] is None else max(state["max"], other_state["max"])
            other = _other_label({value for key in groups for value in key})
            other_group = (other, *([other] * max(0, len(group_by) - 1)))
            entries.append({
                "group": other_group,
                "states": combined,
                "values": [_finish_metric(state, metric) for state, metric in zip(combined, metrics)],
                "missing": [state["rows"] - state["count"] if metric["column"] != "*" else None for state, metric in zip(combined, metrics)],
            })
            other_added = True
        elif remainder:
            raise ValueError("top_n would omit summary groups; set include_other true and confirm other_approved, or use filters")
    if not top_n:
        entries.sort(key=lambda item: tuple(str(part) for part in item["group"]))
    return {
        "rows": entries,
        "metrics": metrics,
        "headlines": [_finish_metric(state, metric) for state, metric in zip(totals, spec["headline_metrics"])],
        "headline_metrics": spec["headline_metrics"],
        "headline_missing": [state["rows"] - state["count"] if metric["column"] != "*" else None for state, metric in zip(totals, spec["headline_metrics"])],
        "row_count": rows,
        "group_columns": group_by,
        "other_added": other_added,
    }


def _rank_value(value: Any) -> tuple[int, float]:
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return (0, -float(value))
    return (1, 0.0)


def _format_date(value: datetime) -> str:
    if value.microsecond:
        return value.isoformat(sep=" ", timespec="microseconds")
    if value.second:
        return value.isoformat(sep=" ", timespec="seconds")
    if value.hour or value.minute:
        return value.isoformat(sep=" ", timespec="minutes")
    return value.date().isoformat()


def _svg_line(points: list[dict[str, Any]], axis_type: str, size: str, title: str, description: str, x_label: str, y_label: str, layout: dict[str, Any]) -> tuple[str, list[list[str]]]:
    dims = SIZES[size]
    width, height = dims["width"], dims["height"]
    margin = dims["margin"]
    left, right, top, bottom = margin["left"], width - margin["right"], margin["top"], height - margin["bottom"]
    plot_w, plot_h = right - left, bottom - top
    xs = [point["x"].replace(tzinfo=timezone.utc).timestamp() if axis_type == "date" else point["x"] for point in points]
    ys = [point["y"] for point in points]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    if not math.isfinite(xmax - xmin) or not math.isfinite(ymax - ymin):
        raise ValueError("Line graph axis range is too large to render safely; narrow the input range")
    if xmin == xmax:
        xmin -= .5; xmax += .5
    if ymin == ymax:
        pad = abs(ymin) * .1 or 1
        ymin -= pad; ymax += pad
    else:
        pad = (ymax - ymin) * .06
        ymin -= pad; ymax += pad
    if not all(math.isfinite(value) for value in (xmin, xmax, ymin, ymax)) or not math.isfinite(xmax - xmin) or not math.isfinite(ymax - ymin) or xmax <= xmin or ymax <= ymin:
        raise ValueError("Line graph axis scale cannot be represented safely; narrow or rescale the values")
    def px(x: float) -> float: return left + (x - xmin) / (xmax - xmin) * plot_w
    def py(y: float) -> float: return bottom - (y - ymin) / (ymax - ymin) * plot_h
    y_tick_count = int(layout.get("y_tick_count", 5))
    ticks = [ymin * (1 - i / (y_tick_count - 1)) + ymax * (i / (y_tick_count - 1)) for i in range(y_tick_count)]
    if any(not math.isfinite(tick) for tick in ticks):
        raise ValueError("Line graph tick values exceed the finite number range")
    grid = []
    for tick in ticks:
        y = py(tick)
        if not math.isfinite(y):
            raise ValueError("Line graph grid coordinates exceed the finite number range")
        grid.append(f'<line class="grid-line" x1="{left}" y1="{y:.2f}" x2="{right}" y2="{y:.2f}"/><text class="tick-label" x="{left - 10}" y="{y + 5:.2f}" text-anchor="end">{esc(_display_value(tick))}</text>')
    x_ticks = []
    x_tick_count = min(int(layout.get("x_tick_count", 5)), len(points))
    indices = sorted(set(round(i * (len(points) - 1) / (x_tick_count - 1)) for i in range(x_tick_count))) if x_tick_count > 1 else [0]
    table_rows = []
    for index in indices:
        point = points[index]
        point_x_label = _format_date(point["x"]) if axis_type == "date" else _display_value(point["x"])
        tick_x = px(xs[index])
        if not math.isfinite(tick_x):
            raise ValueError("Line graph x-axis coordinates exceed the finite number range")
        x_ticks.append(f'<text class="tick-label" x="{tick_x:.2f}" y="{bottom + 24}" text-anchor="middle">{esc(point_x_label)}</text>')
    coords = [(px(x), py(point["y"])) for x, point in zip(xs, points)]
    if any(not math.isfinite(coordinate) for pair in coords for coordinate in pair):
        raise ValueError("Line graph point coordinates exceed the finite number range")
    path_d = " ".join(("M" if index == 0 else "L") + f"{x:.2f},{y:.2f}" for index, (x, y) in enumerate(coords))
    circles, table_rows = [], []
    for index, (point, (cx, cy)) in enumerate(zip(points, coords)):
        point_x_label = _format_date(point["x"]) if axis_type == "date" else _display_value(point["x"])
        label = f"{point_x_label}: {_display_value(point['y'])}"
        hit_radius = layout.get("point_hit_radius", 12)
        point_radius = layout.get("point_radius", 5)
        circles.append(f'<circle class="graph-point" data-index="{index}" tabindex="{0 if index == 0 else -1}" role="button" aria-controls="tooltip" aria-label="{esc(label)}" data-tooltip="{esc(label)}" cx="{cx:.2f}" cy="{cy:.2f}" r="{hit_radius}"><title>{esc(label)}</title></circle><circle class="graph-point-visual" aria-hidden="true" cx="{cx:.2f}" cy="{cy:.2f}" r="{point_radius}"/>')
        table_rows.append([point_x_label, _display_value(point["y"])])
    markup = (
        f'<svg viewBox="0 0 {width} {height}" role="group" aria-labelledby="svg-title svg-desc" id="graph-svg">'
        f'<title id="svg-title">{esc(title)}</title><desc id="svg-desc">{esc(description or "Line graph with an accessible data table below.")}</desc>'
        + "".join(grid)
        + f'<line class="axis-line" x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}"/><line class="axis-line" x1="{left}" y1="{top}" x2="{left}" y2="{bottom}"/>'
        + "".join(x_ticks)
        + f'<path class="graph-line" style="stroke-width:{layout.get("line_width", 3)}" d="{path_d}" aria-hidden="true"/>'
        + "".join(circles)
        + (f'<text class="axis-label" x="{(left + right) / 2}" y="{height - 18}" text-anchor="middle">{esc(x_label)}</text>' if layout.get("axis_labels", True) else "")
        + (f'<text class="axis-label" transform="translate(22 {(top + bottom) / 2}) rotate(-90)" text-anchor="middle">{esc(y_label)}</text>' if layout.get("axis_labels", True) else "")
        + "</svg>"
    )
    return markup, table_rows


def _svg_bar(entries: list[dict[str, Any]], size: str, title: str, description: str, category_label: str, value_label: str, layout: dict[str, Any]) -> tuple[str, list[list[str]]]:
    dims = SIZES[size]
    width, height = dims["width"], dims["height"]
    margin = dims["margin"]
    left, right, top, bottom = margin["left"], width - margin["right"], margin["top"], height - margin["bottom"]
    plot_w, plot_h = right - left, bottom - top
    values = [entry["value"] for entry in entries]
    low, high = (min([0.0, *values]), max([0.0, *values])) if layout.get("zero_baseline", True) else (min(values), max(values))
    if not math.isfinite(high - low):
        raise ValueError("Bar graph value range is too large to render safely; filter the input range")
    if low == high:
        high = low + 1
    else:
        pad = (high - low) * .08
        low -= pad if low < 0 else 0
        high += pad if high > 0 else 0
    if not math.isfinite(low) or not math.isfinite(high) or not math.isfinite(high - low) or high <= low:
        raise ValueError("Bar graph axis scale cannot be represented safely; filter or rescale the values")
    py = lambda value: bottom - (value - low) / (high - low) * plot_h
    zero_y = py(0)
    band = plot_w / len(entries)
    bar_width = band * layout.get("bar_fraction", .68)
    bars, table_rows = [], []
    max_label_chars = max(6, int(plot_w / len(entries) / 7))
    for index, entry in enumerate(entries):
        x = left + band * index + (band - bar_width) / 2
        y = min(py(entry["value"]), zero_y)
        bar_h = max(1, abs(zero_y - py(entry["value"])))
        minimum_hit_height = layout.get("minimum_hit_height", 24)
        hit_y = y - max(0, (minimum_hit_height - bar_h) / 2)
        hit_h = max(minimum_hit_height, bar_h)
        if not all(math.isfinite(value) for value in (x, y, bar_h, hit_y, hit_h)):
            raise ValueError("Bar graph coordinates exceed the finite number range")
        label = entry["label"]
        short = label if len(label) <= max_label_chars else label[:max_label_chars - 1] + "…"
        value_text = _display_value(entry["value"])
        tooltip = f"{label}: {value_text}"
        hit_x = left + band * index
        hit_width = max(24, band)
        hit_x -= (hit_width - band) / 2
        bars.append(f'<rect class="graph-point" x="{hit_x:.2f}" y="{hit_y:.2f}" width="{hit_width:.2f}" height="{hit_h:.2f}" tabindex="{0 if index == 0 else -1}" role="button" aria-controls="tooltip" aria-label="{esc(tooltip)}" data-tooltip="{esc(tooltip)}" data-index="{index}"><title>{esc(tooltip)}</title></rect><rect class="bar" aria-hidden="true" x="{x:.2f}" y="{y:.2f}" width="{bar_width:.2f}" height="{bar_h:.2f}"/><text class="tick-label" x="{x + bar_width / 2:.2f}" y="{bottom + 22}" text-anchor="middle">{esc(short)}</text>')
        table_rows.append([label, value_text])
    markup = (
        f'<svg viewBox="0 0 {width} {height}" role="group" aria-labelledby="svg-title svg-desc" id="graph-svg">'
        f'<title id="svg-title">{esc(title)}</title><desc id="svg-desc">{esc(description or "Bar graph with an accessible data table below.")}</desc>'
        + f'<line class="grid-line" x1="{left}" y1="{top}" x2="{right}" y2="{top}"/><line class="axis-line" x1="{left}" y1="{zero_y:.2f}" x2="{right}" y2="{zero_y:.2f}"/><line class="axis-line" x1="{left}" y1="{top}" x2="{left}" y2="{bottom}"/>'
        + f'<text class="tick-label" x="{left - 10}" y="{py(high) + 5:.2f}" text-anchor="end">{esc(_display_value(high))}</text><text class="tick-label" x="{left - 10}" y="{py(low) + 5:.2f}" text-anchor="end">{esc(_display_value(low))}</text>'
        + "".join(bars)
        + (f'<text class="axis-label" x="{(left + right) / 2}" y="{height - 18}" text-anchor="middle">{esc(category_label)}</text>' if layout.get("axis_labels", True) else "")
        + (f'<text class="axis-label" transform="translate(22 {(top + bottom) / 2}) rotate(-90)" text-anchor="middle">{esc(value_label)}</text>' if layout.get("axis_labels", True) else "")
        + "</svg>"
    )
    return markup, table_rows


def _html_table(headers: list[str], rows: list[list[str]], caption: str) -> str:
    head = "".join(f"<th scope=\"col\">{esc(item)}</th>" for item in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="data-table-wrap"><table><caption>{esc(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _render_summary(result: dict[str, Any], spec: dict[str, Any], title: str, description: str, layout: dict[str, Any]) -> str:
    metric_headers = []
    for metric in result["metrics"]:
        metric_headers.append(metric["label"])
        if metric["column"] != "*":
            metric_headers.append(f"Missing — {metric['label']}")
    headers = [*result["group_columns"], *metric_headers] if result["group_columns"] and layout.get("group_columns_first", True) else [*metric_headers, *result["group_columns"]]
    rows = []
    for entry in result["rows"]:
        groups = list(entry["group"]) if result["group_columns"] else []
        cells = []
        for value, missing in zip(entry["values"], entry["missing"]):
            cells.append(_display_value(value))
            if missing is not None:
                cells.append(str(missing))
        rows.append([*groups, *cells] if layout.get("group_columns_first", True) else [*cells, *groups])
    total_markup = ""
    if result["headline_metrics"] and layout.get("headline_metrics", True):
        cards = []
        for metric, value, missing in zip(result["headline_metrics"], result["headlines"], result["headline_missing"]):
            cards.append(f"<div><dt>{esc(metric['label'])}</dt><dd>{esc(_display_value(value))}</dd></div>")
            if missing is not None:
                cards.append(f"<div><dt>Missing — {esc(metric['label'])}</dt><dd>{missing}</dd></div>")
        items = "".join(cards)
        total_markup = f'<dl class="summary-totals" aria-label="Headline metrics">{items}</dl>'
    info = f"Showing {len(rows)} group(s) from {result['row_count']:,} filtered record(s)."
    if result["other_added"]:
        info += " Remaining groups are combined in Other."
    if spec.get("top_n"):
        rank = spec.get("rank_by", result["metrics"][0])
        info += f" Top {spec['top_n']} groups ranked by {rank['label']}."
    if spec.get("filters"):
        info += " Filters were applied."
    return f'<p class="description">{esc(description)}</p>{total_markup}<p class="meta">{esc(info)}</p>' + _html_table(headers, rows, "Grouped data summary")


def css_bundle(theme: str, size: str) -> str:
    paths = [SHARED_THEME_DIR / f"{theme}.css", STYLE_DIR / "base.css", STYLE_DIR / "themes" / f"{theme}.css", STYLE_DIR / "sizes" / f"{size}.css"]
    style = "\n".join(path.read_text(encoding="utf-8") for path in paths)
    return style.replace("{{width}}", str(SIZES[size]["width"])).replace("{{height}}", str(SIZES[size]["height"]))


def _interactive_script() -> str:
    return r'''(() => {
  const svg = document.getElementById('graph-svg');
  if (!svg) return;
  const points = [...svg.querySelectorAll('[data-tooltip]')];
  const tip = document.getElementById('tooltip');
  const status = document.getElementById('graph-status');
  let active = null;
  function show(point) {
    if (!point) return;
    active = point;
    tip.textContent = point.dataset.tooltip;
    tip.hidden = false;
    const bounds = point.getBoundingClientRect();
    const parent = svg.parentElement.getBoundingClientRect();
    tip.style.left = `${Math.max(0, bounds.left - parent.left)}px`;
    tip.style.top = `${Math.max(0, bounds.top - parent.top - tip.offsetHeight - 8)}px`;
    status.textContent = point.dataset.tooltip;
  }
  function hide() { tip.hidden = true; active = null; status.textContent = ''; }
  points.forEach((point) => {
    point.addEventListener('pointerenter', (event) => { if (event.pointerType !== 'touch') show(point); });
    point.addEventListener('pointerleave', (event) => { if (event.pointerType !== 'touch' && document.activeElement !== point) hide(); });
    point.addEventListener('focus', () => show(point));
    point.addEventListener('blur', hide);
    point.addEventListener('click', (event) => { event.stopPropagation(); setTabStop(point); point.focus(); show(point); });
    point.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); show(point); return; }
      const index = points.indexOf(point);
      let next = null;
      if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = points[(index + 1) % points.length];
      if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = points[(index - 1 + points.length) % points.length];
      if (event.key === 'Home') next = points[0];
      if (event.key === 'End') next = points[points.length - 1];
      if (next) { event.preventDefault(); moveFocus(next); }
    });
  });
  function setTabStop(target) { points.forEach((point) => { point.tabIndex = point === target ? 0 : -1; }); }
  function moveFocus(target) { setTabStop(target); target.focus(); }
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') hide(); });
  document.addEventListener('pointerdown', (event) => { if (!svg.contains(event.target) && !tip.contains(event.target)) hide(); });
  window.addEventListener('resize', hide);
})();'''


def render_html(spec: dict[str, Any], kind: str, content: str, *, table: str = "", meta: str = "") -> str:
    style = css_bundle(spec["theme"], spec["size"])
    safe_source = json.dumps(spec, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    title = esc(spec["title"])
    description = esc(spec.get("description", ""))
    graph_markup = f'<div class="graph-frame">{content}<div class="tooltip" id="tooltip" role="status" hidden></div></div>' if kind in {"line", "bar"} else content
    interactivity = f'<p class="status" id="graph-status" aria-live="polite"></p><script>{_interactive_script()}</script>' if kind in {"line", "bar"} else ""
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{description}">
  <title>{title}</title>
  <style>\n{style}\n</style>
</head>
<body data-theme="{esc(spec['theme'])}" data-size="{esc(spec['size'])}">
  <main>
    <h1>{title}</h1>
    {f'<p class="description">{description}</p>' if description and kind != 'summary' else ''}
    {graph_markup}
    {table}
    {f'<p class="meta">{esc(meta)}</p>' if meta else ''}
    {interactivity}
  </main>
  <script type="application/json" id="graph-source">{safe_source}</script>
</body>
</html>
'''


def build(source_path: Path, source_spec: Any) -> str:
    if not isinstance(source_spec, dict):
        raise ValueError("Graph specification must be a JSON object")
    kind = source_spec.get("type")
    config = copy.deepcopy(load_config(kind))
    spec = validate_spec(source_spec)
    config["input"]["max_bytes"] = spec["limits"]["max_bytes"]
    for key, value in spec["limits"].items():
        if key != "max_bytes":
            config["display"][key] = value
    report = data.inspect(source_path, config["input"]["max_bytes"])
    if report["format"] not in config["input"]["formats"]:
        raise ValueError(f"{kind} graphs do not support {report['format']} input")
    names = {column["name"] for column in report["columns"]}
    required_columns: set[str] = set()
    if kind == "line":
        required_columns = {spec["columns"]["x"], spec["columns"]["y"]}
    elif kind == "bar":
        required_columns = {spec["columns"]["category"], spec["columns"]["value"]}
    else:
        required_columns = set(spec["columns"]["group_by"])
        required_columns |= {metric["column"] for metric in [*spec["metrics"], *spec["headline_metrics"]] if metric["column"] != "*"}
    required_columns |= {condition["column"] for condition in spec.get("filters", [])}
    missing = required_columns - names
    if missing:
        raise ValueError(f"Specification refers to missing column(s): {', '.join(sorted(missing))}")
    if kind == "line":
        points, axis_type, filtered_count = _load_line(source_path, spec, config)
        svg, rows = _svg_line(points, axis_type, spec["size"], spec["title"], spec.get("description", ""), spec["columns"]["x"], spec["columns"]["y"], config["layout"])
        table = _html_table([spec["columns"]["x"], spec["columns"]["y"]], rows, "Displayed line graph values")
        note = f"Showing {len(points):,} point(s) from {filtered_count:,} filtered record(s)."
        if spec.get("binning"):
            note += f" Values are aggregated into {spec['binning']['interval']} bins."
        elif spec["duplicate_policy"] != "reject":
            note += f" Repeated x-values use {spec['duplicate_policy']} aggregation."
        if spec.get("filters") or spec.get("x_range"):
            note += " Filters or x-range were applied."
        return render_html(spec, kind, svg, table=table, meta=note)
    if kind == "bar":
        entries, filtered_count, other_added = _load_bar(source_path, spec, config)
        svg, rows = _svg_bar(entries, spec["size"], spec["title"], spec.get("description", ""), spec["columns"]["category"], spec["columns"]["value"], config["layout"])
        table = _html_table([spec["columns"]["category"], spec["columns"]["value"]], rows, "Displayed bar graph values")
        note = f"Showing {len(entries):,} category/categories from {filtered_count:,} filtered record(s)."
        if other_added:
            note += f" Top {spec['top_n']} categories selected by aggregated value; remaining categories are combined in Other."
        elif spec.get("top_n"):
            note += f" Top {spec['top_n']} categories selected by aggregated value."
        if spec["duplicate_policy"] != "reject":
            note += f" Repeated categories use {spec['duplicate_policy']} aggregation."
        if spec.get("filters"):
            note += " Filters were applied."
        return render_html(spec, kind, svg, table=table, meta=note)
    result = _load_summary(source_path, spec, config)
    return render_html(spec, kind, _render_summary(result, spec, spec["title"], spec.get("description", ""), config["layout"]))


def atomic_write(output: Path, content: str, *, force: bool = False) -> None:
    output = output.expanduser()
    if output.exists() and not force:
        raise ValueError(f"Output already exists: {output} (pass --force to replace it)")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, prefix=f".{output.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        if force:
            os.replace(temporary, output)
        else:
            try:
                os.link(temporary, output)
            except FileExistsError as error:
                raise ValueError(f"Output already exists: {output} (pass --force to replace it)") from error
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def extract_spec(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    marker = '<script type="application/json" id="graph-source">'
    if text.count(marker) != 1:
        raise ValueError("HTML must contain exactly one graph-source element")
    serialized = text.split(marker, 1)[1].split("</script>", 1)[0]
    try:
        source = json.loads(serialized, object_pairs_hook=data._unique_object, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number {value}")))
    except ValueError as error:
        raise ValueError("Embedded graph specification is invalid JSON") from error
    return validate_spec(source)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect local tabular data and create offline HTML graphs.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("discover", help="list graph types, formats, themes, sizes, and limits")
    inspect_parser = commands.add_parser("inspect", help="profile a local input without printing its rows")
    inspect_parser.add_argument("data", type=Path)
    create_parser = commands.add_parser("create", help="generate a graph from a JSON graph specification")
    create_parser.add_argument("data", type=Path)
    create_parser.add_argument("--spec", required=True, type=Path)
    create_parser.add_argument("-o", "--output", required=True, type=Path)
    create_parser.add_argument("--force", action="store_true", help="replace an existing output file")
    extract_parser = commands.add_parser("extract", help="extract the graph specification from generated HTML")
    extract_parser.add_argument("html", type=Path)
    extract_parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "discover":
            print(json.dumps(discovery(), indent=2, ensure_ascii=False))
        elif args.command == "inspect":
            print(json.dumps(inspect(args.data.expanduser()), indent=2, ensure_ascii=False))
        elif args.command == "create":
            source_path = args.data.expanduser().resolve()
            spec_path = args.spec.expanduser().resolve()
            output = args.output.expanduser().resolve()
            if source_path == output or spec_path == output:
                raise ValueError("Output path must not replace the source data or specification file")
            html_output = build(source_path, read_spec(spec_path))
            atomic_write(output, html_output, force=args.force)
            print(f"Created {output}")
        elif args.command == "extract":
            spec = extract_spec(args.html.expanduser())
            if args.output:
                atomic_write(args.output.expanduser(), json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
                print(f"Extracted specification to {args.output.expanduser()}")
            else:
                print(json.dumps(spec, ensure_ascii=False, indent=2))
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"Graph tool: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
