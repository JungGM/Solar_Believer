"""Second CPU worker; shared OS locks prevent duplicate model searches and fits."""
import argparse
import json
import time

from scripts.solar_dataset import save_json
from scripts.solar_macro_models import SPECS
from scripts.train_solar_full_history import FullRun


class Worker(FullRun):
    def progress(self, stage, **details):
        event = dict(stage=stage, elapsed_seconds=round(time.time()-self.started), **details)
        save_json(self.out / "worker_progress.json", event)
        print(json.dumps(event, ensure_ascii=False, default=str), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_macro_v2")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--hpo-rows", type=int, default=80000)
    parser.add_argument("--cv-rows", type=int, default=300000)
    parser.add_argument("--threads", type=int, default=6)
    args = parser.parse_args()
    worker = Worker(args)
    while not (worker.out / "plan.json").exists():
        time.sleep(2)
    worker.load()
    order = [11, 5, 6, 8, 10, 7, 9, 4, 3, 2, 1, 0]
    for i in order:
        worker.tune(i, SPECS[i], wait=False)
    pending = set(order)
    while pending:
        progressed = False
        for i in order:
            if i not in pending:
                continue
            result = worker.tune(i, SPECS[i], wait=False)
            if result is None:
                continue
            try:
                worker.cv_expert(i, SPECS[i], result, wait=False)
            except BlockingIOError:
                continue
            pending.remove(i)
            progressed = True
        if not progressed:
            time.sleep(5)
    worker.progress("worker_complete")


if __name__ == "__main__":
    main()
