import argparse
import sys

from .ui import App


def main():
    ap = argparse.ArgumentParser(prog="js8-direct")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0, help="JS8Call API port (default: from settings, 2443)")
    ap.add_argument("--profile", default="",
                    help="separate data and window for testing two stations on one machine (letters only)")
    ap.add_argument("--log", default="", help="write every JS8Call API message to this file")
    args = ap.parse_args()
    profile = "".join(c for c in args.profile if c.isalpha()).lower()
    return App(args.host, args.port, profile, args.log).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
