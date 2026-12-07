import argparse
import sys

from .ui import App


def main():
    ap = argparse.ArgumentParser(prog="js8-direct")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0, help="JS8Call API port (default: from settings, 2443)")
    args = ap.parse_args()
    return App(args.host, args.port).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
