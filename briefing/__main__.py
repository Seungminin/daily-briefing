import argparse
import json
import sys
from pathlib import Path
from .common import ROOT, atomic_json, config, now, project_lock, workbook_path, load_env
from .collect import collect_market
from .validate import validate
from .excel import ingest, table_rows, update_delivery
from . import notify


def main():
    load_env()
    parser = argparse.ArgumentParser(description="Daily Briefing pipeline. Cross-platform runner and existing delivery ledger.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("collect-market")
    p.add_argument("--as-of")
    p = sub.add_parser("ingest")
    p.add_argument("input", type=Path)
    p = sub.add_parser("render")
    p.add_argument("input", type=Path)
    p = sub.add_parser("prepare")
    p.add_argument("--date", required=True)
    for name in ("claim", "ack", "uncertain", "webhook"):
        p = sub.add_parser(name)
        p.add_argument("--date", required=True)
        p.add_argument("--kind", choices=("research", "market", "news"), required=True)
        if name == "ack":
            p.add_argument("--receipt", required=True)
    p = sub.add_parser("status")
    p.add_argument("--date", default=now().date().isoformat())
    sub.add_parser("history")
    sub.add_parser("bot-auth")
    p = sub.add_parser("bot-test")
    p.add_argument("--id", required=True)
    p = sub.add_parser("bot-preview")
    p.add_argument("--id", required=True)
    p.add_argument("--snapshot", type=Path, required=True)
    p = sub.add_parser("bot-send")
    p.add_argument("--date", required=True)
    p.add_argument("--kind", choices=("research", "market", "news"), required=True)
    args = parser.parse_args()
    with project_lock():
        if args.command == "bot-auth":
            from .bot import Client
            result = Client().verify()
        elif args.command == "bot-test":
            from .bot import test_delivery
            result = test_delivery(args.id)
        elif args.command == "bot-preview":
            from .bot import preview_delivery
            result = preview_delivery(args.id, args.snapshot)
        elif args.command == "bot-send":
            from .bot import send
            result = send(args.date, args.kind)
            statuses = notify.status(args.date)
            update_delivery(args.date, "Success" if len(statuses) >= 2 and all(x['status']=='sent' for x in statuses) else "Partial")
        elif args.command == "collect-market":
            data = collect_market(args.as_of)
            result = {"briefing_date": data["briefing_date"], "collected": len(data["market"]), "errors": data["collection_errors"], "path": str(ROOT/"data/raw"/(data["briefing_date"]+"-market.json"))}
        elif args.command == "render":
            from .infographic import generate
            result=generate(validate(json.loads(args.input.read_text(encoding="utf-8-sig"))))
        elif args.command == "ingest":
            payload = validate(json.loads(args.input.read_text(encoding="utf-8-sig")))
            target = ROOT / "data/briefings" / (payload["briefing_date"] + ".json")
            # Retain the first day's editorial snapshot for stable reruns.
            if target.exists():
                payload = validate(json.loads(target.read_text(encoding='utf-8')))
            log_path = ROOT / "logs/errors.jsonl"
            failures = [json.loads(line) for line in log_path.read_text(encoding='utf-8').splitlines() if line.strip()] if log_path.exists() else []
            result = ingest(payload, failures=failures)
            if not target.exists():
                atomic_json(target, payload)
            result["outbox"] = notify.prepare(payload)
            statuses = notify.status(payload["briefing_date"])
            if len(statuses) >= 2 and all(x["status"] == "sent" for x in statuses):
                update_delivery(payload["briefing_date"], "Success")
        elif args.command == "prepare":
            result = notify.prepare(json.loads((ROOT/"data/briefings"/(args.date+".json")).read_text(encoding='utf-8')))
        elif args.command == "claim":
            result = notify.claim(args.date, args.kind)
        elif args.command == "ack":
            result = notify.acknowledge(args.date, args.kind, args.receipt)
            complete = len(result) >= 2 and all(row["status"] == "sent" for row in result)
            update_delivery(args.date, "Success" if complete else "Partial")
        elif args.command == "uncertain":
            notify.uncertain(args.date, args.kind)
            result = notify.status(args.date)
            update_delivery(args.date, "Uncertain", "Slack delivery needs channel-history reconciliation; do not automatically resend")
        elif args.command == "webhook":
            result = notify.webhook_send(args.date, args.kind)
            statuses = notify.status(args.date)
            update_delivery(args.date, "Success" if len(statuses)==2 and all(x["status"]=="sent" for x in statuses) else "Partial")
        elif args.command == "status":
            result = {"date": args.date, "workbook": str(workbook_path()), "deliveries": notify.status(args.date)}
        else:
            from openpyxl import load_workbook
            if not workbook_path().exists():
                result = {"research": [], "news": []}
            else:
                wb = load_workbook(workbook_path(), read_only=False)
                result = {"research": [{k:r[k] for k in ("Title", "Source URL", "DOI", "Record ID")} for r in table_rows(wb, "Research")],
                          "news": [{k:r[k] for k in ("Title", "Source URL", "Record ID")} for r in table_rows(wb, "News") if r["Record Type"]=="news"]}
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        (ROOT / "logs").mkdir(exist_ok=True)
        # Log operational errors without exception objects that may embed tokens.
        error = {"time": now().isoformat(), "phase": sys.argv[1] if len(sys.argv)>1 else "start", "type": type(exc).__name__, "message": str(exc) if not any(x in " ".join(sys.argv).lower() for x in ("webhook", "bot-")) else "Notification operation failed; inspect state/bot-errors and delivery ledger"}
        with (ROOT / "logs/errors.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(error, ensure_ascii=False) + "\n")
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
