"""Write the reference addendum without regenerating candidates."""
from __future__ import annotations

import argparse
from pathlib import Path

from .reference_compare import write_outputs


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="R2 reference geometry addendum")
    parser.add_argument("--out", default="/workspace/artifacts/drawing_geometry_r2")
    args = parser.parse_args(argv)
    print(write_outputs(Path(args.out).resolve()))


if __name__ == "__main__":
    main()
