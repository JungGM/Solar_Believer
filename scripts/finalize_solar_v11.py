"""Assemble, reload and publish Ver11 in the ordinary CPU inference environment."""
from threadpoolctl import threadpool_limits

from scripts.train_solar_v11 import finalize


if __name__=="__main__":
    with threadpool_limits(limits=3):
        finalize()
