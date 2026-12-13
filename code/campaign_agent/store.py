"""Read-only access to the challenge dataset.

Every SQLite table and CSV is loaded once into memory and indexed by the keys the
agent joins on (case, scope, delivery, ad). Nothing here applies the `as_of` cutoff;
that rule lives in `facts.py`, so the raw records stay available for citations.
"""
from __future__ import annotations

import csv
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

TABLES = {
    "ads": "ads",
    "ad_limits": "ad_limits",
    "ab_tests": "ab_tests",
    "case_scopes": "case_scopes",
    "delivery_report": "delivery_report",
    "outcome_reports": "outcome_reports",
    "secondary_reports": "secondary_reports",
    "video_segment_metrics": "video_segment_metrics",
}


def _read_table(path: Path, table: str) -> list[dict]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]
    finally:
        con.close()


def _group(rows: list[dict], key: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


@dataclass
class DataStore:
    """All dataset records, indexed for the joins the problem statement describes."""

    root: Path
    tables: dict[str, list[dict]] = field(default_factory=dict)

    @classmethod
    def load(cls, root: Path) -> "DataStore":
        store = cls(root=root)
        for name, table in TABLES.items():
            store.tables[name] = _read_table(root / f"{name}.sqlite", table)
        return store

    # ---- requests and briefs -------------------------------------------------
    def requests(self, sample: bool = False) -> list[dict]:
        name = "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
        with open(self.root / name, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def sample_answers(self) -> dict[str, dict]:
        with open(self.root / "sample_output.csv", newline="", encoding="utf-8") as fh:
            return {r["case_id"]: r for r in csv.DictReader(fh)}

    @cached_property
    def briefs(self) -> dict[str, str]:
        """Campaign brief markdown keyed by campaign ID (read from the brief's own ID line)."""
        out = {}
        for path in sorted((self.root / "campaign_briefs").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for token in text.split("`"):
                if token.startswith("campaign_"):
                    out[token] = text
                    break
        return out

    # ---- indexes --------------------------------------------------------------
    @cached_property
    def ads(self) -> dict[str, dict]:
        return {r["ad_id"]: r for r in self.tables["ads"]}

    @cached_property
    def scopes(self) -> dict[str, dict]:
        return {r["scope_id"]: r for r in self.tables["case_scopes"]}

    @cached_property
    def scopes_by_case(self) -> dict[str, list[dict]]:
        return _group([r for r in self.tables["case_scopes"] if r["case_id"]], "case_id")

    @cached_property
    def deliveries(self) -> dict[str, dict]:
        return {r["delivery_id"]: r for r in self.tables["delivery_report"]}

    @cached_property
    def deliveries_by_scope(self) -> dict[str, list[dict]]:
        return _group(self.tables["delivery_report"], "scope_id")

    @cached_property
    def deliveries_by_ad(self) -> dict[str, list[dict]]:
        return _group(self.tables["delivery_report"], "ad_id")

    @cached_property
    def outcomes_by_delivery(self) -> dict[str, list[dict]]:
        return _group(self.tables["outcome_reports"], "delivery_id")

    @cached_property
    def secondaries_by_delivery(self) -> dict[str, list[dict]]:
        return _group(self.tables["secondary_reports"], "delivery_id")

    @cached_property
    def secondary_by_id(self) -> dict[str, dict]:
        return {r["report_id"]: r for r in self.tables["secondary_reports"]}

    @cached_property
    def limits_by_scope(self) -> dict[str, list[dict]]:
        return _group(self.tables["ad_limits"], "scope_id")

    @cached_property
    def ab_by_delivery(self) -> dict[str, list[dict]]:
        return _group(self.tables["ab_tests"], "delivery_id")

    @cached_property
    def ab_by_comparison(self) -> dict[str, list[dict]]:
        return _group(self.tables["ab_tests"], "comparison_id")

    @cached_property
    def segments_by_delivery(self) -> dict[str, list[dict]]:
        return _group(self.tables["video_segment_metrics"], "delivery_id")

    @cached_property
    def peer_ads(self) -> list[dict]:
        return [r for r in self.tables["ads"] if r["ad_source"] == "peer"]

    def media_files(self, ad_id: str) -> list[Path]:
        """The ad's media files in order. A carousel lists one file per line of `media_path`.
        A path that leaves the dataset folder is dropped; a missing file is kept for the caller to report."""
        ad = self.ads.get(ad_id)
        if not ad or not ad["media_path"]:
            return []
        root = self.root.resolve()
        paths = [(self.root / rel.strip()).resolve() for rel in ad["media_path"].splitlines() if rel.strip()]
        return [p for p in paths if root in p.parents]  # never follow a path out of the dataset
