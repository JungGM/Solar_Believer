"""Prioritize new GPU-suitable capacities, retaining completed CPU comparisons."""
import scripts.train_solar_direct as core
import scripts.train_solar_direct_expanded as expanded


def main():
    actual_run = core.run
    def prioritized_run():
        candidates = core.configurations()
        # Large full-input / balanced topic expansions are new and GPU suitable.
        # Completed CPU folds retain their exact predictions and provenance.
        candidates.sort(key=lambda spec:0 if "tuning_rows" in spec or spec.get("balanced_topic") else 1)
        core.configurations = lambda:candidates
        actual_run()
    core.run = prioritized_run
    expanded.main()


if __name__ == "__main__":
    main()
