"""Verify AMD OpenCL training, optionally run existing training with GPU globals.

The top-level estimator factory returns the ordinary LightGBM sklearn class,
with explicit supported GPU parameters. Local one-thread experts stay on CPU.
Completed CPU CV checkpoints are retained as CPU results, never relabelled.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", nargs="?")
    parser.add_argument("--report-root", default="jma_gfs_direct_v8")
    args = parser.parse_args()
    root = Path("artifacts/amd_gpu").resolve()
    runtime = root/"runtime"
    native = root/"toolchain/ucrt64/bin"
    handles = [os.add_dll_directory(str(native)), os.add_dll_directory(str(runtime/"lightgbm/bin"))]
    os.environ["PATH"] = str(native)+os.pathsep+os.environ["PATH"]
    sys.path.insert(0, str(runtime))
    import lightgbm
    import numpy as np
    import joblib
    if not Path(lightgbm.__file__).is_relative_to(runtime):
        raise RuntimeError("Isolated GPU runtime was not selected")
    original = lightgbm.LGBMRegressor
    rng = np.random.default_rng(5)
    X = rng.normal(size=(10000, 24)).astype("float32")
    y = X[:, 0]*2+X[:, 1]
    model = original(n_estimators=20, num_leaves=15, max_bin=255, n_jobs=2, verbosity=1,
        device_type="gpu", gpu_platform_id=0, gpu_device_id=0).fit(X, y)
    error = float(np.mean(np.abs(model.predict(X)-y)))
    if model.booster_.params.get("device_type") != "gpu" or error >= np.mean(np.abs(y)):
        raise RuntimeError("GPU probe did not learn")
    joblib.dump(model, root/"gpu_probe.joblib")
    np.savez(root/"gpu_probe_values.npz", X=X, prediction=model.predict(X))
    manifest = json.loads((root/"build_manifest.json").read_text(encoding="utf8"))
    manifest.update(actual_gpu_training_probe_passed=True, probe_training_mae=error,
        probe_at=datetime.now(timezone.utc).isoformat(), global_model_device="gpu", local_model_device="cpu",
        max_bin_unchanged=255, gpu_double_precision=False)
    (root/"gpu_verified.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(json.dumps(dict(stage="gpu_verified", training_mae=error, gpu_params=model.booster_.params)), flush=True)
    if args.module:
        report = Path("docs/reports")/args.report_root
        cache = Path("artifacts")/args.report_root
        previous_path = report/"gpu_execution.json"
        previous = json.loads(previous_path.read_text(encoding="utf8")) if previous_path.exists() else None
        initial_cpu = previous["cpu_cv_files_completed_before_gpu_switch"] if previous else sorted(p.name for p in cache.glob("*_fold*.npz"))
        manifest.update(cpu_cv_files_completed_before_gpu_switch=initial_cpu,
            switch_time=previous["switch_time"] if previous else datetime.now(timezone.utc).isoformat(),
            latest_resume_time=datetime.now(timezone.utc).isoformat(),
            runtime_factory_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            cached_cpu_results_are_not_relabelled_as_gpu=True)
        report.mkdir(parents=True, exist_ok=True)
        (report/"gpu_execution.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
        def gpu_factory(**params):
            if params.get("n_jobs", 1) > 1:
                params.update(device_type="gpu", gpu_platform_id=0, gpu_device_id=0,
                    gpu_use_dp=False)
                print(json.dumps(dict(stage="gpu_estimator", leaves=params.get("num_leaves"),
                    iterations=params.get("n_estimators"), device="AMD RX 5500/OpenCL")), flush=True)
            return original(**params)
        lightgbm.LGBMRegressor = gpu_factory
        sys.argv = [args.module]
        from scripts.run_solar_bounded_matrix import BoundedMatrices
        bounded = BoundedMatrices(cache/"matrix_scratch")
        bounded.install()
        try:
            runpy.run_module(args.module, run_name="__main__")
        finally:
            bounded.restore()
    for handle in handles:
        handle.close()


if __name__ == "__main__":
    main()
