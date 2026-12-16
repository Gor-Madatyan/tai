"""Push an environment to a running tai server (PUT /environment). No model is called.

    # the bentonite environment (raw material, equipment, market) with its guided pack
    uv run python scripts/push_environment.py --pack domain_packs/bentonite

    # any other environment: the documents to send (files or folders), no guided pack
    uv run python scripts/push_environment.py notes/clay.md notes/market/

Paths are relative to the current folder and are sent as given; a folder sends every text file
(.md, .csv, .txt) under it. With no paths, the bentonite environment is sent (ENVIRONMENT below).
The inputs to be judged never go in: not the product profiles, not the sample inputs, and not
data/README.md, which describes them (it says one sample is a trap). An agent that sees them is
not judged fairly; the server also refuses a run whose prompt is inside an environment document.
--pack adds that folder's pack.yaml at the root (the guided pack).
"""

import argparse
import sys
import time
from pathlib import Path, PurePosixPath

import httpx

# The bentonite environment: the documents a run is judged against. Not data/01_product_profiles/
# or data/05_sample_inputs.md (the inputs) and not data/README.md (it describes the inputs).
ENVIRONMENT = ("data/02_raw_material.md", "data/03_equipment", "data/04_market")
TEXT_SUFFIXES = (".md", ".csv", ".txt")
PACK_ENTRY = "pack.yaml"


def read_tree(root: Path, prefix: str = "") -> dict[str, str]:
    """Every text file under `root` (hidden files skipped), keyed by `prefix` + its path under root."""
    files = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not any(part.startswith(".") for part in rel.parts) and p.suffix.lower() in TEXT_SUFFIXES:
            files[prefix + rel.as_posix()] = p.read_text(encoding="utf-8")
    return files


def read_environment(paths: list[str] | tuple[str, ...], pack: Path | None = None) -> dict[str, str]:
    """The environment's files from relative paths (files or folders), plus `pack`/pack.yaml if given."""
    files: dict[str, str] = {}
    for raw in paths:
        rel = PurePosixPath(Path(raw).as_posix().rstrip("/"))
        if rel.is_absolute() or ".." in rel.parts:
            raise SystemExit(f"{raw}: give a path relative to the current folder, without `..`")
        path = Path(rel)
        if path.is_dir():
            found = read_tree(path, f"{rel}/")
            if not found:
                raise SystemExit(f"{raw}: no text files")
            files |= found
        elif path.is_file():
            if path.suffix.lower() not in TEXT_SUFFIXES:
                raise SystemExit(f"{raw}: only text documents are accepted ({', '.join(TEXT_SUFFIXES)})")
            files[str(rel)] = path.read_text(encoding="utf-8")
        else:
            raise SystemExit(f"{raw}: not found")
    if pack is not None:
        entry = pack / PACK_ENTRY
        if not entry.is_file():
            raise SystemExit(f"{entry} not found")
        files[PACK_ENTRY] = entry.read_text(encoding="utf-8")
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=list(ENVIRONMENT), help="documents or folders (default: the bentonite environment)")
    ap.add_argument("--pack", type=Path, help="folder with a guided pack.yaml to send at the root")
    ap.add_argument("--name", help="environment name (default: the pack folder's name, or 'environment')")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    args = ap.parse_args()

    files = read_environment(args.paths, args.pack)
    name = args.name or (args.pack.name if args.pack else "environment")
    print(f"pushing {name}: {len(files)} files, {sum(map(len, files.values()))} chars", flush=True)
    for path in sorted(files):
        print(f"  {path}")
    t = time.monotonic()
    r = httpx.put(f"{args.server}/environment", json={"name": name, "files": files}, timeout=60)
    print(f"HTTP {r.status_code} after {time.monotonic() - t:.1f}s")
    if r.status_code != 200:
        print(r.text, file=sys.stderr)
        return 1
    body = r.json()
    print(f"environment_id {body['environment_id']} (guided: {body['guided']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
