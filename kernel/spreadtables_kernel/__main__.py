import argparse

from .server import serve_stdio, serve_ws


def main() -> None:
    ap = argparse.ArgumentParser(prog="spreadtables_kernel")
    ap.add_argument("--ws", type=int, metavar="PORT", help="serve over WebSocket (browser development)")
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    if args.ws:
        serve_ws(args.host, args.ws)
    else:
        serve_stdio()


if __name__ == "__main__":
    main()
