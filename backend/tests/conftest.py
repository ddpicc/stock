from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("ALGORITHM_CONFIRMED", "true")
os.environ.setdefault("ALGORITHM_VERSION", "100002-v1")
