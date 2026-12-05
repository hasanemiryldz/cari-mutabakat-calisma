"""Faz 8: Strictly non-mutating what-if simulation (no runs, followups, or audit events persisted)."""

from __future__ import annotations

from collections import Counter
import time
from typing import Any

from control import compare
from core.parsing import normalized


def simulate_whatif(
    state: dict[str, Any],
    base_run_id: str,
    overrides: dict[str, Any],
) -> dict[str, Any]:
    """Run comparison with overridden tolerance/opening/scope/aliases on an isolated ephemeral state."""
    base_run = state["runs"].get(base_run_id)
    if not base_run:
        raise ValueError("Temel çalıştırma bulunamadı.")

    t0 = time.perf_counter()
    spec = dict(base_run["spec"])
    payload: dict[str, Any] = {
        "a": base_run["a"],
        "b": base_run.get("b") or "",
        "company": spec["company"],
        "start": overrides.get("start", spec["start"]),
        "end": overrides.get("end", spec["end"]),
        "a_start": overrides.get("a_start", (spec.get("coverage") or {}).get("a", [spec["start"], spec["end"]])[0]),
        "a_end": overrides.get("a_end", (spec.get("coverage") or {}).get("a", [spec["start"], spec["end"]])[1]),
        "b_start": overrides.get("b_start", (spec.get("coverage") or {}).get("b", [spec["start"], spec["end"]])[0]),
        "b_end": overrides.get("b_end", (spec.get("coverage") or {}).get("b", [spec["start"], spec["end"]])[1]),
        "bucket": overrides.get("bucket", spec["bucket"]),
        "group": overrides.get("group", spec["group"]),
        "sign": overrides.get("sign", spec["sign"]),
        "currency": overrides.get("currency", spec["currency"]),
        "statuses": overrides.get("statuses", ",".join(spec.get("statuses") or [])),
        "tax_scope": overrides.get("tax_scope", spec.get("tax_scope", "")),
        "opening": overrides.get("opening", spec["opening"]),
        "tolerance": str(overrides.get("tolerance", spec["tolerance"] / 100)).replace(".", ","),
        "confirm": overrides.get("confirm", spec["confirm"]),
    }

    extra_aliases = [
        {
            "company": normalized(spec["company"]),
            "group": payload["group"],
            "a": normalized(al["a"]),
            "b": normalized(al["b"]),
            "active": True,
        }
        for al in (overrides.get("extra_aliases") or [])
    ]
    ephemeral_state: dict[str, Any] = {
        "sources": state["sources"],
        "runs": {},
        "aliases": list(state.get("aliases") or []) + extra_aliases,
    }
    sim_run = compare(ephemeral_state, payload)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    base_map = {(r["token"], r["currency"]): r["result"] for r in base_run["results"]}
    sim_map = {(r["token"], r["currency"]): r["result"] for r in sim_run["results"]}
    changed = [
        {"token": tok, "currency": cur, "before": base_map.get((tok, cur)), "after": sim_map.get((tok, cur))}
        for (tok, cur) in sorted(set(base_map) | set(sim_map))
        if base_map.get((tok, cur)) != sim_map.get((tok, cur))
    ]
    return {
        "dry_run": True,
        "base_run_id": base_run_id,
        "baseline_counts": dict(Counter(base_map.values())),
        "simulated_counts": dict(Counter(sim_map.values())),
        "changed_count": len(changed),
        "changed": changed,
        "elapsed_ms": elapsed_ms,
    }
