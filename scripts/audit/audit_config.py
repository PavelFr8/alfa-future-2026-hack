"""Общие параметры исследовательского аудита. Не импортируется приложением."""

import argparse
from pathlib import Path


def audit_paths():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=root / "data" / "raw")
    parser.add_argument("--output-dir", type=Path, default=root / "data" / "processed" / "audit-v1")
    options = parser.parse_args()
    options.output_dir.mkdir(parents=True, exist_ok=True)
    return options.raw_dir.resolve(), options.output_dir.resolve()
