import hashlib
import json
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, field_validator

PACK_ENTRY = "pack.yaml"


class PackIn(BaseModel):
    """A domain pack as a virtual filesystem: relative path -> UTF-8 text."""

    name: str
    files: dict[str, str]

    @field_validator("files")
    @classmethod
    def check_paths(cls, files: dict[str, str]) -> dict[str, str]:
        if PACK_ENTRY not in files:
            raise ValueError(f"missing required file: {PACK_ENTRY}")
        for path in files:
            p = PurePosixPath(path)
            if p.is_absolute() or ".." in p.parts or not p.parts or "\\" in path:
                raise ValueError(f"unsafe path: {path!r}")
        return files


class Pack(BaseModel):
    pack_id: str
    name: str
    files: dict[str, str]


def pack_hash(files: dict[str, str]) -> str:
    canonical = json.dumps(files, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


router = APIRouter(prefix="/pack", tags=["pack"])


@router.put("")
def load_pack(body: PackIn, request: Request) -> dict:
    pack = Pack(pack_id=pack_hash(body.files), name=body.name, files=body.files)
    request.app.state.pack = pack
    return {"pack_id": pack.pack_id, "name": pack.name, "files": len(pack.files)}


@router.get("")
def get_pack(request: Request) -> dict:
    pack = request.app.state.pack
    if pack is None:
        raise HTTPException(404, "no pack loaded")
    return {"pack_id": pack.pack_id, "name": pack.name, "paths": sorted(pack.files)}
