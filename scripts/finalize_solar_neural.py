"""Verify neural-only and neural+new-direct conditional final ensembles."""
import sys
import time
from pathlib import Path
import json

import scripts.finalize_solar_direct as common


def main():
    out = Path("artifacts/jma_gfs_neural_v9")
    report = Path("docs/reports/jma_gfs_neural_v9")
    controls = Path("artifacts/jma_gfs_direct_v8")
    while not (out/"experts_complete.json").exists():
        time.sleep(15)
    complete = json.loads((out/"experts_complete.json").read_text(encoding="utf8"))
    if not complete["full_experts"]:
        (report/"RESULTS.md").write_text("# 딥러닝 후보 비교\n\n세 후보 모두 사전에 정한 2025년 WAPE 35% 기준을 넘어서 최종 결합에서 제외했습니다. 기존 최종 모델은 보존했습니다.\n", encoding="utf8")
        (out/"experiment_complete.json").write_text(json.dumps(dict(status="rejected_no_qualified_neural", verified=False, versions=[])))
        return
    while not (controls/"experiment_complete.json").exists():
        time.sleep(15)
    common.OUT, common.REPORT, common.CONTROL_ROOT = out, report, controls
    common.VERSIONS = ("Ver9_1", "Ver9_2")
    sys.argv = [__file__]
    common.main()


if __name__ == "__main__":
    main()
