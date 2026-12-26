"""Offline integrity checks for the generated EN/TR landing pages.

Verifies the committed output of ``site/src/build.py``: no unresolved
``{{placeholder}}`` tokens, every local ``assets/`` / ``media/`` reference
exists on disk, and both language versions expose the same element IDs.
"""

import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PAGES = {
    "en": SITE / "index.html",
    "tr": SITE / "tr" / "index.html",
}

# Sections and anchors every landing page must keep.
REQUIRED_IDS = {
    "main", "problem", "how", "speed", "replay", "reach", "platforms",
    "watch-h", "pixels-h", "compare", "numbers", "why", "roadmap",
    "connect", "trust", "install",
}

ID_RE = re.compile(r'\bid="([^"]+)"')
REF_RE = re.compile(r'\b(?:href|src)="([^"]+)"')
TOKEN_RE = re.compile(r"\{\{[^}]*\}\}")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _local_asset_paths(page: Path):
    """Yield resolved on-disk paths for local assets/media references."""
    for ref in REF_RE.findall(_read(page)):
        parts = urlsplit(ref)
        if parts.scheme or parts.netloc:
            continue
        path = parts.path
        if not path or path.startswith("#"):
            continue
        if path.startswith("/"):
            candidate = SITE / path.lstrip("/")
        else:
            candidate = page.parent / path
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(SITE.resolve())
        except ValueError:
            continue
        if rel.parts and rel.parts[0] in ("assets", "media"):
            yield ref, resolved


class SiteBuildTest(unittest.TestCase):
    def test_pages_have_no_unresolved_template_tokens(self):
        for lang, page in PAGES.items():
            with self.subTest(lang=lang):
                tokens = TOKEN_RE.findall(_read(page))
                self.assertEqual(tokens, [], f"{page.relative_to(ROOT)} has unresolved: {tokens}")

    def test_local_asset_references_exist(self):
        for lang, page in PAGES.items():
            refs = list(_local_asset_paths(page))
            with self.subTest(lang=lang):
                self.assertTrue(refs, f"{page.relative_to(ROOT)} references no local assets")
                missing = [
                    f"{ref} -> {path.relative_to(ROOT)}"
                    for ref, path in refs
                    if not path.is_file()
                ]
                self.assertEqual(missing, [], f"missing assets in {page.relative_to(ROOT)}")

    def test_pages_have_matching_element_ids(self):
        ids_by_lang = {
            lang: set(ID_RE.findall(_read(page)))
            for lang, page in PAGES.items()
        }
        self.assertEqual(
            ids_by_lang["en"], ids_by_lang["tr"],
            f"EN/TR IDs differ: only EN={sorted(ids_by_lang['en'] - ids_by_lang['tr'])}, "
            f"only TR={sorted(ids_by_lang['tr'] - ids_by_lang['en'])}",
        )
        missing = REQUIRED_IDS - ids_by_lang["en"]
        self.assertEqual(missing, set(), f"missing required IDs: {sorted(missing)}")


if __name__ == "__main__":
    unittest.main()
