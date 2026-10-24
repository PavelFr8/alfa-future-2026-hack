"""Run analysis inside Docker and copy its complete bundle to host artifacts.

Usage: python3 scripts/analyze_company.py U_76 --limit 3
All subprocess arguments are separate: neither identifiers nor paths enter a shell.
The final JSON remains in the persistent reports volume even if copying fails.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("company_id")
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=3)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "artifacts" / "reports")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.company_id):
        parser.error("Недопустимый ID компании")
    result = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "backend",
            "python",
            "manage.py",
            "analyze_company",
            args.company_id,
            "--limit",
            str(args.limit),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    report = json.loads(result.stdout)
    source = report["artifacts"]["directory"]
    expected = f"{args.company_id}_{report['run_id']}"
    if Path(source).name != expected or not re.fullmatch(r"[a-f0-9]{32}", report["run_id"]):
        raise SystemExit("Некорректный путь комплекта в ответе backend.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    destination = args.output_dir / expected
    if destination.exists():
        raise SystemExit(f"Каталог уже существует: {destination}")
    subprocess.run(
        ["docker", "compose", "cp", f"backend:{source}", str(destination)], cwd=ROOT, check=True
    )
    print(f"Готовый отчёт: {destination / 'final_report.html'}")
    print(f"Markdown: {destination / 'final_report.md'}")
    print(f"Все файлы: {destination / 'report_bundle.zip'}")


if __name__ == "__main__":
    main()
