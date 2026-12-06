"""Choose the queued CPU stage to overlap with authorized GPU training."""
import argparse

from scripts.start_solar_parallel_hgb import main


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',choices=('histogram','stable_cpu'),required=True)
    main(parser.parse_args().stage)
