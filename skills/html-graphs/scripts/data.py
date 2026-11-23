"""Bounded, local readers and compact column profiling for graph inputs."""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator


SUPPORTED = {"csv", "tsv", "json", "jsonl"}
CHUNK_SIZE = 64 * 1024
MISSING = object()


def format_for(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    if suffix in {"ndjson", "jsonl"}:
        return "jsonl"
    if suffix in SUPPORTED:
        return suffix
    raise ValueError(f"Unsupported input format {path.suffix or '(no extension)'!r}; use CSV, TSV, JSON, or JSON Lines")


def check_file(path: Path, max_bytes: int) -> str:
    if not path.exists() or not path.is_file():
        raise ValueError(f"Input file does not exist or is not a regular file: {path}")
    try:
        size = path.stat().st_size
    except OSError as error:
        raise ValueError(f"Cannot inspect input file: {error}") from error
    if size > max_bytes:
        raise ValueError(f"Input is {size:,} bytes; this graph's limit is {max_bytes:,} bytes")
    return format_for(path)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _fill(stream, buffer: str, eof: bool) -> tuple[str, bool]:
    chunk = stream.read(CHUNK_SIZE)
    if not chunk:
        return buffer, True
    return buffer + chunk, eof


def _iter_json_array(path: Path) -> Iterator[dict[str, Any]]:
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number {value}")))
    with path.open("r", encoding="utf-8-sig") as stream:
        buffer = ""
        eof = False
        position = 0

        def ensure(index: int) -> None:
            nonlocal buffer, eof
            while index >= len(buffer) and not eof:
                buffer, eof = _fill(stream, buffer, eof)

        def whitespace(index: int) -> int:
            nonlocal buffer, eof
            while True:
                while index < len(buffer) and buffer[index].isspace():
                    index += 1
                if index < len(buffer) or eof:
                    return index
                buffer, eof = _fill(stream, buffer, eof)

        position = whitespace(position)
        ensure(position)
        if position >= len(buffer) or buffer[position] != "[":
            raise ValueError("JSON input must be an array of flat objects")
        position += 1
        expected_keys: set[str] | None = None
        row_number = 0
        while True:
            position = whitespace(position)
            ensure(position)
            if position >= len(buffer):
                raise ValueError("Unexpected end of JSON array")
            if buffer[position] == "]":
                position += 1
                position = whitespace(position)
                ensure(position)
                if position < len(buffer) or not eof:
                    raise ValueError("Unexpected content after JSON array")
                if row_number == 0:
                    raise ValueError("JSON array must contain at least one record")
                return
            if row_number and buffer[position] == ",":
                position = whitespace(position + 1)
                ensure(position)
                if position < len(buffer) and buffer[position] == "]":
                    raise ValueError("Trailing comma in JSON array")
            elif row_number:
                raise ValueError("Expected a comma between JSON records")
            while True:
                try:
                    record, end = decoder.raw_decode(buffer, position)
                    break
                except json.JSONDecodeError as error:
                    if eof:
                        raise ValueError(f"Invalid JSON near character {error.pos}") from error
                    buffer, eof = _fill(stream, buffer, eof)
            row_number += 1
            if not isinstance(record, dict):
                raise ValueError(f"JSON record {row_number} must be an object")
            if any(not isinstance(key, str) for key in record):
                raise ValueError(f"JSON record {row_number} has a non-string key")
            keys = set(record)
            if expected_keys is None:
                expected_keys = keys
                if not expected_keys:
                    raise ValueError("JSON records must have at least one field")
            elif keys != expected_keys:
                raise ValueError(f"JSON record {row_number} has inconsistent fields")
            if any(isinstance(value, (dict, list)) for value in record.values() if value is not None):
                raise ValueError(f"JSON record {row_number} contains nested data; only flat records are supported")
            yield record
            position = end
            # Discard consumed input while preserving any incomplete record buffer.
            if position > CHUNK_SIZE:
                buffer = buffer[position:]
                position = 0


def iter_records(path: Path, max_bytes: int) -> Iterator[dict[str, Any]]:
    """Iterate records while validating structure; errors never include row contents."""
    kind = check_file(path, max_bytes)
    if kind in {"csv", "tsv"}:
        delimiter = "\t" if kind == "tsv" else ","
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, delimiter=delimiter, strict=True)
                try:
                    headers = next(reader)
                except StopIteration as error:
                    raise ValueError("Input file is empty") from error
                if not headers or any(not header.strip() for header in headers):
                    raise ValueError("CSV/TSV headers must be non-empty")
                if len(headers) != len(set(headers)):
                    raise ValueError("CSV/TSV column names must be unique")
                row_count = 0
                for row_number, row in enumerate(reader, start=2):
                    if len(row) != len(headers):
                        raise ValueError(f"Record {row_number} has {len(row)} fields; expected {len(headers)}")
                    row_count += 1
                    yield dict(zip(headers, row))
                if row_count == 0:
                    raise ValueError("CSV/TSV input must contain at least one data record")
        except UnicodeDecodeError as error:
            raise ValueError("Input must be UTF-8 text") from error
        except csv.Error as error:
            raise ValueError(f"Invalid CSV/TSV syntax: {error}") from error
        return
    if kind == "jsonl":
        try:
            with path.open("r", encoding="utf-8-sig") as stream:
                expected_keys: set[str] | None = None
                count = 0
                for line_number, line in enumerate(stream, start=1):
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(
                            line,
                            object_pairs_hook=_unique_object,
                            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number {value}")),
                        )
                    except (json.JSONDecodeError, ValueError) as error:
                        raise ValueError(f"Invalid JSON Lines record at line {line_number}: {error}") from error
                    if not isinstance(record, dict) or not record:
                        raise ValueError(f"JSON Lines record at line {line_number} must be a non-empty object")
                    if any(isinstance(value, (dict, list)) for value in record.values() if value is not None):
                        raise ValueError(f"JSON Lines record at line {line_number} contains nested data")
                    keys = set(record)
                    if expected_keys is None:
                        expected_keys = keys
                    elif keys != expected_keys:
                        raise ValueError(f"JSON Lines record at line {line_number} has inconsistent fields")
                    count += 1
                    yield record
                if count == 0:
                    raise ValueError("JSON Lines input contains no records")
        except UnicodeDecodeError as error:
            raise ValueError("Input must be UTF-8 text") from error
        return
    try:
        yield from _iter_json_array(path)
    except UnicodeDecodeError as error:
        raise ValueError("Input must be UTF-8 text") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON near character {error.pos}") from error


