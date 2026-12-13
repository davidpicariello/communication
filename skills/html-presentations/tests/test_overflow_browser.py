import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.create import render_source


BROWSER = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")


@unittest.skipUnless(BROWSER, "Chromium is not installed; skipping browser overflow test")
class BrowserOverflowTests(unittest.TestCase):
    def test_mixed_slide_themes_apply_matching_brand_palettes(self):
        source = {
            "title": "Mixed theme browser test",
            "theme": "light",
            "brand": "google",
            "size": "widescreen",
            "slides": [
                {
                    "layout": "title",
                    "values": {"title": "Light slide"},
                },
                {
                    "layout": "title",
                    "theme": "dark",
                    "values": {"title": "Dark slide"},
                },
            ],
        }
        deck = render_source(source)
        probe_script = r"""
<script>
window.addEventListener("load", () => setTimeout(() => {
  const slides = [...document.querySelectorAll(".slide")];
  document.body.dataset.themeProbe = JSON.stringify(slides.map((slide) => {
    const style = getComputedStyle(slide);
    return {
      theme: slide.dataset.theme,
      background: style.backgroundColor,
      foreground: style.color,
      accent: style.getPropertyValue("--accent").trim()
    };
  }));
}, 100));
</script>
"""
        deck = deck.replace("</body>", f"{probe_script}</body>")

        with tempfile.TemporaryDirectory(dir=REPOSITORY_ROOT, prefix=".mixed-theme-browser-test-") as directory:
            deck_path = Path(directory) / "mixed-themes.html"
            deck_path.write_text(deck, encoding="utf-8")
            result = subprocess.run(
                [
                    BROWSER,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=5000",
                    "--window-size=1280,720",
                    "--dump-dom",
                    deck_path.as_uri(),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        probe_match = re.search(r'data-theme-probe="([^"]+)"', result.stdout)
        self.assertIsNotNone(probe_match, result.stdout[-4000:])
        probe = json.loads(html.unescape(probe_match.group(1)))
        self.assertEqual(probe[0], {
            "theme": "light",
            "background": "rgb(255, 255, 255)",
            "foreground": "rgb(32, 33, 36)",
            "accent": "#1a73e8",
        })
        self.assertEqual(probe[1], {
            "theme": "dark",
            "background": "rgb(32, 33, 36)",
            "foreground": "rgb(232, 234, 237)",
            "accent": "#8ab4f8",
        })

    def test_background_patterns_render_behind_slide_content(self):
        patterns = [
            "none",
            "wash",
            "edge-panel",
            "corner-arc",
            "angled-edge",
            "modular-blocks",
            "folded-ribbon",
            "overlapping-discs",
        ]
        source = {
            "title": "Background pattern browser test",
            "brand": "default",
            "size": "widescreen",
            "slides": [
                {
                    "layout": "title",
                    "background_pattern": pattern,
                    "values": {"title": pattern.replace("-", " ").title()},
                }
                for pattern in patterns
            ],
        }
        deck = render_source(source)
        probe_script = r"""
<script>
window.addEventListener("load", () => setTimeout(() => {
  const results = [...document.querySelectorAll(".slide")].map((slide) => {
    const layer = getComputedStyle(slide, "::before");
    return {
      pattern: slide.dataset.backgroundPattern,
      display: layer.display,
      background: layer.backgroundImage,
      contentZ: getComputedStyle(slide.firstElementChild).zIndex
    };
  });
  document.body.dataset.patternProbe = JSON.stringify(results);
}, 100));
</script>
"""
        deck = deck.replace("</body>", f"{probe_script}</body>")

        with tempfile.TemporaryDirectory(dir=REPOSITORY_ROOT, prefix=".pattern-browser-test-") as directory:
            deck_path = Path(directory) / "patterns.html"
            deck_path.write_text(deck, encoding="utf-8")
            result = subprocess.run(
                [
                    BROWSER,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=5000",
                    "--window-size=1280,720",
                    "--dump-dom",
                    deck_path.as_uri(),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        probe_match = re.search(r'data-pattern-probe="([^"]+)"', result.stdout)
        self.assertIsNotNone(probe_match, result.stdout[-4000:])
        probe = json.loads(html.unescape(probe_match.group(1)))
        self.assertEqual([item["pattern"] for item in probe], patterns)
        self.assertEqual(probe[0]["display"], "none")
        for item in probe[1:]:
            with self.subTest(pattern=item["pattern"]):
                self.assertNotEqual(item["display"], "none")
                self.assertNotEqual(item["background"], "none")
                self.assertGreater(int(item["contentZ"]), 0)

    def test_wrapped_bullets_fit_and_report_residual_overflow_after_resize(self):
        short_bullets = [
            "12345678911234567892123456789312345678941234567895 12345678961234",
            "12345678911234567892123456789312345678941234567895 12345678961234",
            "C",
        ]
        shrinkable_bullets = [
            f"Topic {index}: " + ("Planning protects people and prioritizes clear crossings. " * 2)
            for index in range(1, 6)
        ]
        overflowing_bullets = [
            f"Bullet {index}: " + ("Planning protects people and prioritizes clear crossings. " * 2)
            for index in range(1, 13)
        ]
        source = {
            "title": "Overflow browser test",
            "brand": "default",
            "size": "widescreen",
            "slides": [
                {"layout": "text-bullets", "values": {"title": "Short list", "bullets": short_bullets}},
                {"layout": "text-bullets", "values": {"title": "Fit wrapped rows", "bullets": shrinkable_bullets}},
                {"layout": "text-bullets", "values": {"title": "Unavoidable overflow", "bullets": overflowing_bullets}},
            ],
        }
        deck = render_source(source)
        resize_probe = r"""
<script>
window.addEventListener("load", () => setTimeout(() => {
  const deck = document.querySelector(".deck");
  const lists = [...document.querySelectorAll(".layout-text-bullets .bullet-list")];
  const initial = lists.map((list) => Number.parseFloat(getComputedStyle(list).fontSize));
  deck.style.width = "520px";
  window.dispatchEvent(new Event("resize"));
  requestAnimationFrame(() => requestAnimationFrame(() => {
    document.body.dataset.resizeProbe = JSON.stringify({
      initial,
      after: Number.parseFloat(getComputedStyle(lists[1]).fontSize),
      warning: document.getElementById("fit-warning").textContent
    });
  }));
}, 100));
</script>
"""
        deck = deck.replace("</body>", f"{resize_probe}</body>")

        with tempfile.TemporaryDirectory(dir=REPOSITORY_ROOT, prefix=".overflow-browser-test-") as directory:
            deck_path = Path(directory) / "overflow-test.html"
            deck_path.write_text(deck, encoding="utf-8")
            result = subprocess.run(
                [
                    BROWSER,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=5000",
                    "--window-size=1280,720",
                    "--dump-dom",
                    deck_path.as_uri(),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout
        probe_match = re.search(r'data-resize-probe="([^"]+)"', output)
        self.assertIsNotNone(probe_match, output[-4000:])
        probe = json.loads(html.unescape(probe_match.group(1)))
        list_sizes = probe["initial"]
        self.assertEqual(len(list_sizes), 3)
        self.assertAlmostEqual(list_sizes[0], 26)
        self.assertGreater(list_sizes[1], 17)
        self.assertLess(list_sizes[1], 26)
        self.assertAlmostEqual(list_sizes[2], 17)
        self.assertIn("Slide 3 (text-bullets)", output)
        self.assertRegex(output, r"bullets, item \d+")
        self.assertIn("Shorten the content or split it across slides.", output)

        self.assertGreater(probe["initial"][1], probe["after"])
        self.assertGreaterEqual(probe["after"], 17)

    def test_image_stays_within_its_declared_cell_and_outside_copy(self):
        source = {
            "title": "Image region browser test",
            "brand": "default",
            "size": "widescreen",
            "slides": [
                {
                    "layout": "image-text",
                    "values": {
                        "title": "A clear image and explanation",
                        "image": "assets/stop-sign.svg",
                        "alt": "A stop sign",
                        "content": "Clear visual guidance supports safer, more predictable streets.",
                    },
                }
            ],
        }
        deck = render_source(source)
        probe_script = r"""
<script>
window.addEventListener("load", () => setTimeout(() => {
  const image = document.querySelector(".image-text img");
  const region = image.closest("[data-fit-image-region]");
  const copy = document.querySelector(".image-text-copy");
  const imageRect = image.getBoundingClientRect();
  const regionRect = region.getBoundingClientRect();
  const copyRect = copy.getBoundingClientRect();
  document.body.dataset.imageProbe = JSON.stringify({
    loaded: image.complete && image.naturalWidth > 0,
    inside: imageRect.left >= regionRect.left - 1
      && imageRect.right <= regionRect.right + 1
      && imageRect.top >= regionRect.top - 1
      && imageRect.bottom <= regionRect.bottom + 1,
    separated: imageRect.right <= copyRect.left + 1
      || copyRect.right <= imageRect.left + 1,
    warning: document.getElementById("fit-warning").textContent
  });
}, 100));
</script>
"""
        deck = deck.replace("</body>", f"{probe_script}</body>")

        with tempfile.TemporaryDirectory(dir=REPOSITORY_ROOT, prefix=".image-region-browser-test-") as directory:
            deck_path = Path(directory) / "image-region-test.html"
            deck_path.write_text(deck, encoding="utf-8")
            result = subprocess.run(
                [
                    BROWSER,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=5000",
                    "--window-size=1280,720",
                    "--dump-dom",
                    deck_path.as_uri(),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        probe_match = re.search(r'data-image-probe="([^"]+)"', result.stdout)
        self.assertIsNotNone(probe_match, result.stdout[-4000:])
        probe = json.loads(html.unescape(probe_match.group(1)))
        self.assertTrue(probe["loaded"])
        self.assertTrue(probe["inside"])
        self.assertTrue(probe["separated"])
        self.assertNotIn("image exceeds its image area", probe["warning"])


if __name__ == "__main__":
    unittest.main()
