"""Shared artifact IO for bounded, aggregate-only evaluation reports."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel

MAX_BYTES = 65_536


def read_json(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("report exceeds size limit")
    return data


def publish(path: Path, report: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = report.model_dump(mode="json")
    payload = json.dumps(data, indent=2, allow_nan=False).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("report exceeds size limit")
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(payload)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
