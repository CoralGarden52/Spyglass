"""Run Spyglass research benchmarks from the repository root."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from evaluation.research.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
