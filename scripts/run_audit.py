"""Воспроизводимый запуск аудита в отдельный каталог, без изменения исходных CSV."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ("audit_data.py", "audit_extra.py", "build_features_preview.py")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "processed" / "audit-v1")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    raw = args.raw_dir.resolve()
    if output == raw or output == ROOT:
        parser.error("Выберите отдельный каталог результатов")
    output.mkdir(parents=True, exist_ok=True)
    for script in SCRIPTS:
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "audit" / script),
                "--raw-dir",
                str(raw),
                "--output-dir",
                str(output),
            ],
            check=True,
        )
    checks = json.loads((output / "feature_checks_final.json").read_text(encoding="utf-8"))
    required = (
        "group_internal_in_equals_out",
        "group_known_external_in_equals_out",
        "company_in_components_reconcile",
        "company_out_components_reconcile",
    )
    if not all(checks.get(key) is True for key in required):
        raise SystemExit("Не сошлись проверки аудита; импортировать результаты нельзя")
    manifest = {}
    for path in sorted(output.iterdir()):
        if path.suffix not in (".csv", ".json") or path.name == "manifest.json":
            continue
        with path.open("rb") as stream:
            manifest[path.name] = {
                "bytes": path.stat().st_size,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Результаты и manifest: {output}")


if __name__ == "__main__":
    main()
