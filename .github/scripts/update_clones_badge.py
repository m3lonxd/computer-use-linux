#!/usr/bin/env python3
"""Fetch GitHub clone traffic and maintain cumulative Shields.io badge JSON files."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
API_VERSION = "2022-11-28"


def format_compact(count: int) -> str:
    """Format a non-negative integer compactly (e.g. 999 -> '999', 1100 -> '1.1k')."""
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError("count must be an int")
    if count < 0:
        raise ValueError("count must be non-negative")
    if count < 1000:
        return str(count)
    if count < 999_950:
        text = f"{round(count / 1000, 1):.1f}".rstrip("0").rstrip(".")
        return f"{text}k"
    text = f"{round(count / 1_000_000, 1):.1f}".rstrip("0").rstrip(".")
    return f"{text}M"


def normalize_day_key(timestamp: str) -> str:
    """Normalize an ISO-8601 UTC timestamp or YYYY-MM-DD string to YYYY-MM-DD."""
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).date().isoformat()


def _parse_existing_days(existing: dict[str, Any] | None) -> dict[str, dict[str, int]]:
    if not isinstance(existing, dict):
        return {}
    raw_days = existing.get("days")
    if not isinstance(raw_days, dict):
        return {}
    days: dict[str, dict[str, int]] = {}
    for key, value in raw_days.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        day = normalize_day_key(key)
        count = int(value.get("count", 0))
        uniques = int(value.get("uniques", 0))
        if count < 0 or uniques < 0:
            raise ValueError(f"negative clone count for day {day}")
        days[day] = {"count": count, "uniques": uniques}
    return days


def merge_clones_history(
    existing: dict[str, Any] | None,
    api_payload: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """Merge GitHub traffic clones payload into cumulative per-day history."""
    days = _parse_existing_days(existing)
    entries = api_payload.get("clones", [])
    if not isinstance(entries, list):
        raise ValueError("api_payload['clones'] must be a list")

    for entry in entries:
        if not isinstance(entry, dict) or "timestamp" not in entry:
            continue
        day = normalize_day_key(str(entry["timestamp"]))
        count = int(entry.get("count", 0))
        uniques = int(entry.get("uniques", 0))
        if count < 0 or uniques < 0:
            raise ValueError(f"negative clone count in payload for day {day}")
        prev = days.get(day, {"count": 0, "uniques": 0})
        days[day] = {
            "count": max(prev["count"], count),
            "uniques": max(prev["uniques"], uniques),
        }

    sorted_days = {day: days[day] for day in sorted(days)}
    totals = {
        "uniques": sum(entry["uniques"] for entry in sorted_days.values()),
        "count": sum(entry["count"] for entry in sorted_days.values()),
    }
    return {
        "schema_version": 1,
        "updated_at": now_iso,
        "totals": totals,
        "days": sorted_days,
    }


def build_shields_badge(
    label: str,
    count: int,
    color: str = "1b5ea8",
    cache_seconds: int = 3600,
) -> dict[str, Any]:
    """Build a Shields.io endpoint JSON payload."""
    return {
        "schemaVersion": 1,
        "label": label,
        "message": format_compact(count),
        "color": color,
        "cacheSeconds": cache_seconds,
    }


def fetch_traffic_clones(
    repo: str,
    token: str,
    api_base: str = "https://api.github.com",
) -> dict[str, Any]:
    """Fetch GET /repos/{repo}/traffic/clones from the GitHub REST API."""
    if not REPO_RE.match(repo):
        raise ValueError(f"invalid repository name: {repo!r}")
    if not token:
        raise ValueError("missing GitHub token")

    url = f"{api_base.rstrip('/')}/repos/{repo}/traffic/clones"
    request = Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "computer-use-linux-clones-badge",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise RuntimeError(
                f"GitHub API returned HTTP {exc.code} for {url}. "
                "TRAFFIC_TOKEN requires repository 'Administration: Read' "
                "(fine-grained PAT) or 'repo' (classic PAT)."
            ) from exc
        raise RuntimeError(f"GitHub API returned HTTP {exc.code} for {url}") from exc
    except URLError as exc:
        raise RuntimeError(f"failed to reach GitHub API {url}: {exc.reason}") from exc


def _read_json_if_exists(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def update_badge_dir(
    badge_dir: Path,
    api_payload: dict[str, Any],
    now_iso: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Update clones-history.json, clones.json, and clones-total.json in badge_dir."""
    if now_iso is None:
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    history_path = badge_dir / "clones-history.json"
    clones_path = badge_dir / "clones.json"
    total_path = badge_dir / "clones-total.json"

    existing_history = _read_json_if_exists(history_path)
    existing_clones = _read_json_if_exists(clones_path)
    existing_total = _read_json_if_exists(total_path)

    history = merge_clones_history(existing_history, api_payload, now_iso)
    clones_badge = build_shields_badge("Clones", history["totals"]["uniques"])
    total_badge = build_shields_badge("Total Clones", history["totals"]["count"])

    existing_days = existing_history.get("days") if isinstance(existing_history, dict) else None
    existing_totals = existing_history.get("totals") if isinstance(existing_history, dict) else None
    unchanged = (
        existing_history is not None
        and existing_days == history["days"]
        and existing_totals == history["totals"]
        and existing_clones == clones_badge
        and existing_total == total_badge
    )
    if unchanged:
        return False, existing_history

    badge_dir.mkdir(parents=True, exist_ok=True)
    _write_json(history_path, history)
    _write_json(clones_path, clones_badge)
    _write_json(total_path, total_badge)
    return True, history


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="GitHub repository in owner/name format (default: $GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--badge-dir",
        type=Path,
        required=True,
        help="Directory holding clones.json, clones-total.json, and clones-history.json",
    )
    parser.add_argument(
        "--token-env",
        default="TRAFFIC_TOKEN",
        help="Environment variable containing the GitHub PAT (default: TRAFFIC_TOKEN)",
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        default=None,
        help="Read clones API payload from a local JSON file instead of GitHub API",
    )
    args = parser.parse_args(argv)

    if args.input_json is not None:
        api_payload = json.loads(args.input_json.read_text(encoding="utf-8"))
    else:
        token = os.environ.get(args.token_env, "").strip()
        if not token:
            print(
                f"error: {args.token_env} is not set. "
                "Create a fine-grained PAT with repository permission 'Administration: Read' "
                f"and expose it via {args.token_env}.",
                file=sys.stderr,
            )
            return 1
        if not args.repo:
            print("error: --repo or GITHUB_REPOSITORY must be set.", file=sys.stderr)
            return 1
        api_payload = fetch_traffic_clones(args.repo, token)

    updated, history = update_badge_dir(args.badge_dir, api_payload)
    print(
        f"updated={str(updated).lower()} "
        f"uniques={history['totals']['uniques']} "
        f"count={history['totals']['count']} "
        f"days={len(history['days'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
