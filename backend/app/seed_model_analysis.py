"""Initialize the DB model catalog once; deleted variants are never auto-restored."""
from copy import deepcopy
import json
from pathlib import Path
import sys

from .db import session_factory
from .model_analysis import ModelAnalysisCatalog, ModelAnalysisVariant


def seed(payload, factory=None):
    with (factory or session_factory())() as session:
        if session.get(ModelAnalysisCatalog, "main") is not None:
            return {"initialized": False}
        models = payload["models"]
        counters = {}
        for model in models:
            family = model["family"]
            counters[family] = max(counters.get(family, 1), int(model["id"].rsplit("_", 1)[1]) + 1)
            session.add(ModelAnalysisVariant(id=model["id"], family=family, definition=deepcopy(model), revision=1))
        session.add(ModelAnalysisCatalog(id="main", definition={k: v for k, v in payload.items() if k != "models"}, next_variants=counters))
        session.commit()
    return {"initialized": True, "models": len(models)}


if __name__ == "__main__":
    print(seed(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
