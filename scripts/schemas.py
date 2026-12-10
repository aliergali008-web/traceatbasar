"""Export and verify external intake contracts used by this release."""

import argparse
import json
from pathlib import Path

from trace_atbasar.catalog import Query
from trace_atbasar.common import Project
from trace_atbasar.grid import GridSpec
from trace_atbasar.readiness import G1Ledger
from trace_atbasar.registry import Asset, Event, IntakeBatch, Source
from trace_atbasar.stage import Row, StageBatch, Station, Tie


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parents[1] / "schemas"
    directory.mkdir(exist_ok=True)
    models = {
        "project": Project,
        "asset": Asset,
        "source": Source,
        "event": Event,
        "intake_batch": IntakeBatch,
        "stage_input": Row,
        "stage_batch": StageBatch,
        "station": Station,
        "datum_tie": Tie,
        "grid": GridSpec,
        "g1": G1Ledger,
        "catalog_query": Query,
    }
    for key, model in models.items():
        data = model.model_json_schema()
        if model is Query:
            # Query accepts either a bbox or WKT; the before-validator converts bbox to WKT.
            data["properties"]["bbox_wgs84"] = {
                "type": "array",
                "items": {"type": "number"},
                "minItems": 4,
                "maxItems": 4,
            }
            data["required"].remove("geometry_wkt")
            data["oneOf"] = [{"required": ["geometry_wkt"]}, {"required": ["bbox_wgs84"]}]
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        path = directory / f"{key}.schema.json"
        if args.check:
            if not path.exists() or path.read_text() != text:
                raise SystemExit(f"Re-export changed schema: {path}")
        else:
            path.write_text(text)


if __name__ == "__main__":
    main()
