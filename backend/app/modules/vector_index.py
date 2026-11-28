"""Persistent, rebuildable exact vector index for the small public corpus."""
import sqlite3
from array import array
from contextlib import closing
from functools import lru_cache
from math import hypot, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory


def normalized_vector(values):
    if not isinstance(values, list) or not values or any(
        type(value) not in (int, float) or not isfinite(value) for value in values
    ):
        raise ValueError("Invalid embedding")
    norm = hypot(*values)
    if not norm or not isfinite(norm):
        raise ValueError("Invalid embedding norm")
    return array("d", (value / norm for value in values))


def install(path: Path, manifest: dict, identifiers: set[str]) -> None:
    vectors = manifest["vectors"]
    if set(vectors) != identifiers or not identifiers:
        raise ValueError("The vector index must cover the complete corpus")
    packed = {key: normalized_vector(vector) for key, vector in vectors.items()}
    dimensions = {len(vector) for vector in packed.values()}
    if len(dimensions) != 1:
        raise ValueError("Mixed embedding dimensions")
    # Use a complete new database so interrupted rebuilds leave the active index intact.
    with TemporaryDirectory(dir=path.parent) as tmp:
        target = Path(tmp) / path.name
        with closing(sqlite3.connect(target)) as db, db:
            db.executescript("""
                CREATE TABLE manifest (digest TEXT, model TEXT, dimension INTEGER);
                CREATE TABLE vectors (id TEXT PRIMARY KEY, embedding BLOB NOT NULL);
            """)
            db.execute("INSERT INTO manifest VALUES (?, ?, ?)",
                       (manifest["sha256"], manifest["model"], dimensions.pop()))
            db.executemany("INSERT INTO vectors VALUES (?, ?)",
                           ((key, vector.tobytes()) for key, vector in sorted(packed.items())))
        target.replace(path)


@lru_cache(maxsize=3)
def _read(path: Path, signature: tuple, digest: str, model: str) -> dict[str, array]:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        metadata = db.execute("SELECT digest, model, dimension FROM manifest").fetchone()
        if not metadata or metadata[:2] != (digest, model):
            return {}
        result = {}
        for key, blob in db.execute("SELECT id, embedding FROM vectors"):
            vector = array("d")
            vector.frombytes(blob)
            if len(vector) != metadata[2]:
                raise ValueError("Corrupt embedding dimensions")
            result[key] = vector
        return result


def load(path: Path, digest: str, model: str) -> dict[str, array]:
    try:
        stat = path.stat()
        return _read(path, (stat.st_mtime_ns, stat.st_size, stat.st_ino), digest, model)
    except (OSError, sqlite3.Error, ValueError):
        return {}
