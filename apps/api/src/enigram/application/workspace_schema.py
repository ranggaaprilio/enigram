"""The workspace's uploaded schema files (plans/workspace-ddl.md, W1): `.sql` files in the
workspace's BlobStore, beside the uploaded documents, which the document indexer skips by
suffix. Every code index in the workspace reads them with the repository's own SQL files
(application/ddl_index.py)."""

import re
from pathlib import Path

from enigram.application.ports import BlobStore

SCHEMA_SUFFIX = ".sql"
# A plain file name: no folder, not hidden (the blob store's partial writes start with a dot).
SCHEMA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.sql$", re.IGNORECASE)


def schema_names(names: list[str]) -> list[str]:
    """The schema files among a BlobStore's names, sorted."""
    return sorted(n for n in names if n.lower().endswith(SCHEMA_SUFFIX))


def valid_schema_name(name: str) -> bool:
    return bool(SCHEMA_NAME.match(name))


async def fetch_schema(blobs: BlobStore, folder: Path) -> dict[str, Path]:
    """Copies every schema file into `folder`; name → local copy."""
    folder.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name in schema_names(await blobs.names()):
        await blobs.get_to(name, folder / name)
        out[name] = folder / name
    return out
