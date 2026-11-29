"""Backup or restore the public vector index as a consistent SQLite snapshot."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from ..modules import knowledge
from ..modules.knowledge import vector_index
from ..modules.requirements import catalog


def copy_index(source: Path, target: Path) -> None:
    source, target = source.resolve(), target.resolve()
    if not source.is_file() or source == target:
        raise ValueError("Use a valid source and a separate snapshot destination")
    if target.suffix != ".sqlite3":
        raise ValueError("Use a .sqlite3 destination for the vector snapshot")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as existing, \
             closing(sqlite3.connect(staged)) as backup:
            existing.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("The source index did not pass SQLite integrity_check")
        corpus = catalog()
        vectors = vector_index.load(staged, corpus.revision.sha256, knowledge.EMBEDDING_MODEL)
        if set(vectors) != {row.requirement_id for row in corpus.entries}:
            raise ValueError("The snapshot does not match the current corpus and embedding model")
        staged.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore"))
    parser.add_argument("snapshot", type=Path)
    options = parser.parse_args()
    index = knowledge.VECTOR_PATH
    if options.operation == "backup":
        if options.snapshot.exists():
            parser.error("The backup target already exists")
        copy_index(index, options.snapshot)
    else:
        copy_index(options.snapshot, index)


if __name__ == "__main__":
    main()
