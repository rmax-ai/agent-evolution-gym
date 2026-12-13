"""Trajectory-first descriptive analysis for offline receipt JSONL."""

from __future__ import annotations

import random
from collections import defaultdict
from statistics import mean
from typing import Any


def _is_accepted(receipt: dict[str, Any]) -> bool:
    return receipt.get("outcome") == "accepted" and receipt.get("gates", {}).get("accepted") is True


def _trajectory_rows(receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[object, ...], list[dict[str, Any]]] = defaultdict(list)
    for receipt in receipts:
        key = (
            receipt.get("pair_id", receipt.get("run")),
            receipt.get("model_build"),
            receipt.get("replicate"),
            receipt.get("arm"),
        )
        grouped[key].append(receipt)
    rows = []
    for key, items in grouped.items():
        accepted = sum(_is_accepted(item) for item in items)
        blocked = sum(item.get("worker_outcome") == "blocked_prerequisite" for item in items)
        eligible = len(items) - blocked
        late_accepted = sum(
            _is_accepted(item) for item in items if 81 <= int(item.get("position", 0)) <= 100
        )
        early = [item for item in items if 1 <= int(item.get("position", 0)) <= 20]
        successes_by_position = {_pos(item): _is_accepted(item) for item in items}
        cumulative = 0
        curve = []
        for position in range(1, 101):
            cumulative += int(successes_by_position.get(position, False))
            curve.append(cumulative / position)
        priced_costs = [
            float(item.get("cost", {}).get("amount", 0))
            for item in items
            if item.get("cost", {}).get("priced") is True
        ]
        total_cost = sum(priced_costs) if len(priced_costs) == len(items) else None
        rows.append(
            {
                "pair_id": key[0],
                "model_build": key[1],
                "replicate": key[2],
                "arm": key[3],
                "scheduled_observed": len(items),
                "blocked_successors": blocked,
                "blocked_share": blocked / len(items) if items else None,
                "conditional_success_among_eligible": accepted / eligible if eligible else None,
                "accepted": accepted,
                "full_100_acceptance_fraction": accepted / 100,
                "late_accepted": late_accepted,
                "late_acceptance_fraction": late_accepted / 20,
                "late_denominator": 20,
                "early_acceptance_fraction": sum(_is_accepted(item) for item in early) / 20,
                "area_under_acceptance_curve": sum(curve) / 100,
                "first_failure_position": min(
                    (int(item["position"]) for item in items if not _is_accepted(item)),
                    default=None,
                ),
                "zero_accept": accepted == 0,
                "cost_per_accepted": None
                if accepted == 0 or total_cost is None
                else total_cost / accepted,
                "cost_status": "undefined_zero_accept"
                if accepted == 0
                else ("unpriced" if total_cost is None else "priced"),
                "regressions": sum(
                    not bool(item.get("gates", {}).get("regressions", True)) for item in items
                ),
                "replacement_successes": sum(
                    bool(item.get("replacement_success")) for item in items
                ),
                "search_locality": [
                    item.get("search_locality")
                    for item in items
                    if item.get("search_locality") is not None
                ],
                "parallel_interference": [
                    item.get("parallel_interference")
                    for item in items
                    if item.get("parallel_interference") is not None
                ],
            }
        )
    return sorted(
        rows,
        key=lambda row: (
            str(row["pair_id"]),
            str(row["model_build"]),
            str(row["replicate"]),
            str(row["arm"]),
        ),
    )


def _pos(receipt: dict[str, Any]) -> int:
    return int(receipt.get("position", 0))


def _bootstrap_interval(
    values: list[float], *, seed: int, resamples: int = 10000
) -> dict[str, object] | None:
    if not values:
        return None
    rng = random.Random(seed)
    estimates = sorted(mean(rng.choice(values) for _ in values) for _ in range(resamples))
    low = estimates[int(0.025 * (resamples - 1))]
    high = estimates[int(0.975 * (resamples - 1))]
    return {"low": low, "high": high, "confidence": 0.95, "resamples": resamples}


def build_report(receipts: list[dict[str, Any]], *, seed: int = 47404) -> dict[str, object]:
    trajectories = _trajectory_rows(receipts)
    paired: dict[tuple[object, ...], dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in trajectories:
        key = (row["pair_id"], row["model_build"], row["replicate"])
        paired[key][str(row["arm"])] = row
    contrast_defs = {"C-A": ("C", "A"), "B-A": ("B", "A"), "D-C": ("D", "C"), "E-D": ("E", "D")}
    contrasts: dict[str, object] = {}
    for offset, (name, (left, right)) in enumerate(contrast_defs.items()):
        differences = [
            float(arms[left]["late_acceptance_fraction"])
            - float(arms[right]["late_acceptance_fraction"])
            for arms in paired.values()
            if left in arms and right in arms
        ]
        contrasts[name] = {
            "paired_trajectory_differences": differences,
            "mean_difference": mean(differences) if differences else None,
            "interval": _bootstrap_interval(differences, seed=seed + offset),
            "paired_trajectories": len(differences),
            "smallest_useful_gain": 0.05 if name == "C-A" else None,
        }
    zero_accept = [row for row in trajectories if row["zero_accept"]]
    return {
        "schema_version": 1,
        "analysis_unit": "trajectory",
        "ticket_p_values": "not computed",
        "primary_denominator_per_trajectory": 20,
        "trajectories": trajectories,
        "contrasts": contrasts,
        "zero_accept_strata": zero_accept,
        "outcomes_reported_separately": [
            "cost",
            "search_locality",
            "parallel_interference",
            "regression",
            "replacement",
        ],
        "cost_per_success_policy": (
            "undefined for zero accepts; unpriced offline costs are never imputed"
        ),
        "interpretation": (
            "Descriptive scaffold output only; no architecture winner or causal mediation claim."
        ),
    }
