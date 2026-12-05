"""Run unchanged solar trainers with equivalent, disk-backed feature construction.

Only storage changes: every training row, engineered value, column order and
global missing/constant-column decision is retained. Small OOF fits use the
original methods, allowing completed, identical OOF predictions to be reused.
"""
import argparse
import gc
import runpy
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_patch_transformer import compact_columns, static_frame
from scripts.solar_physical_experts import PhysicalDirectExpert, physical_features


class BoundedMatrices:
    def __init__(self, directory, batch_rows=32768, threshold=200000):
        self.directory = Path(directory)
        self.batch_rows, self.threshold = batch_rows, threshold
        self.paths = []
        self.original_compact = CompactPhysicalExpert.matrix
        self.original_physical = PhysicalDirectExpert.matrix

    def frame(self, expert, X, plants, compact):
        scales = np.array([expert.scales.get(p, 1.) for p in plants])
        out = physical_features(static_frame(X), scales,
                                "all" if compact else expert.spec.get("topic", "all"))
        if compact and expert.spec.get("features", "compact") == "compact":
            selected = compact_columns(out)
            selected += [c for c in ("history_scale_relative", "solar_azimuth_sin", "solar_azimuth_cos")
                         if c in out and c not in selected]
            out = out[selected]
        return out

    def allocate(self, shape, dtype="float32"):
        self.reap()
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.directory, suffix=".f32", delete=False) as stream:
            path = Path(stream.name)
        self.paths.append(path)
        return np.memmap(path, mode="w+", dtype=dtype, shape=shape)

    def reap(self):
        """Delete only our closed temporary files; never close live mappings."""
        gc.collect()
        retained=[]
        for path in self.paths:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except PermissionError:
                retained.append(path)
        self.paths=retained

    def matrix(self, expert, X, plants, fitting, compact):
        original = self.original_compact if compact else self.original_physical
        if not fitting or len(X) <= self.threshold:
            return original(expert, X, plants, fitting)
        plants = np.asarray(plants)
        categorical = not compact and expert.spec.get("family") == "catboost"
        if not categorical:
            expert.fitted_plants = sorted(set(plants))
        storage = None
        for start in range(0, len(X), self.batch_rows):
            stop = min(start + self.batch_rows, len(X))
            frame = self.frame(expert, X.iloc[start:stop], plants[start:stop], compact)
            if not categorical:
                for plant in expert.fitted_plants:
                    frame[f"plant_{plant}"] = (plants[start:stop] == plant).astype("float32")
            if storage is None:
                names = list(frame)
                dtypes = frame.dtypes.to_dict()
                storage = self.allocate((len(X), len(names)), "float64" if categorical else "float32")
                minimum = np.full(len(names), np.inf)
                maximum = np.full(len(names), -np.inf)
                has_value = np.zeros(len(names), dtype=bool)
                has_missing = np.zeros(len(names), dtype=bool)
            if list(frame) != names:
                raise ValueError("Row-local feature schema changed across chunks")
            values = frame.to_numpy(dtype="float64" if categorical else "float32")
            storage[start:stop] = values
            for j in range(len(names)):
                # Match pandas' original nunique decision BEFORE the final
                # float32 estimator cast (some scale ratios are float64).
                raw_column = frame[names[j]].to_numpy()
                finite = np.isfinite(raw_column)
                has_value[j] |= finite.any()
                has_missing[j] |= (~finite).any()
                if finite.any():
                    minimum[j] = min(minimum[j], raw_column[finite].min())
                    maximum[j] = max(maximum[j], raw_column[finite].max())
            del frame, values
        keep = has_value if categorical else has_value & ((minimum != maximum) | has_missing)
        expert.columns = [name for name, retained in zip(names, keep) if retained]
        selected = self.allocate((len(X), int(keep.sum())), "float64" if categorical else "float32")
        for start in range(0, len(X), self.batch_rows):
            stop = min(start + self.batch_rows, len(X))
            selected[start:stop] = storage[start:stop, keep]
        storage.flush()
        selected.flush()
        del storage
        self.reap()
        if categorical:
            result = pd.DataFrame({f"feature_{i}": np.asarray(selected[:, i]).astype(dtypes[name], copy=False)
                                   for i, name in enumerate(expert.columns)}, copy=False)
            result["plant"] = np.asarray(plants, dtype=str)
        else:
            result = selected
        print(dict(stage="bounded_feature_matrix", rows=len(X), columns=len(expert.columns),
                   all_rows_retained=True, batch_rows=self.batch_rows,
                   storage="disk-backed; unchanged feature values and categorical-frame dtypes"), flush=True)
        return result

    def install(self):
        owner = self
        def compact(expert, X, plants, fitting=False):
            return owner.matrix(expert, X, plants, fitting, True)
        def physical(expert, X, plants, fitting=False):
            return owner.matrix(expert, X, plants, fitting, False)
        CompactPhysicalExpert.matrix = compact
        PhysicalDirectExpert.matrix = physical

    def restore(self):
        CompactPhysicalExpert.matrix = self.original_compact
        PhysicalDirectExpert.matrix = self.original_physical
        self.reap()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module")
    args, extra = parser.parse_known_args()
    import sys
    sys.argv = [args.module] + extra
    bounded = BoundedMatrices("artifacts/jma_gfs_latest_v10/matrix_scratch")
    bounded.install()
    try:
        runpy.run_module(args.module, run_name="__main__")
    finally:
        bounded.restore()


if __name__ == "__main__":
    main()
