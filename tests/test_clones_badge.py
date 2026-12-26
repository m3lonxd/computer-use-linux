"""Offline unit tests for cumulative GitHub clones badge maintenance."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / ".github/scripts/update_clones_badge.py"
BADGE_URL = (
    "https://img.shields.io/endpoint?url="
    "https%3A%2F%2Fraw.githubusercontent.com%2Fomerdeb%2Fcomputer-use-linux%2Fbadges%2Fclones.json"
    "&style=flat-square&color=1b5ea8"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("update_clones_badge", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


badge = _load_module()


class ClonesBadgeTest(unittest.TestCase):
    def test_format_compact(self):
        cases = {
            0: "0",
            3: "3",
            999: "999",
            1000: "1k",
            1100: "1.1k",
            12400: "12.4k",
            999949: "999.9k",
            999950: "1M",
            1500000: "1.5M",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(badge.format_compact(value), expected)
        with self.assertRaises(ValueError):
            badge.format_compact(-1)

    def test_merge_idempotent_and_rolling_window(self):
        first_payload = {
            "count": 12,
            "uniques": 5,
            "clones": [
                {"timestamp": "2026-12-01T00:00:00Z", "count": 4, "uniques": 2},
                {"timestamp": "2026-12-02T00:00:00Z", "count": 8, "uniques": 3},
            ],
        }
        history = badge.merge_clones_history(None, first_payload, "2026-12-03T00:00:00Z")
        self.assertEqual(history["totals"], {"uniques": 5, "count": 12})
        self.assertEqual(list(history["days"].keys()), ["2026-12-01", "2026-12-02"])

        # Re-running with the same payload must not double counts.
        again = badge.merge_clones_history(history, first_payload, "2026-12-03T01:00:00Z")
        self.assertEqual(again["totals"], {"uniques": 5, "count": 12})
        self.assertEqual(again["days"], history["days"])

        # Rolling window drops 2026-12-01, lowers 2026-12-02, adds 2026-12-16:
        # old days stay, lower incoming count does not regress, higher count updates.
        second_payload = {
            "clones": [
                {"timestamp": "2026-12-02T00:00:00Z", "count": 5, "uniques": 1},
                {"timestamp": "2026-12-16T00:00:00Z", "count": 10, "uniques": 6},
            ]
        }
        merged = badge.merge_clones_history(again, second_payload, "2026-12-16T03:17:00Z")
        self.assertEqual(merged["days"]["2026-12-01"], {"count": 4, "uniques": 2})
        self.assertEqual(merged["days"]["2026-12-02"], {"count": 8, "uniques": 3})
        self.assertEqual(merged["days"]["2026-12-16"], {"count": 10, "uniques": 6})
        self.assertEqual(merged["totals"], {"uniques": 11, "count": 22})

        # Same-day higher count advances cleanly.
        higher_payload = {
            "clones": [
                {"timestamp": "2026-12-16T00:00:00Z", "count": 15, "uniques": 9},
            ]
        }
        advanced = badge.merge_clones_history(merged, higher_payload, "2026-12-16T12:00:00Z")
        self.assertEqual(advanced["days"]["2026-12-16"], {"count": 15, "uniques": 9})
        self.assertEqual(advanced["totals"], {"uniques": 14, "count": 27})

    def test_update_badge_dir_pending_to_numeric_and_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            badge_dir = Path(tmp)
            (badge_dir / "clones.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "label": "Clones",
                        "message": "pending",
                        "color": "1b5ea8",
                        "cacheSeconds": 3600,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            payload = {
                "clones": [
                    {"timestamp": "2026-12-20T00:00:00Z", "count": 1200, "uniques": 1100},
                ]
            }
            updated, history = badge.update_badge_dir(
                badge_dir, payload, now_iso="2026-12-26T03:17:00Z"
            )
            self.assertTrue(updated)
            self.assertEqual(history["totals"], {"uniques": 1100, "count": 1200})

            clones_badge = json.loads((badge_dir / "clones.json").read_text(encoding="utf-8"))
            total_badge = json.loads((badge_dir / "clones-total.json").read_text(encoding="utf-8"))
            self.assertEqual(clones_badge["schemaVersion"], 1)
            self.assertEqual(clones_badge["label"], "Clones")
            self.assertEqual(clones_badge["message"], "1.1k")
            self.assertEqual(total_badge["message"], "1.2k")

            updated_again, history_again = badge.update_badge_dir(
                badge_dir, payload, now_iso="2026-12-27T03:17:00Z"
            )
            self.assertFalse(updated_again)
            self.assertEqual(history_again["updated_at"], "2026-12-26T03:17:00Z")

    def test_cli_input_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            payload_path = tmp_path / "payload.json"
            badge_dir = tmp_path / "badges"
            payload_path.write_text(
                json.dumps(
                    {
                        "clones": [
                            {"timestamp": "2026-12-25T00:00:00Z", "count": 42, "uniques": 17},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            rc = badge.main(
                [
                    "--repo",
                    "omerdeb/computer-use-linux",
                    "--badge-dir",
                    str(badge_dir),
                    "--input-json",
                    str(payload_path),
                ]
            )
            self.assertEqual(rc, 0)
            clones_badge = json.loads((badge_dir / "clones.json").read_text(encoding="utf-8"))
            history = json.loads((badge_dir / "clones-history.json").read_text(encoding="utf-8"))
            self.assertEqual(clones_badge["message"], "17")
            self.assertEqual(history["totals"], {"uniques": 17, "count": 42})

    def test_readme_badges_present(self):
        for name in ("README.md", "README.tr.md"):
            with self.subTest(readme=name):
                content = (ROOT / name).read_text(encoding="utf-8")
                self.assertIn(BADGE_URL, content)
                self.assertIn("clones-history.json", content)


if __name__ == "__main__":
    unittest.main()
