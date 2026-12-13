#!/usr/bin/env python3
"""Build the single presentation showcase from its JSON source."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = ROOT.parents[1]
EXAMPLE_SOURCE = ROOT / "examples" / "showcase.json"
spec = importlib.util.spec_from_file_location(
    "presentation_create", ROOT / "scripts" / "create.py"
)
assert spec and spec.loader
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def source_for_template(template: dict, theme: str, size: str, brand: str) -> dict:
    """Build a one-slide sample source from a template's declared examples."""
    values: dict[str, object] = {}
    for field in template["fields"]:
        name = str(field["name"])
        example = field.get("example")
        if example is None or not str(example).strip():
            raise ValueError(f"Template {template['id']} field {name!r} has no example value")
        if field.get("type") == "bullets":
            if not isinstance(example, list) or any(
                not isinstance(item, str) for item in example
            ):
                raise ValueError(
                    f"Template {template['id']} field {name!r} example must be an array of strings"
                )
            values[name] = example
        else:
            values[name] = str(example)

    source = {
        "title": f"{template['name']} example",
        "theme": theme,
        "size": size,
        "brand": brand,
        "slides": [{"layout": template["id"], "values": values}],
    }
    logo_slots = template.get("logo_slots", [])
    if logo_slots:
        source.update(
            {
                "logo": {
                    "dark": "assets/acme-inc-anvil-logo.svg",
                    "light": "assets/acme-inc-logo.svg",
                },
                "logo_alt": "Acme Inc. logo",
                "logo_position": logo_slots[0],
            }
        )
    return source


def main() -> int:
    """Render the checked-in showcase JSON using the normal create command."""
    previous_directory = Path.cwd()
    previous_argv = sys.argv
    try:
        # Resolve shared image assets relative to the repository.
        os.chdir(REPOSITORY_ROOT)
        sys.argv = [str(ROOT / "scripts" / "create.py"), str(EXAMPLE_SOURCE)]
        return builder.main()
    finally:
        sys.argv = previous_argv
        os.chdir(previous_directory)


if __name__ == "__main__":
    raise SystemExit(main())
