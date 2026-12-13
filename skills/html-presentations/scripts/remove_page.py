#!/usr/bin/env python3
"""Remove a slide from a JSON presentation source and regenerate its HTML deck."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .create import render_source
else:  # Support direct execution.
    SCRIPT_DIR = str(Path(__file__).resolve().parent)
    if SCRIPT_DIR not in sys.path:
        sys.path.insert(0, SCRIPT_DIR)
    from create import render_source


def positive_page_number(value: str) -> int:
    """Parse a positive, 1-based page number for the command line."""
    try:
        page_number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("page number must be a positive integer") from error
    if page_number < 1:
        raise argparse.ArgumentTypeError("page number must be a positive integer")
    return page_number


def without_page(source: object, page_number: int) -> dict:
    """Return a copy of a presentation source with the selected 1-based page removed."""
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
        raise ValueError("Page number must be a positive integer")
    if not isinstance(source, dict):
        raise ValueError("Presentation JSON must be an object")
    slides = source.get("slides")
    if not isinstance(slides, list):
        raise ValueError("'slides' must be an array")
    if page_number > len(slides):
        raise ValueError(
            f"Page number {page_number} is out of range; presentation has {len(slides)} page(s)"
        )
    if len(slides) == 1:
        raise ValueError("Cannot remove the only page; a presentation must have at least one page")

    updated = dict(source)
    updated["slides"] = slides[: page_number - 1] + slides[page_number:]
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Remove a page from a JSON presentation and regenerate its HTML."
    )
    parser.add_argument("source", type=Path, help="JSON file describing the presentation")
    parser.add_argument("page", type=positive_page_number, help="1-based page number to remove")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output HTML path (defaults to the source filename with .html)",
    )
    args = parser.parse_args()
    source_path = args.source.expanduser()
    output_path = args.output.expanduser() if args.output else source_path.with_suffix(".html")

    try:
        if source_path.resolve() == output_path.resolve():
            raise ValueError("Output HTML path must be different from the source JSON path")
        source = json.loads(source_path.read_text(encoding="utf-8"))
        updated_source = without_page(source, args.page)
        # Validate and render before changing the source file, so invalid content
        # or missing assets do not leave the JSON partially edited.
        deck = render_source(updated_source)
        updated_json = json.dumps(updated_source, ensure_ascii=False, indent=2) + "\n"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_text(updated_json, encoding="utf-8")
        output_path.write_text(deck, encoding="utf-8")
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"Could not remove presentation page: {error}", file=sys.stderr)
        return 1

    print(f"Removed page {args.page} from {source_path.resolve()}")
    print(f"Created {output_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
