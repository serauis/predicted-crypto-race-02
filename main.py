#!/usr/bin/env python3
"""Sandbox entrypoint: copy PREDICTED.json byte-identically to output."""
import json
import os
from pathlib import Path


def main() -> int:
    bot_dir = Path("/bot")
    if bot_dir.is_dir():
        src = bot_dir / "PREDICTED.json"
        dst_dir = Path("/output")
    else:
        src = Path(__file__).resolve().parent / "PREDICTED.json"
        out = os.environ.get("OUTPUT_DIR")
        dst_dir = Path(out) if out else Path(__file__).resolve().parent / "output"
    dst_dir.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    json.loads(data.decode("utf-8"))  # fail loudly on a corrupt bind file
    tmp = dst_dir / ".PREDICTED.json.tmp"
    tmp.write_bytes(data)
    tmp.replace(dst_dir / "PREDICTED.json")  # atomic, byte-identical
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
