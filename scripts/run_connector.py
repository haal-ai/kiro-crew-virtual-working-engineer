"""App transport: compact retrieved source data before writing stdout JSON."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import runpy
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
VENDOR_ROOT = APP_ROOT / "vendor"
sys.path.insert(0, str(APP_ROOT))
sys.path.insert(0, str(VENDOR_ROOT))
os.environ["HAAL_PLATFORM_SRC"] = str(VENDOR_ROOT)

from backend.contracts import operation_values, safe_error
from backend.source_content import compact_source
from backend.auth import BrokerAuth
from backend.teams_coverage import compact_brief, coverage_client
from backend.chat_coverage import chat_client, leave_values, apply_leave
from backend.email_triage import cleanup, cleanup_values, compact_triage, email_client
from backend.mail_actions import apply_remote, remote_values
from backend.meeting_triage import (collect as collect_meetings, compact_review, response_values, apply_response,
                                   preflight_values, preflight_decisions)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operation")
    parser.add_argument("--action", choices=["email_cleanup", "email_action", "meeting_response", "meeting_preflight", "chat_leave"])
    parser.add_argument("--input", default="-")
    parser.add_argument("--budget", type=int, default=100_000)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    try:
        script = VENDOR_ROOT / ".agents/skills/use-m365-workflows/tools/m365_workflows.py"
        with contextlib.redirect_stdout(sys.stderr):
            module = runpy.run_path(str(script))
            if args.list:
                result = sorted(set(module["OPERATIONS"]) | {"email_triage", "meeting_triage", "teams_chat", "chat_leave_review"})
            else:
                data = json.loads(sys.stdin.read() if args.input == "-" else args.input)
                if args.action:
                    if args.operation:
                        raise ValueError("Choose a read or an approved cleanup, not both")
                    operation = args.action
                    data = leave_values(data) if operation == "chat_leave" else cleanup_values(data) if operation == "email_cleanup" else response_values(data) if operation == "meeting_response" else preflight_values(data) if operation == "meeting_preflight" else remote_values(data)
                else:
                    operation, data = operation_values(args.operation, data)
                client = chat_client(email_client(coverage_client(module["M365Workflows"])))(auth=BrokerAuth(module["auth_manager"]))
                client.session.headers["User-Agent"] = "KiroCrew-Virtual-Working-Engineer/0.1.14"
                if args.action:
                    raw = apply_leave(client, data) if operation == "chat_leave" else cleanup(client, data) if operation == "email_cleanup" else apply_response(client, data) if operation == "meeting_response" else preflight_decisions(client, data) if operation == "meeting_preflight" else apply_remote(client, data)
                elif operation in ("teams_chat", "chat_leave_review"):
                    raw = getattr(client, operation)(data)
                elif operation == "meeting_triage":
                    raw = collect_meetings(client, data)
                else:
                    raw = getattr(client, "email_triage" if operation == "email_triage" else module["OPERATIONS"][operation])(data)
                if operation == "meeting_preflight":
                    result, notes = raw, []
                elif operation == "daily_brief":
                    result, notes = compact_brief(raw, args.budget)
                elif operation == "email_triage":
                    result, notes = compact_triage(raw, args.budget)
                elif operation == "meeting_triage":
                    result, notes = compact_review(raw, args.budget)
                else:
                    result, notes = compact_source(operation, raw, args.budget)
                result = {"_vwe_transport": 1, "data": result, "content_notes": notes}
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"error": safe_error(exc), "type": type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
