#!/usr/bin/env python3
"""Compatibility entry point; prefer scripts/bridge-cli.py."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bridge.cli import main
if __name__ == "__main__":
    raise SystemExit(main(["restore"] + sys.argv[1:]))
