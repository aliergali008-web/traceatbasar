"""File-free ESYN worked example of paired statistical calculations."""

import json
from dataclasses import asdict

import typer

from .metrics import (
    SECONDARY_THRESHOLDS,
    Areas,
    Blocks,
    Bootstrap,
    PhysicalDraw,
    h1a_design,
    paired_bootstrap,
    protected_areas,
    protected_design,
    scenario_robustness,
    secondary_percentiles,
)

app = metrics = typer.Typer(help="Exercise draft metrics on built-in synthetic data.")


def example_blocks() -> Blocks:
    # Adapted from the three artificial blocks in the audit's statistics repair.
    return {
        "s1": {
            "FULL": Areas(8, 1, 2, 9),
            "B2": Areas(9, 0, 1, 10),
            "B3": Areas(2, 0, 8, 10),
            "B4": Areas(8, 1, 2, 9),
            "B5": Areas(2, 0, 8, 10),
        },
        "s2": {
            "FULL": Areas(8, 1, 2, 9),
            "B2": Areas(1, 0, 9, 10),
            "B3": Areas(8, 0, 2, 10),
            "B4": Areas(1, 0, 9, 10),
            "B5": Areas(8, 0, 2, 10),
        },
        "s3": {
            "FULL": Areas(0, 2, 0, 8),
            "B2": Areas(0, 0, 0, 10),
            "B3": Areas(0, 1, 0, 9),
            "B4": Areas(0, 1, 0, 9),
            "B5": Areas(0, 0, 0, 10),
        },
    }


def _summary(result: Bootstrap) -> dict:
    payload = asdict(result)
    payload["leader_counts"] = [
        {"arms": list(names), "draws": n} for names, n in sorted(result.leader_counts.items())
    ]
    return payload


@metrics.command("syn")
def syn(event: str = typer.Option("ESYN", help="Built-in ESYN fixture only.")) -> None:
    """Print ESYN arithmetic, nominal differences, and replicate counts as JSON."""
    if event != "ESYN":
        raise typer.BadParameter("metrics syn accepts ESYN only")
    blocks = example_blocks()
    arms = tuple(blocks["s1"])
    raw = paired_bootstrap(blocks, family="RAW", baselines=("B2", "B3"), primary_arms=arms)
    matched = paired_bootstrap(
        blocks, family="MATCHED", baselines=("B4", "B5"), primary_arms=arms, tail=1 / 120
    )
    # Artificial scenario inputs exercise counters; they represent no hydraulic runs.
    robustness = scenario_robustness(
        PhysicalDraw(f"SYN-{i:02}", "general" if i < 48 else "targeted", 0.2 if i % 8 else 0.0)
        for i in range(64)
    )
    regional = protected_areas(
        [["FLOOD", "FLOOD", "DRY", "DRY", "UNKNOWN", "PERMANENT_WATER"]],
        [[True, False, True, False, True, True]],
        [[True, True, True, True, True, True]],
        cell_area_m2=900,
    )
    primary = h1a_design(raw, robustness)
    typer.echo(
        json.dumps(
            {
                "event": "ESYN",
                "synthetic": True,
                "formal_score": False,
                "raw": _summary(raw),
                "matched_descriptive": _summary(matched),
                "synthetic_physical_scenarios": asdict(robustness),
                "h1a_design_check": asdict(primary),
                "secondary_design": {
                    "thresholds": SECONDARY_THRESHOLDS,
                    "eligible_percentiles": secondary_percentiles(primary),
                },
                "protected_area_example": asdict(regional),
                "protected_design_check": asdict(protected_design(regional, minimum_dry_m2=None)),
            },
            allow_nan=False,
            sort_keys=True,
        )
    )
