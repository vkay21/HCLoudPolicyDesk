"""Command line interface:  hcloudpolicydesk {health,ingest,ask,eval}"""
from __future__ import annotations

import argparse
import json
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="hcloudpolicydesk", description="HCloudPolicyDesk - multi-agent policy assistant")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health", help="Check the model backend (Ollama) and knowledge base")
    sub.add_parser("ingest", help="(Re)build the ChromaDB knowledge base from the policy PDFs")
    ask = sub.add_parser("ask", help="Run one request through the agents")
    ask.add_argument("request")
    ev = sub.add_parser("eval", help="Run the evaluation set")
    ev.add_argument("--dataset", default="test_set", help="test_set | holdout_set")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.cmd == "health":
        from .llm import check_ollama
        print(json.dumps(check_ollama(), indent=2))
        return 0
    if args.cmd == "ingest":
        from .vectorstore import build_index
        print(json.dumps(build_index(), indent=2))
        return 0
    if args.cmd == "ask":
        from .service import HCloudPolicyDesk
        desk = HCloudPolicyDesk()
        o = desk.submit(args.request, on_step=lambda n, _: print(f"  ✓ {n}", file=sys.stderr))
        while o.awaiting_clarification:
            answer = input(f"\n? {o.question}\n> ")
            o = desk.reply(o.thread_id, answer, on_step=lambda n, _: print(f"  ✓ {n}", file=sys.stderr))
        print(json.dumps(o.report, indent=2))
        return 0
    if args.cmd == "eval":
        from .evaluation import run_eval
        out = run_eval(args.dataset)
        print(json.dumps(out["summary"], indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
