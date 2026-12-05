"""Faz 8: Pilot metrics computed strictly from audit events (zero extra telemetry) with CSV export."""

from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from typing import Any


def _ts(iso_str: str) -> float:
    return datetime.fromisoformat(iso_str).timestamp()


def compute_pilot_metrics(events: list[dict[str, Any]], *, period_prefix: str = "") -> dict[str, Any]:
    """Compute pilot durations and rates strictly from audit events; return None when no events exist."""
    scoped = [e for e in events if not period_prefix or str(e.get("at", "")).startswith(period_prefix)]
    if not scoped:
        return {
            "period": period_prefix or "tümü",
            "event_count": 0,
            "prep_seconds": None,
            "review_seconds": None,
            "false_alarm_rate": None,
            "verified_fixes": None,
            "template_setup_seconds": None,
            "card_closure_rate": None,
        }

    imports = [e for e in scoped if e.get("action") == "source:import"]
    runs = [e for e in scoped if e.get("action") == "run:create"]
    closes = [e for e in scoped if e.get("action") == "follow:close"]
    verified = [e for e in scoped if e.get("action") == "follow:verified"]
    tpl_applies = [e for e in scoped if e.get("action") == "template:apply"]

    prep_sec = round(max(0.0, _ts(runs[0]["at"]) - _ts(imports[0]["at"])), 2) if imports and runs else None
    review_sec = round(max(0.0, _ts(closes[-1]["at"]) - _ts(runs[0]["at"])), 2) if runs and closes else None
    tpl_sec = round(max(0.0, _ts(runs[-1]["at"]) - _ts(tpl_applies[-1]["at"])), 2) if tpl_applies and runs else None

    false_rate = (
        round(sum(1 for c in closes if c.get("category") == "gereksiz_uyari") / len(closes), 4)
        if closes else None
    )
    card_rate = (
        round(sum(1 for c in closes if c.get("from_card") is True) / len(closes), 4)
        if closes else None
    )
    return {
        "period": period_prefix or "tümü",
        "event_count": len(scoped),
        "prep_seconds": prep_sec,
        "review_seconds": review_sec,
        "false_alarm_rate": false_rate,
        "verified_fixes": len(verified),
        "template_setup_seconds": tpl_sec,
        "card_closure_rate": card_rate,
    }


def export_metrics_csv(metrics_data: dict[str, Any]) -> str:
    """Export computed pilot metrics dictionary to UTF-8 CSV."""
    buf = StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["Metrik", "Değer"])
    for k, v in metrics_data.items():
        writer.writerow([k, "" if v is None else v])
    return buf.getvalue()