def number(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()) or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    result = float(parsed)
    return result if math.isfinite(result) else None


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[Tt ].*)?$")


def iso_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value.strip()):
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), datetime.min.time())
        normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def inspect(path: Path, max_bytes: int) -> dict[str, Any]:
    columns: dict[str, dict[str, Any]] = {}
    row_count = 0
    distinct: dict[str, set[str]] = {}
    for record in iter_records(path, max_bytes):
        row_count += 1
        for key, value in record.items():
            profile = columns.setdefault(key, {"numeric": 0, "date": 0, "category": 0, "missing": 0, "invalid_numeric": 0})
            if is_missing(value):
                profile["missing"] += 1
                continue
            parsed_num = number(value)
            parsed_date = iso_date(value)
            if parsed_num is not None:
                profile["numeric"] += 1
            elif parsed_date is not None:
                profile["date"] += 1
            else:
                profile["category"] += 1
                profile["invalid_numeric"] += 1
            values = distinct.setdefault(key, set())
            if len(values) <= 100_000:
                values.add(str(value))

    result_columns = []
    for name, stats in columns.items():
        non_missing = row_count - stats["missing"]
        if non_missing and stats["numeric"] == non_missing:
            inferred = "number"
        elif non_missing and stats["date"] == non_missing:
            inferred = "date"
        else:
            inferred = "category"
        roles: list[str] = []
        if inferred in {"number", "date"}:
            roles.append("x")
        if inferred == "number":
            roles.extend(["measure", "metric"])
        if inferred in {"category", "date", "number"}:
            roles.extend(["category", "grouping"])
        result_columns.append({
            "name": name,
            "inferred_type": inferred,
            "candidate_roles": roles,
            "missing_count": stats["missing"],
            "invalid_numeric_count": stats["invalid_numeric"] if stats["numeric"] else 0,
            "distinct_count": len(distinct.get(name, set())),
            "distinct_count_capped": len(distinct.get(name, set())) > 100_000,
            "duplicate_count": max(0, row_count - len(distinct.get(name, set()))) if len(distinct.get(name, set())) <= 100_000 else None,
        })
    numeric_columns = {column["name"] for column in result_columns if column["inferred_type"] == "number"}
    x_columns = {column["name"] for column in result_columns if column["inferred_type"] in {"number", "date"}}
    category_columns = {column["name"] for column in result_columns if column["inferred_type"] in {"category", "number", "date"}}
    compatible = []
    if any(x_column != measure for x_column in x_columns for measure in numeric_columns):
        compatible.append("line")
    if any(category != measure for category in category_columns for measure in numeric_columns):
        compatible.append("bar")
    if numeric_columns:
        compatible.append("summary")
    return {"format": format_for(path), "file_bytes": path.stat().st_size, "row_count": row_count, "columns": result_columns, "compatible_graphs": compatible}
