"""Windowless scheduled entry point with logs available even during imports."""

from pathlib import Path
import sys


def main():
    log_dir = Path(__file__).resolve().parents[1] / "data" / "auto_forecast"
    log_dir.mkdir(parents=True, exist_ok=True)
    # pythonw has no standard streams. Libraries used during model loading may
    # write to them before the inference worker configures its file logger.
    with (log_dir / "launcher.log").open("a", encoding="utf-8", buffering=1) as stream:
        sys.stdout = sys.stderr = stream
        try:
            from scripts.run_auto_forecast import main as run

            run()
        except Exception:
            import traceback

            traceback.print_exc()
            raise SystemExit(1)


if __name__ == "__main__":
    main()
