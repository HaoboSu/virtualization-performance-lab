#!/usr/bin/env python3
"""Generate reproducible blocked-randomized schedules for formal-v2 groups."""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

LOAD_LEVELS = (0, 25, 50, 75, 100)
DEFAULT_GROUPS = (
    "kvm_shared",
    "kvm_pin_same_numa",
    "kvm_pin_cross_numa",
    "docker_shared",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate formal-v2 blocked-randomized schedules.")
    parser.add_argument("--repetitions", type=int, default=10, help="Runs per load level per group (default: 10).")
    parser.add_argument("--base-seed", type=int, default=20261209, help="Base seed (default: 20261209).")
    parser.add_argument("--blocks-per-session", type=int, default=5, help="Blocks per session (default: 5).")
    parser.add_argument("--groups", nargs="+", default=list(DEFAULT_GROUPS), help="Groups to include.")
    parser.add_argument("--output-dir", type=Path, default=Path.home() / "formal-v2" / "experiments")
    parser.add_argument("--prefix", default="formal_v2", help="Filename prefix (default: formal_v2).")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    combined_rows: list[dict[str, object]] = []

    for idx, group in enumerate(args.groups):
        group_seed = args.base_seed + idx
        rng = random.Random(group_seed)
        rows: list[dict[str, object]] = []
        seq = 1
        for block in range(1, args.repetitions + 1):
            order = list(LOAD_LEVELS)
            rng.shuffle(order)
            session = ((block - 1) // args.blocks_per_session) + 1
            for pos, load in enumerate(order, start=1):
                row = {
                    "group": group,
                    "seed": group_seed,
                    "sequence": seq,
                    "session": session,
                    "block": block,
                    "position_in_block": pos,
                    "load_percent": load,
                    "run_number": block,
                }
                rows.append(row)
                combined_rows.append(row)
                seq += 1

        out_path = args.output_dir / f"{args.prefix}_{group}_schedule.csv"
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {len(rows):>3d} trials -> {out_path} (seed={group_seed})")

    master_path = args.output_dir / f"{args.prefix}_master_schedule.csv"
    with master_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=combined_rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(combined_rows)
    print(f"Wrote {len(combined_rows):>3d} total trials -> {master_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
