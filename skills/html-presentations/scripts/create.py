#!/usr/bin/env python3
"""Create a self-contained HTML slide presentation from a JSON source file."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

if __package__:
    from .field_types import esc, get_field_type
else:  # Support direct execution and loading this file by path.
    SCRIPT_DIR = str(Path(__file__).resolve().parent)
    if SCRIPT_DIR not in sys.path:
        sys.path.insert(0, SCRIPT_DIR)
    from field_types import esc, get_field_type

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / "templates"
STYLE_DIR = ROOT / "styles"
THEMES = {path.stem for path in (STYLE_DIR / "themes").glob("*.css")}
SIZES = {path.stem for path in (STYLE_DIR / "sizes").glob("*.css")}
BRANDS = {path.stem for path in (STYLE_DIR / "brands").glob("*.css")}
PATTERN_STYLES_DIR = STYLE_DIR / "patterns"
BACKGROUND_PATTERNS = {"none"} | {
    path.stem for path in PATTERN_STYLES_DIR.glob("*.css")
}


def read_template(path: Path) -> dict:
    """Read layout metadata and HTML markup from a safe YAML document."""
    try:
        metadata = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path.name}: invalid YAML: {error}") from error
    if not isinstance(metadata, dict):
        raise ValueError(f"{path.name}: template must be a mapping")
    for key in ("name", "description", "body"):
        if not isinstance(metadata.get(key), str) or not metadata[key].strip():
            raise ValueError(f"{path.name}: '{key}' must be a non-empty string")
    fields = metadata.get("fields")
    if not isinstance(fields, list) or any(not isinstance(field, dict) for field in fields):
        raise ValueError(f"{path.name}: 'fields' must be a list of mappings")
    logo_slots = metadata.get("logo_slots", [])
    if (
        not isinstance(logo_slots, list)
        or any(not isinstance(slot, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slot) for slot in logo_slots)
        or len(logo_slots) != len(set(logo_slots))
    ):
        raise ValueError(f"{path.name}: 'logo_slots' must be a list of unique slot names")
    for slot in logo_slots:
        if f"{{{{logo:{slot}}}}}" not in metadata["body"]:
            raise ValueError(f"{path.name}: logo slot '{slot}' is missing from the template body")
    for field in fields:
        if not isinstance(field.get("name"), str) or not field["name"].strip():
            raise ValueError(f"{path.name}: each field requires a non-empty string 'name'")
        if not isinstance(field.get("required", True), bool):
            raise ValueError(f"{path.name}: field '{field['name']}' requires a boolean 'required'")
        field_type = field.get("type", "text")
        if not isinstance(field_type, str):
            raise ValueError(f"{path.name}: field '{field['name']}' requires a string 'type'")
        try:
            get_field_type(field_type)
        except ValueError as error:
            raise ValueError(f"{path.name}: field '{field['name']}': {error}") from error
    metadata["body"] = metadata["body"].strip()
    metadata["logo_slots"] = logo_slots
    metadata["id"] = path.stem
    return metadata


def templates() -> list[dict]:
    index_path = TEMPLATE_DIR / "index.yaml"
    try:
        index = yaml.safe_load(index_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Could not read template index {index_path}: {error}") from error
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid template index {index_path.name}: {error}") from error

    if not isinstance(index, dict):
        raise ValueError(f"{index_path.name}: template index must be a mapping")
    template_ids = index.get("templates")
    if not isinstance(template_ids, list) or any(
        not isinstance(template_id, str) or not template_id.strip()
        for template_id in template_ids
    ):
        raise ValueError(f"{index_path.name}: 'templates' must be a list of non-empty IDs")
    if len(template_ids) != len(set(template_ids)):
        raise ValueError(f"{index_path.name}: 'templates' must not contain duplicate IDs")

    paths = {
        path.stem: path
        for path in TEMPLATE_DIR.glob("*.yaml")
        if path.name != index_path.name
    }
    if not paths:
        raise RuntimeError(f"No YAML templates found in {TEMPLATE_DIR}")
    indexed_ids = set(template_ids)
    available_ids = set(paths)
    missing_files = sorted(indexed_ids - available_ids)
    missing_entries = sorted(available_ids - indexed_ids)
    if missing_files or missing_entries:
        problems = []
        if missing_files:
            problems.append(f"index entries without template files: {', '.join(missing_files)}")
        if missing_entries:
            problems.append(f"template files missing from index: {', '.join(missing_entries)}")
        raise ValueError(f"{index_path.name} is out of sync: {'; '.join(problems)}")

    return [read_template(paths[template_id]) for template_id in template_ids]


def render_field(field_type: str, value: object, field: dict) -> str:
    return get_field_type(field_type).render(value, field)


def render_slide(
    template: dict,
    values: dict[str, object],
    *,
    theme: str = "light",
    background_pattern: str = "none",
    logo_html: str = "",
    logo_position: str = "top-right",
) -> str:
    body = str(template["body"])
    fields = template["fields"]
    assert isinstance(fields, list)
    replacements: dict[str, str] = {}
    for slot in template.get("logo_slots", []):
        replacements[f"{{{{logo:{slot}}}}}"] = logo_html if logo_position == slot else ""
    for field in fields:
        assert isinstance(field, dict)
        name = str(field["name"])
        token = "{{" + name + "}}"
        field_type = str(field.get("type", "text"))
        replacement = render_field(field_type, values.get(name, ""), field)
        replacements.setdefault(token, replacement)
    if replacements:
        pattern = re.compile("|".join(re.escape(token) for token in replacements))
        body = pattern.sub(lambda match: replacements[match.group(0)], body)
    return (
        f'<section class="slide layout-{esc(template["id"])}" '
        f'data-theme="{esc(theme)}" '
        f'data-background-pattern="{esc(background_pattern)}">\n{body}\n</section>'
    )


def validate_source(source: object) -> dict:
    """Validate and normalize a JSON presentation source document."""
    if not isinstance(source, dict):
        raise ValueError("Presentation JSON must be an object")
    title = source.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("'title' must be a non-empty string")
    if "output" in source and (
        not isinstance(source["output"], str) or not source["output"].strip()
    ):
        raise ValueError("'output' must be a non-empty path string")
    theme = source.get("theme", "light")
    if not isinstance(theme, str) or theme not in THEMES:
        raise ValueError(f"'theme' must be one of: {', '.join(sorted(THEMES))}")
    size = source.get("size", "widescreen")
    if size not in SIZES:
        raise ValueError(f"'size' must be one of: {', '.join(sorted(SIZES))}")
    if "brand" not in source:
        raise ValueError("'brand' is required")
    brand = source["brand"]
    if not isinstance(brand, str) or not brand.strip():
        raise ValueError("'brand' must be a non-empty string")
    if brand not in BRANDS:
        raise ValueError(f"'brand' must be one of: {', '.join(sorted(BRANDS))}")
    default_pattern = source.get("background_pattern", "none")
    if not isinstance(default_pattern, str) or default_pattern not in BACKGROUND_PATTERNS:
        choices = ", ".join(sorted(BACKGROUND_PATTERNS))
        raise ValueError(f"'background_pattern' must be one of: {choices}")
    footer_field = {"name": "footer", "type": "text", "max_chars": 160}

    def validate_footer(value: object, location: str) -> str:
        return get_field_type("text").validate(value, footer_field, location=location)

    presentation_footer = (
        validate_footer(source["footer"], "'footer'")
        if "footer" in source
        else None
    )
    slides_source = source.get("slides")
    if not isinstance(slides_source, list) or not slides_source:
        raise ValueError("'slides' must be a non-empty array")
    slide_themes = []
    for index, slide_source in enumerate(slides_source, start=1):
        if not isinstance(slide_source, dict):
            raise ValueError(f"Slide {index} must be an object")
        slide_theme = slide_source.get("theme", theme)
        if not isinstance(slide_theme, str) or slide_theme not in THEMES:
            choices = ", ".join(sorted(THEMES))
            raise ValueError(f"Slide {index} 'theme' must be one of: {choices}")
        slide_themes.append(slide_theme)
    available = {str(template["id"]): template for template in templates()}
    logo_positions = list(
        dict.fromkeys(
            slot
            for template in available.values()
            for slot in template.get("logo_slots", [])
        )
    )
    # TODO: Treat this as a generic presentation image, not inherently a logo;
    # templates should be able to place any supplied image in their declared slots.
    logo_source = source.get("logo", "")
    image_field = {"name": "logo", "type": "image", "max_chars": 720}

    def embed_logo(value: object, location: str) -> str:
        if not isinstance(value, str) or not value:
            raise ValueError(f"{location} must be a non-empty image path or data URI")
        handler = get_field_type("image")
        validated = handler.validate(value, image_field, location=location)
        return render_field("image", validated, image_field)

    embedded_logo: str | dict[str, str] = ""
    if isinstance(logo_source, str):
        if logo_source:
            embedded_logo = embed_logo(logo_source, "Logo")
    elif isinstance(logo_source, dict):
        if not logo_source:
            raise ValueError("'logo' theme-to-image object must not be empty")
        if any(not isinstance(logo_theme, str) or logo_theme not in THEMES for logo_theme in logo_source):
            raise ValueError(f"'logo' theme keys must be one of: {', '.join(sorted(THEMES))}")
        embedded_logo = {
            logo_theme: embed_logo(logo_path, f"Logo for theme '{logo_theme}'")
            for logo_theme, logo_path in logo_source.items()
        }
        missing_logo_themes = sorted(set(slide_themes) - embedded_logo.keys())
        if missing_logo_themes:
            if missing_logo_themes == [theme]:
                raise ValueError(f"'logo' must provide an image for the active theme '{theme}'")
            choices = ", ".join(missing_logo_themes)
            raise ValueError(f"'logo' must provide an image for slide theme(s): {choices}")
    else:
        raise ValueError("'logo' must be an image path, data URI, or theme-to-image object")
    default_logo_position = logo_positions[0] if logo_positions else ""
    logo_position = source.get("logo_position", default_logo_position)
    if not isinstance(logo_position, str) or (
        logo_position not in logo_positions and (logo_source or "logo_position" in source)
    ):
        choices = ", ".join(logo_positions)
        raise ValueError(f"'logo_position' must be one of: {choices or '(none)'}")
    logo_alt = source.get("logo_alt", "Organization logo")
    if not isinstance(logo_alt, str) or not logo_alt.strip():
        raise ValueError("'logo_alt' must be a non-empty string")
    if len(logo_alt) > 120:
        raise ValueError("'logo_alt' must be 120 characters or fewer")
    slides = []
    for index, slide_source in enumerate(slides_source, start=1):
        slide_theme = slide_themes[index - 1]
        slide_pattern = slide_source.get("background_pattern", default_pattern)
        if not isinstance(slide_pattern, str) or slide_pattern not in BACKGROUND_PATTERNS:
            choices = ", ".join(sorted(BACKGROUND_PATTERNS))
            raise ValueError(
                f"Slide {index} 'background_pattern' must be one of: {choices}"
            )
        layout = slide_source.get("layout")
        if layout not in available:
            raise ValueError(f"Slide {index} has unknown layout {layout!r}")
        template = available[layout]
        template_fields = template["fields"]
        supports_footer = any(
            isinstance(field, dict) and field.get("name") == "footer"
            for field in template_fields
        )
        if ("footer" in source or "footer" in slide_source) and not supports_footer:
            raise ValueError(
                f"Slide {index} ({layout}) cannot use a 'footer' attribute because "
                "the layout does not declare a footer field"
            )
        slide_footer = (
            validate_footer(slide_source["footer"], f"Slide {index} 'footer'")
            if "footer" in slide_source
            else None
        )
        slide_logo_position = slide_source.get("logo_position", logo_position)
        template_logo_positions = template.get("logo_slots", [])
        if not isinstance(slide_logo_position, str) or (
            slide_logo_position not in template_logo_positions
            and (logo_source or "logo_position" in slide_source or "logo_position" in source)
        ):
            choices = ", ".join(template_logo_positions)
            raise ValueError(
                f"Slide {index} ({layout}) 'logo_position' must be one of: "
                f"{choices or '(none)'}"
            )
        values = slide_source.get("values", {})
        if not isinstance(values, dict):
            raise ValueError(f"Slide {index} 'values' must be an object")
        if any(not isinstance(name, str) for name in values):
            raise ValueError(f"Slide {index} field names must be strings")
        fields = template["fields"]
        assert isinstance(fields, list)
        known_fields = {str(field["name"]): field for field in fields if isinstance(field, dict)}
        unknown_fields = set(values) - known_fields.keys()
        if unknown_fields:
            names = ", ".join(sorted(map(str, unknown_fields)))
            raise ValueError(f"Slide {index} ({layout}) has unknown field(s): {names}")
        normalized: dict[str, object] = {}
        for name, field in known_fields.items():
            field_type = str(field.get("type", "text"))
            handler = get_field_type(field_type)
            value = values.get(name, handler.empty_value())
            required = field.get("required", True)
            if required and handler.is_empty(value):
                raise ValueError(f"Slide {index} ({layout}) requires '{name}'")
            location = f"Slide {index} ({layout}) field '{name}'"
            normalized[name] = handler.validate(value, field, location=location)
        normalized_slide = {"layout": layout, "values": normalized}
        if "theme" in slide_source:
            normalized_slide["theme"] = slide_theme
        if "background_pattern" in slide_source:
            normalized_slide["background_pattern"] = slide_pattern
        if "logo_position" in slide_source:
            normalized_slide["logo_position"] = slide_logo_position
        if "footer" in slide_source:
            normalized_slide["footer"] = slide_footer
        slides.append(normalized_slide)
    normalized_source = {
        "title": title,
        "theme": theme,
        "size": size,
        "brand": brand,
        "background_pattern": default_pattern,
        "logo": logo_source,
        "logo_position": logo_position,
        "logo_alt": logo_alt,
        "slides": slides,
    }
    if "footer" in source:
        normalized_source["footer"] = presentation_footer
    # The output path controls file generation, not the presentation itself.
    if embedded_logo:
        normalized_source["_embedded_logo"] = embedded_logo
    return normalized_source


def render_source(source: dict) -> str:
    """Build a deck from validated source data, embedding its safe JSON source."""
    normalized = validate_source(source)
    available = {str(template["id"]): template for template in templates()}
    embedded_logo = normalized.get("_embedded_logo", "")

    def logo_for_theme(slide_theme: str) -> str:
        logo_data = (
            embedded_logo.get(slide_theme, "")
            if isinstance(embedded_logo, dict)
            else embedded_logo
        )
        if not logo_data:
            return ""
        return (
            f'<img class="slide-logo" src="{esc(logo_data)}" '
            f'alt="{esc(normalized["logo_alt"])}">'
        )

    slide_patterns = {
        slide.get("background_pattern", normalized["background_pattern"])
        for slide in normalized["slides"]
    }

    def values_for_slide(slide: dict) -> dict[str, object]:
        values = dict(slide["values"])
        if "footer" in slide:
            values["footer"] = slide["footer"]
        elif "footer" in normalized:
            values["footer"] = normalized["footer"]
        return values

    rendered = [
        render_slide(
            available[slide["layout"]],
            values_for_slide(slide),
            theme=slide.get("theme", normalized["theme"]),
            background_pattern=slide.get(
                "background_pattern", normalized["background_pattern"]
            ),
            logo_html=logo_for_theme(slide.get("theme", normalized["theme"])),
            logo_position=slide.get("logo_position", normalized["logo_position"]),
        )
        for slide in normalized["slides"]
    ]
    source_data = dict(normalized)
    embedded_images = []
    for slide_index, slide in enumerate(normalized["slides"]):
        template = available[slide["layout"]]
        for field in template["fields"]:
            if field.get("type") == "image":
                value = slide["values"][field["name"]]
                if value and not value.startswith("data:"):
                    embedded_images.append(
                        {
                            "slide": slide_index,
                            "field": field["name"],
                            "data_uri": render_field("image", value, field),
                        }
                    )
    if embedded_images:
        source_data["_embedded_images"] = embedded_images
    return make_deck(
        normalized["title"],
        normalized["theme"],
        normalized["size"],
        normalized["brand"],
        rendered,
        background_patterns=slide_patterns,
        source_data=source_data,
    )


def css_bundle(
    theme: str,
    size: str,
    brand: str,
    background_patterns: set[str] | None = None,
) -> str:
    theme_files = [theme, *sorted(THEMES - {theme})]
    files = [
        STYLE_DIR / "base.css",
        *(STYLE_DIR / "themes" / f"{theme_name}.css" for theme_name in theme_files),
        STYLE_DIR / "sizes" / f"{size}.css",
        STYLE_DIR / "brands" / f"{brand}.css",
    ]
    selected_patterns = background_patterns or set()
    for pattern in sorted(selected_patterns - {"none"}):
        if pattern not in BACKGROUND_PATTERNS:
            raise ValueError(f"Unknown background pattern {pattern!r}")
        files.append(PATTERN_STYLES_DIR / f"{pattern}.css")
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def browser_runtime() -> str:
    """Return the self-contained navigation, text-fitting, and overflow script."""
    return r'''(() => {
  const slides = [...document.querySelectorAll(".slide")];
  let current = 0;
  const counter = document.getElementById("counter");
  const controls = document.querySelector(".controls");
  const picker = document.getElementById("slide-picker");
  const warning = document.getElementById("fit-warning");
  const tolerance = 1.5;
  let fitRecords = null;
  let resizeFrame = 0;

  const choices = slides.map((slide, index) => {
    const labelElement = slide.querySelector("[data-slide-label]");
    const label = labelElement?.textContent.trim().replace(/\s+/g, " ").slice(0, 80) || `Slide ${index + 1}`;
    const choice = document.createElement("button");
    choice.type = "button";
    choice.className = "slide-choice";
    choice.textContent = `${index + 1}. ${label}`;
    choice.setAttribute("aria-label", `Go to slide ${index + 1}: ${label}`);
    choice.addEventListener("click", () => {
      show(index);
      setPickerOpen(false);
    });
    picker.append(choice);
    return choice;
  });

  function setPickerOpen(open) {
    picker.hidden = !open;
    counter.setAttribute("aria-expanded", String(open));
  }

  function show(index) {
    current = Math.max(0, Math.min(index, slides.length - 1));
    slides.forEach((slide, i) => slide.classList.toggle("active", i === current));
    choices.forEach((choice, i) => choice.setAttribute("aria-current", String(i === current)));
    counter.textContent = `${current + 1} / ${slides.length}`;
  }

  function pixels(value) {
    const parsed = Number.parseFloat(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function fitTargets(group) {
    const targets = [];
    if (group.matches("[data-fit-field]")) targets.push(group);
    targets.push(...group.querySelectorAll("[data-fit-field]"));
    return targets.filter((node) => node.textContent.trim().length > 0);
  }

  function collectFitRecords() {
    return slides.flatMap((slide, slideIndex) => {
      const groups = [...slide.querySelectorAll("[data-fit-group]")];
      if (slide.matches("[data-fit-group]")) groups.unshift(slide);
      return groups.map((group) => {
        const targets = fitTargets(group).map((node) => {
          const base = pixels(getComputedStyle(node).fontSize);
          const requestedMinimum = pixels(node.dataset.fitMin || String(base));
          const minimum = Math.min(base, requestedMinimum || base);
          return { node, base, minimum };
        }).filter((target) => target.base > 0);
        return {
          slide,
          slideIndex,
          group,
          boundary: group.dataset.fitBoundary || "slide-content",
          targets,
        };
      }).filter((record) => record.targets.length > 0);
    });
  }

  function paddedBounds(element) {
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    const left = rect.left + pixels(style.borderLeftWidth) + pixels(style.paddingLeft);
    const right = rect.right - pixels(style.borderRightWidth) - pixels(style.paddingRight);
    const top = rect.top + pixels(style.borderTopWidth) + pixels(style.paddingTop);
    const bottom = rect.bottom - pixels(style.borderBottomWidth) - pixels(style.paddingBottom);
    return { left, right, top, bottom };
  }

  function slideContentBounds(slide) {
    const bounds = paddedBounds(slide);
    const footer = slide.querySelector('[data-fit-boundary="footer"]');
    if (footer && getComputedStyle(footer).display !== "none") {
      const gap = Math.max(8, slide.getBoundingClientRect().height * 0.012);
      bounds.bottom = Math.min(bounds.bottom, footer.getBoundingClientRect().top - gap);
    }
    return bounds;
  }

  function boundsFor(record) {
    const { slide, group, boundary } = record;
    if (boundary === "region") return paddedBounds(group);
    if (boundary === "footer") {
      const bounds = paddedBounds(slide);
      bounds.bottom = group.getBoundingClientRect().bottom;
      return bounds;
    }
    return slideContentBounds(slide);
  }

  function contentBounds(node) {
    const rect = node.getBoundingClientRect();
    const style = getComputedStyle(node);
    const bounds = {
      left: rect.left - pixels(style.marginLeft),
      right: rect.right + pixels(style.marginRight),
      top: rect.top - pixels(style.marginTop),
      bottom: rect.bottom + pixels(style.marginBottom),
    };
    if (node.scrollWidth > node.clientWidth + tolerance) {
      bounds.right = Math.max(bounds.right, rect.left + node.clientLeft + node.scrollWidth);
    }
    if (node.scrollHeight > node.clientHeight + tolerance) {
      bounds.bottom = Math.max(bounds.bottom, rect.top + node.clientTop + node.scrollHeight);
    }
    return bounds;
  }

  function overflows(bounds, region) {
    return bounds.left < region.left - tolerance
      || bounds.right > region.right + tolerance
      || bounds.top < region.top - tolerance
      || bounds.bottom > region.bottom + tolerance;
  }

  function groupFailures(record) {
    const region = boundsFor(record);
    return record.targets
      .map((target) => ({ ...target, bounds: contentBounds(target.node) }))
      .filter((target) => overflows(target.bounds, region));
  }

  function applyScale(record, scale) {
    for (const target of record.targets) {
      const size = Math.max(target.minimum, target.base * scale);
      target.node.style.fontSize = `${size}px`;
    }
  }

  function fitRecord(record) {
    applyScale(record, 1);
    if (groupFailures(record).length === 0) return null;

    applyScale(record, 0);
    if (groupFailures(record).length > 0) return overflowReport(record);

    let fitting = 0;
    let overflowing = 1;
    for (let attempt = 0; attempt < 12; attempt += 1) {
      const middle = (fitting + overflowing) / 2;
      applyScale(record, middle);
      if (groupFailures(record).length === 0) fitting = middle;
      else overflowing = middle;
    }
    applyScale(record, fitting);
    return null;
  }

  function overflowReport(record) {
    const failures = groupFailures(record);
    const fields = new Set();
    let excess = 0;
    let minimumSize = Infinity;
    const region = boundsFor(record);

    for (const failure of failures) {
      const field = failure.node.dataset.fitField || "text";
      const listItems = ["UL", "OL"].includes(failure.node.tagName)
        ? [...failure.node.children].filter((item) => overflows(contentBounds(item), region))
        : [];
      if (listItems.length > 0) {
        listItems.forEach((item) => {
          const itemIndex = [...failure.node.children].indexOf(item) + 1;
          fields.add(`${field}, item ${itemIndex}`);
        });
      } else {
        fields.add(field);
      }
      excess = Math.max(
        excess,
        region.left - failure.bounds.left,
        failure.bounds.right - region.right,
        region.top - failure.bounds.top,
        failure.bounds.bottom - region.bottom,
        0,
      );
      minimumSize = Math.min(minimumSize, failure.minimum);
    }

    const layout = record.slide.className.split(/\s+/)
      .find((className) => className.startsWith("layout-"))?.slice(7) || "unknown layout";
    const fieldList = [...fields].slice(0, 5).join(", ");
    const more = fields.size > 5 ? `, and ${fields.size - 5} more` : "";
    return `Slide ${record.slideIndex + 1} (${layout}) — ${fieldList}${more}: exceeds its fit area by about ${Math.ceil(excess)} px at the minimum font size (${Math.floor(minimumSize)} px). Shorten the content or split it across slides.`;
  }

  function imageReports(slide, slideIndex) {
    const layout = slide.className.split(/\s+/)
      .find((className) => className.startsWith("layout-"))?.slice(7) || "unknown layout";
    const reports = [];
    for (const image of slide.querySelectorAll("img")) {
      const field = image.dataset.fitImageField || "image";
      if (!image.complete || image.naturalWidth === 0) {
        reports.push(`Slide ${slideIndex + 1} (${layout}) — ${field}: image failed to load.`);
        continue;
      }
      const region = image.closest("[data-fit-image-region]");
      if (region && overflows(contentBounds(image), paddedBounds(region))) {
        reports.push(`Slide ${slideIndex + 1} (${layout}) — ${field}: rendered image exceeds its image area.`);
      }
    }
    return reports;
  }

  function displayWarnings(reports) {
    warning.replaceChildren();
    warning.hidden = reports.length === 0;
    if (reports.length === 0) return;

    const heading = document.createElement("strong");
    heading.textContent = "Some slide content still overflows:";
    const list = document.createElement("ul");
    for (const report of reports) {
      const item = document.createElement("li");
      item.textContent = report;
      list.append(item);
    }
    warning.append(heading, list);
  }

  function fitAllSlides() {
    if (!fitRecords) fitRecords = collectFitRecords();
    const reports = [];
    for (const slide of slides) {
      const wasActive = slide.classList.contains("active");
      if (!wasActive) slide.classList.add("active");
      const slideRecords = fitRecords
        .filter((item) => item.slide === slide)
        .sort((left, right) => Number(right.boundary === "footer") - Number(left.boundary === "footer"));
      for (const record of slideRecords) {
        const report = fitRecord(record);
        if (report) reports.push(report);
      }
      reports.push(...imageReports(slide, slides.indexOf(slide)));
      if (!wasActive) slide.classList.remove("active");
    }
    displayWarnings(reports);
  }

  function setPickerOpenFromControls(event) {
    if (event.target.closest("button")) return;
    setPickerOpen(picker.hidden);
  }

  controls.addEventListener("click", setPickerOpenFromControls);
  document.addEventListener("click", (event) => {
    if (picker.hidden || picker.contains(event.target)) return;
    if (controls.contains(event.target) && !event.target.closest("button")) return;
    setPickerOpen(false);
  });
  counter.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      setPickerOpen(picker.hidden);
    }
  });
  document.getElementById("previous").addEventListener("click", () => show(current - 1));
  document.getElementById("next").addEventListener("click", () => show(current + 1));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !picker.hidden) { setPickerOpen(false); return; }
    if (["ArrowRight", "PageDown", " "].includes(event.key)) { event.preventDefault(); show(current + 1); }
    if (["ArrowLeft", "PageUp"].includes(event.key)) { event.preventDefault(); show(current - 1); }
    if (event.key === "Home") show(0);
    if (event.key === "End") show(slides.length - 1);
  });

  show(0);
  const fontsReady = document.fonts?.ready || Promise.resolve();
  const imagesReady = Promise.all([...document.images].map((image) => (
    typeof image.decode === "function" ? image.decode().catch(() => undefined) : Promise.resolve()
  )));
  Promise.all([fontsReady, imagesReady]).then(fitAllSlides);
  window.addEventListener("resize", () => {
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(fitAllSlides);
  });
})();'''


def make_deck(
    title: str,
    theme: str,
    size: str,
    brand: str,
    slides: list[str],
    *,
    background_patterns: set[str] | None = None,
    source_data: dict | None = None,
) -> str:
    style = css_bundle(theme, size, brand, background_patterns)
    runtime = browser_runtime()
    title_html = esc(title)
    slides_html = "\n".join(slides)
    source_html = ""
    if source_data is not None:
        source_json = json.dumps(source_data, ensure_ascii=False).replace("<", "\\u003c")
        source_html = f'  <script type="application/json" id="presentation-source">{source_json}</script>\n'
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title_html}</title>
  <style>\n{style}\n</style>
</head>
<body data-theme="{esc(theme)}" data-brand="{esc(brand)}">
  <main class="deck" aria-label="{title_html}">
{slides_html}
  </main>
  {source_html}  <nav class="controls" aria-label="Presentation controls">
    <button type="button" id="previous" aria-label="Previous slide"><span aria-hidden="true">←</span></button>
    <span id="counter" role="button" tabindex="0" aria-label="Choose a slide" aria-haspopup="true" aria-expanded="false" aria-controls="slide-picker" aria-live="polite"></span>
    <button type="button" id="next" aria-label="Next slide"><span aria-hidden="true">→</span></button>
    <div id="slide-picker" class="slide-picker" role="group" aria-label="Choose a slide" hidden></div>
  </nav>
  <aside id="fit-warning" class="fit-warning" role="alert" aria-live="assertive" hidden></aside>
  <script>{runtime}</script>
</body>
</html>
'''


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a self-contained HTML slide presentation from JSON.")
    parser.add_argument("source", type=Path, help="JSON file describing the presentation")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output HTML path (overrides JSON 'output'; defaults to the source filename with .html)",
    )
    args = parser.parse_args()
    source_path = args.source.expanduser()
    try:
        source = json.loads(source_path.read_text(encoding="utf-8"))
        deck = render_source(source)
        if args.output:
            output = args.output.expanduser()
        elif "output" in source:
            configured_output = Path(source["output"]).expanduser()
            output = (
                configured_output
                if configured_output.is_absolute()
                else source_path.parent / configured_output
            )
        else:
            output = source_path.with_suffix(".html")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(deck, encoding="utf-8")
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"Could not create presentation: {error}", file=sys.stderr)
        return 1
    print(f"\nCreated {output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
