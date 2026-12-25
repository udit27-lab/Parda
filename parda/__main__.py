"""Run `python -m parda` to open the app, or use the command line:

    python -m parda mask ledger.csv            -> ledger.masked.csv (key saved in ~/.parda/keys)
    python -m parda restore answer.csv         -> answer.restored.csv (uses the newest key)
    python -m parda restore answer.txt --key 20261225-104455-ab12
    python -m parda keys                       -> list saved keys
"""

import argparse
import sys
from pathlib import Path

from .core import list_keys, load_key
from .files import UnsupportedFile, mask_file, restore_file


def main(argv=None):
    ap = argparse.ArgumentParser(prog="parda", description="Mask Indian finance files before sharing them with AI.")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("app", help="open the upload/download page (default)")
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--no-browser", action="store_true")
    m = sub.add_parser("mask", help="mask a file")
    m.add_argument("file")
    m.add_argument("--strict", action="store_true", help="also mask every unexplained long number")
    r = sub.add_parser("restore", help="put real values back into an AI answer")
    r.add_argument("file")
    r.add_argument("--key", help="key id (default: the newest)")
    sub.add_parser("keys", help="list saved keys")
    args = ap.parse_args(argv)

    try:
        if args.cmd in (None, "app"):
            from .app import serve
            serve(getattr(args, "port", 8765), not getattr(args, "no_browser", False))
        elif args.cmd == "mask":
            p = Path(args.file)
            name, data, key, report = mask_file(p.name, p.read_bytes(), strict=args.strict)
            out = p.with_name(name)
            out.write_bytes(data)
            print(f"Wrote {out}\nKey: {key.id}\nMasked: {report['masked']}\nScaled columns: {report['scaled_columns']}")
            if report["possible_misses"]:
                print(f"Check: {len(report['possible_misses'])} long numbers left as they are.")
        elif args.cmd == "restore":
            keys = list_keys()
            if not keys and not args.key:
                sys.exit("No keys yet. Mask a file first.")
            key = load_key(args.key or keys[0]["id"])
            p = Path(args.file)
            name, data, report = restore_file(p.name, p.read_bytes(), key)
            out = p.with_name(name)
            out.write_bytes(data)
            print(f"Wrote {out} using key {key.id} ({key.source_name})")
            print(f"Restored {report['tokens_restored']} names/IDs and {len(report['amounts_restored'])} amounts.")
            if report["unknown_tokens"]:
                print("Tokens not in this key:", ", ".join(report["unknown_tokens"][:10]))
        elif args.cmd == "keys":
            for k in keys if (keys := list_keys()) else []:
                print(k["id"], k["source_name"])
    except UnsupportedFile as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
