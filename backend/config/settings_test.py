"""Настройки для pytest: SQLite и тестовый секрет, без .env и PostgreSQL."""

import os
import tempfile

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-a-secret")
os.environ.setdefault("DATABASE_ENGINE", "sqlite")

from config.settings import *  # noqa: E402, F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Keep command tests out of the workspace artifacts directory.
_report_test_dir = tempfile.TemporaryDirectory(prefix="analysis-tests-")
ANALYSIS_REPORTS_DIR = _report_test_dir.name
BANK_SEARCH_DIR = Path(_report_test_dir.name) / "bank-search"  # noqa: F405
