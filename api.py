"""
api.py  ─  K-VPP Insight 루트 진입점
실행: python api.py --start 2022-01-01 --end 2024-12-31
"""

if __name__ == "__main__":
    import sys

    if "--kma-hub" in sys.argv:
        raise SystemExit("KMA collection was removed. Use the JMA/GFS provider services.")
    elif "--continuous" in sys.argv:
        from scripts.maintain_public_data import main

        sys.argv.remove("--continuous")
    elif "--approved-history" in sys.argv:
        raise SystemExit("The standalone history collector was retired. Use --continuous --recover-missing.")
    else:
        from scripts.maintain_public_data import main

    raise SystemExit(main())

