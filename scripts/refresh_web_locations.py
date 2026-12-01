"""Refresh reviewed location joins as collector resource identities arrive."""

import logging
import signal
import threading

from scripts.link_plant_locations import main as refresh


def main():
    logging.basicConfig(level=logging.INFO)
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    while not stopping.is_set():
        try:
            refresh()
        except Exception:
            logging.exception("Location refresh failed; retrying in 5 minutes")
        stopping.wait(300)


if __name__ == "__main__":
    main()
