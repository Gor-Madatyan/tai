"""Push a domain pack to a running tai server.

    uv run python scripts/push_pack.py domain_packs/bentonite --data data

Every file under the pack directory is sent at its relative path. With --data, every file under
that directory is added under `data/` (the confidential data pack lives outside git). Prints a
short summary of the roster; --out saves the full response.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import httpx


def read_tree(root: Path, prefix: str = "") -> dict[str, str]:
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts):
            files[prefix + p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8")
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pack", type=Path, help="pack directory (must contain pack.yaml)")
    ap.add_argument("--data", type=Path, help="data directory to attach under data/")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--out", type=Path, help="save the full JSON response here")
    args = ap.parse_args()

    files = read_tree(args.pack)
    if "pack.yaml" not in files:
        print(f"{args.pack}/pack.yaml not found", file=sys.stderr)
        return 2
    if args.data:
        files |= read_tree(args.data, "data/")
    name = args.pack.name
    print(f"pushing {name}: {len(files)} files, {sum(map(len, files.values()))} chars", flush=True)

    t = time.monotonic()
    r = httpx.put(f"{args.server}/pack", json={"name": name, "files": files}, timeout=None)
    print(f"HTTP {r.status_code} after {time.monotonic() - t:.0f}s")
    if args.out:
        args.out.write_text(r.text, encoding="utf-8")
    if r.status_code != 200:
        print(r.text, file=sys.stderr)
        return 1
    body = r.json()
    print(f"pack_id {body['pack_id']}")
    for a in body["roster"]["agents"]:
        print(f"  {a['id']:<24} {','.join(a['phases']):<22} {a['model']}  {a['max_tokens']}/{a['reasoning_effort']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
