"""Register legacy JMA artifacts and pin their source hashes for experiment runs."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from sqlalchemy import select

from backend.app.db import session_factory
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.model_artifacts import publish_models


def main():
    root = Path(__file__).resolve().parents[1]
    directory = root / "artifacts/jma_20261031"
    bundles = []
    for original, version in [("Ver1", "Ver1_1"), ("Ver2", "Ver1_2")]:
        content = (directory / f"{original}.joblib").read_bytes()
        metadata = json.loads((directory / f"{original}_artifact.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(content).hexdigest()
        if digest != metadata["sha256"]:
            raise ValueError("Legacy artifact checksum mismatch")
        bundles.append(dict(version=version, sha256=digest, content=content,
            manifest={"version": version, "sha256": digest, "legacy_version": original, "artifact": metadata},
            artifact_path=f"jma_20261031/{original}.joblib", feature_schema={"generation_labels_required": False},
            metrics={"source": "jma_20261031", "original_version": original}))
    with session_factory()() as session, session.begin():
        receipt = publish_models(session, bundles, {"status": "completed", "cutoff_at": datetime(2026, 11, 1, tzinfo=timezone.utc),
            "data_snapshot": "jma_20261031", "metrics": {}, "note": "Registered unchanged legacy final artifacts for prediction experiments"})
        by_original = {"Ver1": bundles[0], "Ver2": bundles[1]}
        for row in session.scalars(select(ModelAnalysisVariant).where(ModelAnalysisVariant.family == "Ver1")):
            definition = deepcopy(row.definition)
            bundle = by_original.get(definition.get("evaluation_key"))
            if bundle and not definition.get("source_artifact"):
                definition["source_artifact"] = {"version": bundle["version"], "sha256": bundle["sha256"]}
                row.definition = definition
                row.revision += 1
    print(json.dumps({"registered": [r["version"] for r in receipt]}))


if __name__ == "__main__":
    main()
