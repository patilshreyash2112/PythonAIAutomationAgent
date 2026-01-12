#!/usr/bin/env python3
import argparse, json, hashlib, sys
from pathlib import Path
try:
    import pyshorteners
except Exception:
    pyshorteners = None

def deterministic_short(url: str) -> str:
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return "https://short.example/" + h[:8]

def shorten_real(url: str) -> str:
    if pyshorteners is None:
        raise RuntimeError("pyshorteners not installed; cannot run real mode.")
    s = pyshorteners.Shortener()
    return s.tinyurl.short(url)

def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["mock","real"], default="mock")
    p.add_argument("--url", required=True)
    p.add_argument("--output", default="out.json")
    args = p.parse_args(argv)
    res = {"original": args.url}
    try:
        if args.mode == "mock":
            res["short"] = deterministic_short(args.url)
            res["mode"] = "mock"
        else:
            res["short"] = shorten_real(args.url)
            res["mode"] = "real"
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    Path(args.output).write_text(json.dumps(res, indent=2))
    print(Path(args.output).resolve())
    return 0

if __name__ == "__main__":
    sys.exit(main())
