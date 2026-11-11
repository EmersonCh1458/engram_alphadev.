"""Make a consistent snapshot of the live Engram DB without touching it.

The store runs in WAL mode and `engram serve` holds a read connection open, so
the committed state lives in `engram.db-wal` - copying `engram.db` alone loses
every write since the last checkpoint (measured: 19 rows on disk vs 52 live).
`Connection.backup()` reads through the WAL, so the snapshot is complete.
"""

import sqlite3
import sys
from pathlib import Path

src_path = Path(sys.argv[1])
dst_path = Path(sys.argv[2])
dst_path.parent.mkdir(parents=True, exist_ok=True)
if dst_path.exists():
    dst_path.unlink()

src = sqlite3.connect(f"file:{src_path.as_posix()}?mode=ro", uri=True)
dst = sqlite3.connect(str(dst_path))
try:
    src.backup(dst)
finally:
    dst.close()
    src.close()

check = sqlite3.connect(f"file:{dst_path.as_posix()}?mode=ro", uri=True)
print("snapshot nodes", check.execute("select count(*) from node").fetchone()[0])
print("snapshot proposals", check.execute("select count(*) from proposal").fetchone()[0])
print("snapshot episodes_rows", check.execute("select count(*) from node_evidence").fetchone()[0])
check.close()
