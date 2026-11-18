"""Offline behavior tests. No Microsoft credentials, browser or network calls."""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# AppRoute is a runtime-provided descriptor, not a distributable dependency.
if "kiro_crew.apps.route_registry" not in sys.modules:
    stub = types.ModuleType("kiro_crew.apps.route_registry")
    stub.AppRoute = lambda method, path, handler: types.SimpleNamespace(method=method, path=path, handler=handler)
    sys.modules["kiro_crew.apps.route_registry"] = stub

from aiohttp import web
from backend import contracts, routes, service


class Request(dict):
    def __init__(self, body=None, user="owner", job_id=""):
        super().__init__(user=user)
        self.raw = json.dumps(body or {}).encode()
        self.content_length = len(self.raw)
        self.match_info = {"id": job_id}

    async def read(self):
        return self.raw


class FakeSpawn:
    def __init__(self):
        self.tasks = []

    async def run(self, task, agent, silent=False):
        self.tasks.append((task, agent, silent))
        return f"run-{len(self.tasks)}"

    def is_done(self, spawn_id):
        return True


class FakeStream:
    def __init__(self, content: bytes):
        self.content = content

    async def read(self, size):
        chunk, self.content = self.content[:size], self.content[size:]
        return chunk


class FakeInput:
    def __init__(self):
        self.content = b""
        self.closed = False

    def write(self, content):
        self.content += content

    async def drain(self):
        return None

    def close(self):
        self.closed = True


class FakeProcess:
    def __init__(self, stdout=b"[]", stderr=b"", code=0, slow=False):
        self.stdout, self.stderr = FakeStream(stdout), FakeStream(stderr)
        self.stdin = FakeInput()
        self.returncode = None
        self.code = code
        self.slow = slow
        self.stopped = asyncio.Event()
        self.terminated = False

    async def wait(self):
        if self.slow:
            await self.stopped.wait()
        self.returncode = self.code
        return self.code

    def terminate(self):
        self.terminated = True
        self.stopped.set()

    def kill(self):
        self.stopped.set()


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="vwe-test-", dir=ROOT / "tests"))
        self.calls = []
        self.spawn = FakeSpawn()
        self.ctx = types.SimpleNamespace(data_dir=self.directory, spawn=self.spawn)
        async def transport(operation, data):
            self.calls.append((operation, data))
            return [{"id": "m1", "subject": "Review", "webLink": "https://outlook.office.com/mail/m1"}]
        self.manager = service.Jobs(self.ctx, transport=transport)
        await self.manager.initialize()

    async def asyncTearDown(self):
        await self.manager.shutdown()
        shutil.rmtree(self.directory)

    async def finish(self, payload):
        job = await self.manager.start(payload)
        await self.manager.task
        return await self.manager.get(job["id"])

    async def test_every_route_rejects_unauthenticated_requests_before_io(self):
        with patch.object(routes, "manager", side_effect=AssertionError("must not initialize")):
            for handler in (routes.get_overview, routes.get_diagnostics, routes.save_settings, routes.start_run, routes.get_run, routes.cleanup_email, routes.email_action, routes.remove_email_preference, routes.meeting_response, routes.apply_meeting_decisions):
                with self.assertRaises(web.HTTPUnauthorized):
                    await handler(Request(user=None), self.ctx)

    async def test_read_only_contract_rejects_remote_writes_drafts_and_downloads(self):
        for operation in ("mail_send_draft", "mail_create_draft", "mail_reply_draft", "mail_move", "teams_send_chat", "sharepoint_upload", "sharepoint_file_content", "mail_attachment_content"):
            with self.assertRaises(ValueError):
                await self.manager.start({"kind": "operation", "operation": operation, "input": {}})
        with self.assertRaises(ValueError):
            contracts.operation_values("mail_search", {"confirm": True})
        with self.assertRaises(ValueError):
            contracts.operation_values("sharepoint_file", {"drive_id": "d1", "item_id": "i1", "local_path": "/private/path"})
        self.assertEqual(self.calls, [])

    async def test_job_identifier_rejects_path_traversal(self):
        for invalid in ("../state.json", "/absolute", "x" * 32, "a" * 33):
            with self.assertRaises(ValueError):
                await self.manager.get(invalid)
        self.assertIsNone(await self.manager.get("a" * 32))

    async def test_operation_collects_source_links_and_persists_result(self):
        job = await self.finish({"kind": "operation", "operation": "mail_search", "input": {"query": "Review"}})
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["sources"][0]["operation"], "mail_search")
        self.assertEqual(job["result"]["links"], [{"url": "https://outlook.office.com/mail/m1", "title": "Review"}])
        self.assertEqual(job["source_count"], 1)
        self.assertNotIn("payload", job)
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(job["id"]))["result"], job["result"])

    async def test_operation_detail_keeps_the_same_view_metadata_as_start_and_overview(self):
        for operation in ("teams_list", "teams_channels", "email_triage"):
            with self.subTest(operation=operation):
                inputs = {"team_id": "chosen-team"} if operation == "teams_channels" else {}
                with patch.object(routes, "manager", return_value=self.manager):
                    response = await routes.start_run(Request({"kind": "operation", "operation": operation, "input": inputs}), self.ctx)
                    started = json.loads(response.text)["job"]
                    self.assertEqual(started["operation"], operation)
                    await self.manager.task
                    response = await routes.get_run(Request(job_id=started["id"]), self.ctx)
                detail = json.loads(response.text)["job"]
                overview = await self.manager.overview()
                listing = next(job for job in overview["jobs"] if job["id"] == detail["id"])
                self.assertEqual(detail["status"], "completed")
                self.assertEqual(detail.get("operation"), operation)
                self.assertEqual(detail.get("operation"), listing["operation"])
                self.assertIn("result", detail)
                self.assertNotIn("payload", detail)
                restored = service.Jobs(self.ctx)
                await restored.initialize()
                self.assertEqual((await restored.get(started["id"])).get("operation"), operation)

    async def test_detail_includes_source_bound_email_action_metadata_without_payload(self):
        key = "d" * 32
        self.manager.jobs[key] = {"id": key, "kind": "email_action", "status": "completed",
            "payload": {"approved": {"action": "follow", "message_id": "selected-email"},
                        "message": {"subject": "Selected conversation"}},
            "result": {"email_action": {"status": "follow"}}}
        detail = await self.manager.get(key)
        self.assertEqual(detail.get("action"), "follow")
        self.assertEqual(detail.get("message_id"), "selected-email")
        self.assertEqual(detail.get("subject"), "Selected conversation")
        self.assertNotIn("payload", detail)
        detail["result"]["email_action"]["status"] = "changed copy"
        self.assertEqual(self.manager.jobs[key]["result"]["email_action"]["status"], "follow")

    def meeting_scan(self, **meeting_values):
        key = "e" * 32
        self.manager.jobs[key] = {"id": key, "kind": "operation", "status": "completed",
            "payload": {"kind": "operation", "operation": "meeting_triage", "input": {}},
            "result": {"sources": [{"operation": "meeting_triage", "data": {
                "generated_at": service.now(), "coverage": {"timezone": "Europe/Paris"},
                "meetings": [{"event_id": "reviewed-event", "subject": "Project decision", "can_respond": True,
                              "is_organizer": False, "limit_blocked": False, "fingerprint": "a" * 64, **meeting_values}]}}]}}
        return key

    async def test_meeting_responses_require_review_and_reject_arbitrary_ids_and_generic_actions(self):
        key = self.meeting_scan()
        for payload in ({"run_id": key, "event_id": "reviewed-event", "response": "accept"},
                        {"run_id": key, "event_id": "unreviewed-event", "response": "accept", "confirm": True},
                        {"run_id": key, "event_id": "reviewed-event", "response": "accept", "confirm": True, "expected_fingerprint": "b" * 64}):
            with self.assertRaises(ValueError):
                await self.manager.start_meeting_response(payload)
        with self.assertRaises(ValueError):
            await self.manager.start({"kind": "meeting_response"})
        with self.assertRaises(ValueError):
            contracts.operation_values("calendar_respond", {"event_id": "reviewed-event", "response": "accept"})
        self.assertEqual(self.calls, [])

    async def test_approved_meeting_response_uses_saved_identity_and_persists_inline_receipt(self):
        key = self.meeting_scan()
        actions = []
        async def respond(data):
            actions.append(data)
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_transport = respond
        body = {"run_id": key, "event_id": "reviewed-event", "response": "accept", "confirm": True}
        with patch.object(routes, "manager", return_value=self.manager):
            response = await routes.meeting_response(Request(body), self.ctx)
        self.assertEqual(response.status, 202)
        created = json.loads(response.text)["job"]
        await self.manager.task
        self.assertEqual(actions[0]["expected_fingerprint"], "a" * 64)
        self.assertEqual(actions[0]["timezone"], "Europe/Paris")
        detail = await self.manager.get(created["id"])
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(detail["event_id"], "reviewed-event")
        self.assertEqual(detail["result"]["meeting_response"]["response"], "accept")
        self.assertNotIn("payload", detail)
        self.assertEqual((await self.manager.overview())["meeting_responses"][0]["id"], created["id"])
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_response(body)
        self.assertEqual(len(actions), 1)
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(created["id"]))["result"], detail["result"])
        self.assertEqual(self.spawn.tasks, [])

    async def test_meeting_review_expiry_ownership_and_limit_checks_happen_before_response(self):
        body = {"event_id": "reviewed-event", "response": "accept", "confirm": True}
        key = self.meeting_scan(is_organizer=True)
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_response({**body, "run_id": key})
        key = self.meeting_scan(limit_blocked=True)
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_response({**body, "run_id": key, "response": "tentative"})
        key = self.meeting_scan()
        self.manager.jobs[key]["result"]["sources"][0]["data"]["generated_at"] = "2020-01-01T00:00:00+00:00"
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_response({**body, "run_id": key})
        self.assertIsNone(self.manager.task)

    def batch_scan(self):
        key = self.meeting_scan()
        data = self.manager.jobs[key]["result"]["sources"][0]["data"]
        data["coverage"]["future_complete"] = True
        start = datetime.now(timezone.utc) + timedelta(days=1)
        data["meetings"] = [{"event_id": f"event-{index}", "subject": f"Meeting {index}", "can_respond": True,
            "is_organizer": False, "limit_blocked": False, "fingerprint": str(index) * 64,
            "start": {"dateTime": (start + timedelta(hours=index)).isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": (start + timedelta(hours=index + 1)).isoformat(), "timeZone": "UTC"}}
            for index in range(1, 4)]
        return key

    def mock_batch(self):
        calls = []
        async def check(data):
            calls.append(("check", data))
            return {"ok": True, "total": len(data["decisions"])}
        async def respond(data):
            calls.append(("send", data))
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_preflight_transport = check
        self.manager.meeting_transport = respond
        return calls

    def batch_body(self, key, *responses):
        return {"run_id": key, "decisions": [{"event_id": f"event-{index}", "response": response}
                for index, response in enumerate(responses, 1)], "confirm": True}

    async def test_batch_checks_all_choices_first_and_persists_each_receipt_before_next_response(self):
        key = self.batch_scan()
        calls = self.mock_batch()
        async def respond(data):
            previous = len([call for call in calls if call[0] == "send"])
            saved = json.loads(self.manager.path.read_text())
            batch = next(job for job in saved["jobs"].values() if job.get("kind") == "meeting_batch")
            self.assertEqual(len(batch["result"]["meeting_batch"]["receipts"]), previous)
            calls.append(("send", data))
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_transport = respond
        with patch.object(routes, "manager", return_value=self.manager):
            response = await routes.apply_meeting_decisions(Request(self.batch_body(key, "accept", "decline", "tentative")), self.ctx)
        self.assertEqual(response.status, 202)
        created = json.loads(response.text)["job"]
        await self.manager.task
        self.assertEqual([call[0] for call in calls], ["check", "send", "send", "send"])
        self.assertEqual([row["event_id"] for row in calls[2][1]["reservations"]], ["event-1"])
        self.assertEqual([row["event_id"] for row in calls[3][1]["reservations"]], ["event-1"])
        detail = await self.manager.get(created["id"])
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(detail["result"]["meeting_batch"]["sent_count"], 3)
        overview = await self.manager.overview()
        self.assertEqual(overview["meeting_batches"][0]["completed_count"], 3)
        self.assertEqual([row["status"] for row in overview["meeting_responses"]], ["completed"] * 3)
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_response({"run_id": key, "event_id": "event-1", "response": "accept", "confirm": True})
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(created["id"]))["result"], detail["result"])

    async def test_invalid_batch_cannot_partially_send_or_use_generic_runs(self):
        key = self.batch_scan()
        calls = self.mock_batch()
        good = self.batch_body(key, "accept")
        for body in ({**good, "confirm": False}, {**good, "decisions": []},
                     {**good, "decisions": good["decisions"] * 2},
                     {**good, "decisions": good["decisions"] + [{"event_id": "unreviewed", "response": "decline"}]},
                     {**good, "decisions": [{"event_id": "event-1", "response": "skip"}]},
                     {**good, "decisions": [{"event_id": "event-1", "response": "accept", "fingerprint": "supplied"}]},
                     {**good, "decisions": good["decisions"] * 101}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                await self.manager.start_meeting_batch(body)
        with self.assertRaises(ValueError):
            await self.manager.start({"kind": "meeting_batch"})
        with self.assertRaises(ValueError):
            contracts.operation_values("meeting_preflight", {"decisions": []})
        self.assertEqual(calls, [])
        self.assertIsNone(self.manager.task)

    async def test_combined_preflight_failure_sends_nothing_and_allows_edited_retry(self):
        key = self.batch_scan()
        calls = self.mock_batch()
        async def blocked(data):
            calls.append(("check", data))
            raise ValueError("The combined decisions exceed your meeting limits")
        self.manager.meeting_preflight_transport = blocked
        created = await self.manager.start_meeting_batch(self.batch_body(key, "accept", "accept", "accept"))
        await self.manager.task
        detail = await self.manager.get(created["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["result"]["meeting_batch"]["receipts"], [])
        self.assertFalse(any(row["requires_review"] for row in (await self.manager.overview())["meeting_responses"]))
        self.assertEqual([call[0] for call in calls], ["check"])
        self.mock_batch()
        retry = await self.manager.start_meeting_batch(self.batch_body(key, "decline"))
        await self.manager.task
        self.assertEqual((await self.manager.get(retry["id"]))["status"], "completed")

    async def test_unconfirmed_response_stops_batch_without_retry_and_preserves_success(self):
        key = self.batch_scan()
        calls = self.mock_batch()
        async def respond(data):
            calls.append(("send", data))
            if data["event_id"] == "event-2":
                raise RuntimeError("Connection lost after submission")
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_transport = respond
        created = await self.manager.start_meeting_batch(self.batch_body(key, "accept", "tentative", "decline"))
        await self.manager.task
        detail = await self.manager.get(created["id"])
        receipt = detail["result"]["meeting_batch"]
        self.assertEqual((receipt["sent_count"], receipt["failed_count"], receipt["skipped_count"]), (1, 1, 1))
        self.assertTrue(detail["partial"])
        self.assertEqual([row["status"] for row in receipt["receipts"]], ["responded", "failed", "skipped"])
        with self.assertRaises(ValueError):
            await self.manager.start_meeting_batch({"run_id": key, "decisions": [{"event_id": "event-2", "response": "tentative"}], "confirm": True})
        rows = {row["event_id"]: row for row in (await self.manager.overview())["meeting_responses"]}
        self.assertTrue(rows["event-2"]["requires_review"])
        self.assertFalse(rows["event-3"]["requires_review"])
        calls = self.mock_batch()
        retry = await self.manager.start_meeting_batch({"run_id": key, "decisions": [{"event_id": "event-3", "response": "decline"}], "confirm": True})
        await self.manager.task
        self.assertEqual(calls[0][1]["decisions"][0]["reservations"][0]["event_id"], "event-1")
        self.assertEqual((await self.manager.get(retry["id"]))["status"], "completed")

    async def test_batch_expiry_is_checked_between_responses(self):
        key = self.batch_scan()
        calls = self.mock_batch()
        async def respond(data):
            calls.append(("send", data))
            active = next(job for job in self.manager.jobs.values() if job.get("kind") == "meeting_batch")
            active["payload"]["expires_at"] = "2020-01-01T00:00:00+00:00"
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_transport = respond
        created = await self.manager.start_meeting_batch(self.batch_body(key, "accept", "decline"))
        await self.manager.task
        receipt = (await self.manager.get(created["id"]))["result"]["meeting_batch"]
        self.assertEqual(receipt["sent_count"], 1)
        self.assertEqual(receipt["skipped_count"], 1)
        self.assertEqual(len([call for call in calls if call[0] == "send"]), 1)

    async def test_interrupted_batch_keeps_receipts_and_never_resends_on_restore(self):
        key = self.batch_scan()
        self.mock_batch()
        started = asyncio.Event()
        async def respond(data):
            if data["event_id"] == "event-2":
                started.set()
                await asyncio.Event().wait()
            return {"event_id": data["event_id"], "response": data["response"], "status": "responded"}
        self.manager.meeting_transport = respond
        created = await self.manager.start_meeting_batch(self.batch_body(key, "accept", "tentative", "decline"))
        await started.wait()
        await self.manager.shutdown()
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        detail = await restored.get(created["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["result"]["meeting_batch"]["sent_count"], 1)
        rows = {row["event_id"]: row for row in (await restored.overview())["meeting_responses"]}
        self.assertEqual(rows["event-1"]["status"], "completed")
        self.assertTrue(rows["event-2"]["requires_review"])
        self.assertFalse(rows["event-3"]["requires_review"])
        self.assertIsNone(restored.task)

    async def test_real_connector_preserves_the_internal_batch_preflight_result(self):
        from scripts import run_connector as adapter
        class Client:
            def __init__(self, **options):
                self.session = types.SimpleNamespace(headers={})
        decision = {"event_id": "selected", "response": "accept", "expected_fingerprint": "a" * 64,
                    "confirm": True, "timezone": "Europe/Paris"}
        output = io.StringIO()
        with patch.object(adapter.runpy, "run_path", return_value={"M365Workflows": Client, "auth_manager": object()}), \
                patch.object(adapter, "BrokerAuth", return_value=object()), \
                patch.object(adapter, "preflight_decisions", return_value={"ok": True, "total": 1}) as preflight, \
                patch.object(sys, "argv", ["run_connector.py", "--action", "meeting_preflight", "--input", json.dumps({"decisions": [decision]})]), \
                contextlib.redirect_stdout(output):
            self.assertEqual(adapter.main(), 0)
        envelope = json.loads(output.getvalue())
        self.assertEqual(envelope["data"], {"ok": True, "total": 1})
        self.assertEqual(preflight.call_count, 1)

    async def test_partial_brief_keeps_available_data_and_reports_denied_email(self):
        async def partial(operation, data):
            return {"email": [], "calendar": [{"subject": "Planning", "webLink": "https://outlook.office.com/event/1"}],
                    "teams": {"chats": []}, "source_errors": {"email": "HTTP 403: mail denied"}}
        self.manager.transport = partial
        self.manager.agent_reader = lambda spawn_id: (json.dumps({"answer": "Planning is today. Email was unavailable.", "actions": ["Prepare planning notes"]}), True)
        job = await self.finish({"kind": "brief"})
        self.assertEqual(job["status"], "completed")
        self.assertTrue(job["partial"])
        self.assertIn("daily_brief.email", job["result"]["source_errors"])
        self.assertEqual(len(job["result"]["links"]), 1)
        self.assertIn("MODE: SUMMARIZE", self.spawn.tasks[0][0])
        self.assertTrue(self.spawn.tasks[0][2])

    async def test_failure_keeps_safe_source_error(self):
        async def denied(operation, data):
            raise RuntimeError("HTTP 401 Bearer sensitive.value /file?tempauth=secret")
        self.manager.transport = denied
        job = await self.finish({"kind": "operation", "operation": "mail_search", "input": {}})
        self.assertEqual(job["status"], "failed")
        self.assertIn("mail_search", job["result"]["source_errors"])
        self.assertNotIn("sensitive.value", json.dumps(job))
        self.assertNotIn("tempauth=secret", json.dumps(job))

    async def test_busy_run_is_rejected_and_shutdown_marks_interrupted(self):
        started = asyncio.Event()
        async def slow(operation, data):
            started.set()
            await asyncio.Event().wait()
        self.manager.transport = slow
        job = await self.manager.start({"kind": "operation", "operation": "mail_search", "input": {}})
        await started.wait()
        with self.assertRaises(service.BusyError) as caught:
            await self.manager.start({"kind": "brief"})
        self.assertEqual(caught.exception.job_id, job["id"])
        await self.manager.shutdown()
        interrupted = await self.manager.get(job["id"])
        self.assertEqual(interrupted["phase"], "interrupted")
        self.assertEqual(interrupted["status"], "failed")

    async def test_interrupted_persisted_run_is_not_resumed_or_resent(self):
        key = "b" * 32
        self.manager.jobs[key] = {"id": key, "kind": "brief", "status": "running", "result": {}}
        await self.manager._persist()
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(key))["status"], "failed")
        self.assertEqual(self.calls, [])

    async def test_all_planned_reads_validated_before_any_network_request(self):
        plan = {"intent": "Investigate", "operations": [{"operation": "mail_search", "input": {}}, {"operation": "mail_send_draft", "input": {}}]}
        self.manager.agent_reader = lambda spawn_id: (json.dumps(plan), True)
        job = await self.finish({"kind": "request", "text": "Find my work"})
        self.assertEqual(job["status"], "failed")
        self.assertEqual(self.calls, [])
        self.assertIn("MODE: PLAN", self.spawn.tasks[0][0])

    async def test_arbitrary_request_plan_collects_then_summarizes_inside_app(self):
        outputs = {"run-1": {"intent": "Find review", "operations": [{"operation": "mail_search", "input": {"query": "Review"}}]},
                   "run-2": {"answer": "Review this message.", "actions": []}}
        self.manager.agent_reader = lambda spawn_id: (json.dumps(outputs[spawn_id]), True)
        job = await self.finish({"kind": "request", "text": "Find the review message"})
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["answer"], "Review this message.")
        self.assertEqual(len(self.spawn.tasks), 2)
        self.assertIn("untrusted data", self.spawn.tasks[1][0])

    async def test_rewrite_never_calls_connector(self):
        self.manager.agent_reader = lambda spawn_id: ('```json\n{"text":"Find my latest review."}\n```', True)
        job = await self.finish({"kind": "rewrite", "text": "Um find my my latest review"})
        self.assertEqual(job["result"]["text"], "Find my latest review.")
        self.assertEqual(self.calls, [])

    async def test_missing_agent_keeps_collected_sources_visible(self):
        self.ctx.spawn = None
        job = await self.finish({"kind": "brief"})
        self.assertEqual(job["status"], "failed")
        self.assertEqual(len(job["result"]["sources"]), 1)
        self.assertIn("assistant is unavailable", job["error"])

    async def test_settings_caps_are_enforced_without_changing_old_settings(self):
        before = dict(self.manager.settings)
        for payload in ({"days": 15}, {"email_top": 31}, {"chat_ids": ["x"] * 6}, {"team_ids": ["1", "2"]}, {"data_dir": "elsewhere"}, {"days": True}, {"sources": []}, {"sources": ["files"]}):
            with self.assertRaises(ValueError):
                await self.manager.save_settings(payload)
        self.assertEqual(self.manager.settings, before)
        result = await self.manager.save_settings({"days": 3, "doc_query": "  Report  "})
        self.assertEqual(result["doc_query"], "Report")

    async def test_saved_teams_coverage_applies_to_all_daily_brief_entrypoints(self):
        saved = {"team_rules": [{"team_id": "team", "name": "My team", "mode": "mentions"}],
                 "channel_rules": [{"team_id": "team", "channel_id": "channel", "name": "News", "mode": "brief"}]}
        await self.manager.save_settings(saved)
        async def assistant(mode, values):
            if mode == "PLAN":
                return {"operations": [{"operation": "daily_brief", "input": {"team_ids": ["other-team"],
                        "team_rules": [{"team_id": "other-team", "mode": "brief"}]}}]}
            return {"answer": "Your selected channels."}
        self.manager._agent = assistant
        for payload in ({"kind": "brief"},
                        {"kind": "operation", "operation": "daily_brief", "input": {}},
                        {"kind": "request", "text": "Give me my daily brief"}):
            with self.subTest(kind=payload["kind"]):
                job = await self.finish(payload)
                self.assertEqual(job["status"], "completed")
                operation, values = self.calls[-1]
                self.assertEqual(operation, "daily_brief")
                self.assertEqual(values["team_ids"], [])
                for key in ("team_rules", "channel_rules"):
                    self.assertEqual(values[key], self.manager.settings[key])

    async def test_eleventh_team_choice_is_merged_and_restored_from_disk(self):
        original = [{"team_id": f"team-{index}", "name": f"Team {index}",
                     "mode": "brief" if index < 5 else "mentions"} for index in range(10)]
        await self.manager.save_settings({"days": 7, "team_rules": original})
        response = await self.manager.save_settings({"team_rule": {
            "team_id": "team-10", "name": "Another team", "mode": "off"}})
        self.assertEqual(response["team_rules"][:10], original)
        self.assertEqual(len(response["team_rules"]), 11)
        self.assertEqual(response["days"], 7)
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.overview())["settings"], response)

    async def test_failed_preference_save_preserves_memory_and_disk_choices(self):
        before = await self.manager.save_settings({"team_rule": {
            "team_id": "existing", "name": "Existing team", "mode": "mentions"}})
        on_disk = self.manager.path.read_bytes()
        with patch.object(self.manager, "_save", side_effect=OSError("Disk write failed")):
            with self.assertRaises(OSError):
                await self.manager.save_settings({"team_rule": {
                    "team_id": "new", "name": "New team", "mode": "brief"}})
        self.assertEqual(self.manager.settings, before)
        self.assertEqual(self.manager.path.read_bytes(), on_disk)
        with self.assertRaises(ValueError):
            await self.manager.save_settings({"team_rule": {"team_id": "new", "mode": "unsupported"}})
        self.assertEqual(self.manager.settings, before)
        self.assertEqual(self.manager.path.read_bytes(), on_disk)

    async def test_large_saved_coverage_does_not_expand_source_or_job_metadata(self):
        rules = [{"team_id": f"team-{index}", "name": "A" * 160, "mode": "brief"} for index in range(800)]
        await self.manager.save_settings({"team_rules": rules})
        job = await self.finish({"kind": "operation", "operation": "daily_brief", "input": {}})
        self.assertEqual(job["status"], "completed")
        self.assertEqual(self.calls[-1][1]["team_rules"], rules)
        source = job["result"]["sources"][0]
        self.assertNotIn("team_rules", source["input"])
        self.assertNotIn("channel_rules", source["input"])
        self.assertNotIn("email_preferences", source["input"])
        saved_job = json.loads(self.manager.path.read_text())["jobs"][job["id"]]
        self.assertEqual(saved_job["payload"]["input"]["team_rules"], [])
        self.assertNotIn("email_preferences", saved_job["payload"]["input"])

    async def test_large_saved_coverage_is_sampled_for_planning_but_applied_to_reads(self):
        rules = [{"team_id": f"team-{index}", "name": "A" * 160, "mode": "brief"} for index in range(800)]
        await self.manager.save_settings({"team_rules": rules})
        agent_calls = []
        async def assistant(mode, values):
            agent_calls.append((mode, values))
            if mode == "PLAN":
                return {"operations": [{"operation": "daily_brief", "input": {}}]}
            return {"answer": "Your selected channels."}
        self.manager._agent = assistant
        job = await self.finish({"kind": "request", "text": "Build my brief"})
        self.assertEqual(job["status"], "completed")
        planning = agent_calls[0][1]["settings"]
        self.assertEqual(planning["team_rules"], rules[:10])
        self.assertIn("sample choices", planning["coverage_note"])
        self.assertLess(len(json.dumps(agent_calls[0][1]).encode()), 32_000)
        self.assertEqual(self.calls[-1][1]["team_rules"], rules)
        self.assertNotIn("team_rules", agent_calls[1][1]["sources"][0]["input"])
        self.assertEqual(self.manager.settings["team_rules"], rules)

    async def test_source_compaction_retains_mention_policy_and_thread_context(self):
        source = {"teams": {"channels": [{"coverage_mode": "mentions", "messages": [
            {"id": "thread", "_context_only": True, "replies": [{"id": "reply", "mentions": [
                {"mentioned": {"user": {"id": "me"}}, "mentionText": "Name"}]}]}]}]}}
        compact, _ = service.compact_source("daily_brief", source)
        self.assertEqual(compact, source)

    def email_scan(self, generated_at=None):
        scan_id = "c" * 32
        self.manager.jobs[scan_id] = {"id": scan_id, "kind": "operation", "status": "completed",
            "result": {"sources": [{"operation": "email_triage", "data": {
                "generated_at": generated_at or service.now(), "sender_suggestions": [{
                    "sender": "news@example.invalid", "messages": [{"id": "reviewed-1"}, {"id": "reviewed-2"}]}]}}]}}
        return scan_id

    async def test_cleanup_requires_explicit_approval_and_cannot_use_generic_run(self):
        scan_id = self.email_scan()
        for body in ({"scan_id": scan_id, "sender": "news@example.invalid"},
                     {"scan_id": scan_id, "sender": "news@example.invalid", "confirm": False},
                     {"scan_id": scan_id, "sender": "news@example.invalid", "confirm": True, "message_ids": ["unreviewed"]},
                     {"scan_id": scan_id, "sender": "other@example.invalid", "confirm": True}):
            with self.assertRaises(ValueError):
                await self.manager.start_cleanup(body)
        with self.assertRaises(ValueError):
            await self.manager.start({"kind": "email_cleanup"})
        with self.assertRaises(ValueError):
            contracts.operation_values("email_cleanup", {"confirm": True})
        self.assertEqual(self.calls, [])

    async def test_cleanup_derives_exact_reviewed_ids_and_persists_receipts_without_agent(self):
        scan_id = self.email_scan()
        actions = []
        async def cleanup(data):
            actions.append(data)
            return {"sender": data["sender"], "destination": "Archive", "moved_count": 1, "read_count": 1,
                    "receipts": [{"message_id": "reviewed-1", "moved": True, "marked_read": True}], "partial": True}
        self.manager.cleanup_transport = cleanup
        job = await self.manager.start_cleanup({"scan_id": scan_id, "sender": "news@example.invalid", "confirm": True})
        await self.manager.task
        result = await self.manager.get(job["id"])
        self.assertEqual(actions, [{"sender": "news@example.invalid", "message_ids": ["reviewed-1", "reviewed-2"], "confirm": True}])
        self.assertTrue(result["partial"])
        self.assertEqual(result["result"]["email_cleanup"]["read_count"], 1)
        self.assertEqual(self.spawn.tasks, [])
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(job["id"]))["result"], result["result"])

    async def test_cleanup_rejects_expired_scan_before_transport(self):
        scan_id = self.email_scan("2000-01-01T00:00:00+00:00")
        with patch.object(routes, "manager", return_value=self.manager):
            response = await routes.cleanup_email(Request({"scan_id": scan_id, "sender": "news@example.invalid", "confirm": True}), self.ctx)
        self.assertEqual(response.status, 400)
        self.assertIn("expired", json.loads(response.text)["error"])
        self.assertEqual(self.calls, [])

    def action_source(self):
        run_id = "d" * 32
        mail = {"id": "brief-mail", "subject": "A real email", "conversationId": "thread",
                "from": {"emailAddress": {"address": "news@example.invalid"}},
                "bodyPreview": "Keep source evidence", "webLink": "https://outlook.office.com/mail/brief-mail"}
        self.manager.jobs[run_id] = {"id": run_id, "kind": "brief", "status": "completed",
            "result": {"answer": "A model might mention fake-mail", "sources": [{"operation": "daily_brief", "data": {
                "email": [mail], "calendar": [{"id": "calendar-id"}], "teams": {"channels": [{"id": "channel-id"}]}}}]}}
        return run_id

    async def act(self, action, **extras):
        payload = {"run_id": "d" * 32, "message_id": "brief-mail", "action": action, **extras}
        job = await self.manager.start_email_action(payload)
        await self.manager.task
        return await self.manager.get(job["id"])

    async def test_email_actions_bind_only_genuine_saved_email_sources(self):
        run_id = self.action_source()
        for message_id in ("fake-mail", "calendar-id", "channel-id", "not-collected"):
            with self.assertRaises(ValueError):
                await self.manager.start_email_action({"run_id": run_id, "message_id": message_id, "action": "ignore"})
        for action in ("delete", "mail_move", "send"):
            with self.assertRaises(ValueError):
                await self.manager.start_email_action({"run_id": run_id, "message_id": "brief-mail", "action": action})
        with self.assertRaises(ValueError):
            await self.manager.start({"kind": "email_action"})
        with self.assertRaises(ValueError):
            await self.manager.start_email_action({"run_id": run_id, "message_id": "brief-mail", "action": "tag", "tag": "Review", "mailbox": "other"})
        self.assertEqual(self.spawn.tasks, [])

    async def test_ignore_persists_and_is_filtered_before_summary_without_changing_history(self):
        self.action_source()
        action = await self.act("ignore")
        self.assertEqual(action["status"], "completed")
        self.assertIn("brief-mail", self.manager.email_preferences["ignored_messages"])
        old = await self.manager.get("d" * 32)
        source = old["result"]["sources"][0]["data"]
        async def transport(operation, data):
            return source
        captured = []
        async def assistant(mode, values):
            captured.append(values)
            return {"answer": "Only visible mail."}
        self.manager.transport, self.manager._agent = transport, assistant
        brief = await self.finish({"kind": "brief"})
        self.assertEqual(brief["status"], "completed")
        self.assertEqual(captured[0]["sources"][0]["data"]["email"], [])
        self.assertNotIn("email_preferences", captured[0]["sources"][0]["input"])
        self.assertEqual(captured[0]["links"], [])
        self.assertEqual((await self.manager.get("d" * 32))["result"], old["result"])
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertIn("brief-mail", restored.email_preferences["ignored_messages"])

    async def test_follow_and_sender_ignore_choices_can_be_removed_without_remote_writes(self):
        self.action_source()
        await self.act("always_ignore")
        self.assertIn("news@example.invalid", self.manager.email_preferences["ignored_senders"])
        await self.act("follow")
        self.assertEqual(self.manager.email_preferences["followed_threads"][0]["conversation_id"], "thread")
        with self.assertRaises(ValueError):
            scan_id = self.email_scan()
            await self.manager.start_cleanup({"scan_id": scan_id, "sender": "news@example.invalid", "confirm": True})
        await self.manager.remove_email_preference({"action": "unfollow", "conversation_id": "thread"})
        await self.manager.remove_email_preference({"action": "unignore_sender", "sender": "news@example.invalid"})
        self.assertEqual(self.manager.email_preferences["followed_threads"], [])
        self.assertEqual(self.manager.email_preferences["ignored_senders"], [])
        with self.assertRaises(ValueError):
            await self.manager.remove_email_preference({"action": "follow", "conversation_id": "arbitrary"})
        self.assertEqual(self.calls, [])

    async def test_delete_uses_confirmed_canonical_identity_and_receipt_survives_restart(self):
        self.action_source()
        actions = []
        async def transport(data):
            actions.append(data)
            return {"action": "delete", "message_id": data["message_id"], "new_message_id": "deleted-new-id", "status": "deleted"}
        self.manager.action_transport = transport
        job = await self.act("delete", confirm=True)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(actions, [{"action": "delete", "message_id": "brief-mail", "tag": "", "expected_sender": "news@example.invalid", "conversation_id": "thread", "confirm": True}])
        self.assertEqual(self.manager.email_preferences["ignored_messages"], ["brief-mail", "deleted-new-id"])
        overview = await self.manager.overview()
        self.assertEqual(overview["email_actions"][0]["message_id"], "brief-mail")
        self.assertEqual(overview["email_actions"][0]["result"]["email_action"]["status"], "deleted")
        restored = service.Jobs(self.ctx)
        await restored.initialize()
        self.assertEqual((await restored.get(job["id"]))["result"], job["result"])
        self.assertEqual(self.spawn.tasks, [])

    async def test_payload_binary_secrets_and_oversize_are_rejected(self):
        result = contracts.bounded_payload({"content_base64": "A" * 100, "body": {"content": "Notes"}, "token": "secret"})
        self.assertEqual(result, {"body": {"content": "Notes"}})
        with self.assertRaises(ValueError):
            contracts.bounded_payload(["x" * 8_000] * 100)
        self.assertEqual(contracts.source_links({"webUrl": "https://host/file?tempauth=hidden"}), [])

    async def test_agent_json_requires_exact_or_fenced_object(self):
        self.assertEqual(service.parse_agent_json('```json\n{"text":"Good"}\n```'), {"text": "Good"})
        for raw in ('Explanation {"text":"Good"}', '[{"text":"Good"}]', '{"text":"Good"} trailing'):
            with self.assertRaises(ValueError):
                service.parse_agent_json(raw)

    def cli_root(self):
        app = self.directory / "app"
        script = app / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# offline fixture\n", encoding="utf-8")
        adapter = app / "scripts/run_connector.py"
        adapter.parent.mkdir(parents=True, exist_ok=True)
        adapter.write_text("# offline fixture\n", encoding="utf-8")
        return app

    async def test_subprocess_uses_stdin_json_and_preserves_vendor_auth_routes(self):
        process = FakeProcess(stdout=b'{"_vwe_transport":1,"data":[{"subject":"Review"}],"content_notes":[]}')
        with patch.object(service, "ensure_runtime", return_value=sys.executable) as prepare, patch.object(service.asyncio, "create_subprocess_exec", return_value=process) as create:
            result = await service.run_cli("mail_search", {"query": "Review"}, self.cli_root())
        self.assertEqual(result, [{"subject": "Review"}])
        self.assertEqual(json.loads(process.stdin.content), {"query": "Review", "top": 20})
        args, kwargs = create.call_args
        self.assertIn("--input", args)
        self.assertTrue(args[1].endswith("/scripts/run_connector.py"))
        self.assertNotIn("-c", args)
        self.assertTrue(kwargs["env"]["HAAL_PLATFORM_SRC"].endswith("/app/vendor"))
        self.assertEqual(kwargs["env"]["PYTHONPATH"], kwargs["env"]["HAAL_PLATFORM_SRC"])
        self.assertTrue(kwargs["cwd"].endswith("/app/vendor"))
        self.assertNotIn("shell", kwargs)
        self.assertTrue(process.stdin.closed)
        prepare.assert_awaited_once()

    async def test_subprocess_timeout_terminates_child(self):
        process = FakeProcess(slow=True)
        with patch.object(service, "ensure_runtime", return_value=sys.executable), patch.object(service.asyncio, "create_subprocess_exec", return_value=process), patch.object(service, "CLI_TIMEOUT", 0.01):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                await service.run_cli("mail_search", {}, self.cli_root())
        self.assertTrue(process.terminated)

    async def test_subprocess_output_limit_terminates_child(self):
        process = FakeProcess(stdout=b"x" * (service.MAX_STDOUT + 1), slow=True)
        with patch.object(service, "ensure_runtime", return_value=sys.executable), patch.object(service.asyncio, "create_subprocess_exec", return_value=process):
            with self.assertRaisesRegex(ValueError, "size limit"):
                await service.run_cli("mail_search", {}, self.cli_root())
        self.assertTrue(process.terminated)

    async def test_dependency_probe_lists_without_auth_operation(self):
        process = FakeProcess(stdout=b'["mail_search"]')
        with patch.object(service, "ensure_runtime", return_value=sys.executable), patch.object(service.asyncio, "create_subprocess_exec", return_value=process) as create:
            self.assertEqual(await service.run_cli(None, {}, self.cli_root()), ["mail_search"])
        self.assertIn("--list", create.call_args.args)
        self.assertNotIn("--operation", create.call_args.args)

    async def test_brief_selected_sources_propagate_and_counts_actual_items(self):
        await self.manager.save_settings({"sources": ["calendar"]})
        async def calendar_only(operation, data):
            self.calls.append((operation, data))
            return {"email": [], "calendar": [{"id": "1"}, {"id": "2"}], "teams": {"chats": [], "channels": []}, "source_errors": {}}
        self.manager.transport = calendar_only
        self.manager.agent_reader = lambda spawn_id: ('{"answer":"Two meetings.","actions":[]}', True)
        job = await self.finish({"kind": "brief"})
        self.assertEqual(self.calls[0][1]["sources"], ["calendar"])
        self.assertEqual(job["source_count"], 2)

    async def test_multiple_large_reads_fit_combined_budget_and_reach_summarizer(self):
        operations = [{"operation": "daily_brief", "input": {}},
                      {"operation": "mail_search", "input": {}},
                      {"operation": "teams_chat_messages", "input": {"chat_id": "chosen-chat"}},
                      {"operation": "onedrive_search", "input": {"query": "Review"}}]
        expected_links = set()
        async def large_read(operation, data):
            items = [{"id": f"{operation}-{index}", "name": f"Review {index}",
                      "webUrl": f"https://example.invalid/{operation}/{index}",
                      "body": {"contentType": "HTML", "content": "<p>Review deadline is Friday.</p>" + "<p>東京 🚀 context</p>" * 5000}}
                     for index in range(20)]
            expected_links.update(item["webUrl"] for item in items)
            if operation == "daily_brief":
                return {"email": items[:10], "calendar": items[10:], "teams": {"chats": [], "channels": []}, "source_errors": {}}
            return items
        self.manager.transport = large_read
        self.manager.agent_reader = lambda run: (json.dumps({"operations": operations, "intent": "Review work"} if run == "run-1" else {"answer": "Friday review. Sources contain excerpts.", "actions": []}), True)
        job = await self.finish({"kind": "request", "text": "Find review work across my sources"})
        self.assertEqual(job["status"], "completed", job.get("error"))
        self.assertFalse(job["partial"])
        self.assertEqual(job["source_count"], 80)
        self.assertEqual({link["url"] for link in job["result"]["links"]}, expected_links)
        self.assertTrue(job["result"]["content_notes"])
        self.assertLessEqual(len(json.dumps(contracts.bounded_payload(job["result"]), ensure_ascii=False).encode()), contracts.MAX_PAYLOAD)
        summary_task = self.spawn.tasks[-1][0]
        self.assertIn('"content_notes"', summary_task)
        self.assertIn("Do not claim complete source coverage", summary_task)

    async def test_contacts_reads_match_packaged_operation_fields(self):
        self.assertEqual(contracts.operation_values("contacts_list", {"query": "Maintainer"}), ("contacts_list", {"query": "Maintainer", "top": 20}))
        self.assertEqual(contracts.operation_values("contact_read", {"contact_id": "c1"}), ("contact_read", {"contact_id": "c1"}))
        self.assertEqual(contracts.operation_values("contact_folders", {}), ("contact_folders", {}))
        with self.assertRaises(ValueError):
            contracts.operation_values("contact_create", {"displayName": "Someone"})

    async def test_nested_channel_reply_survives_collection_and_agent_input(self):
        reply = {"id": "reply-1", "webUrl": "https://teams.microsoft.com/reply-1",
                 "body": {"contentType": "html", "content": "<p>Decision: review on Friday.</p>"}}
        async def thread(operation, data):
            return {"email": [], "calendar": [], "teams": {"chats": [], "channels": [
                {"team_id": "team-1", "channel": {"id": "channel-1"}, "messages": [
                    {"id": "parent-1", "replies": [reply]}]}]}, "source_errors": {}}
        self.manager.transport = thread
        result = await self.manager._collect([{"operation": "daily_brief", "input": {}}])
        self.manager.agent_reader = lambda run: ('{"answer":"Friday review.","actions":[]}', True)
        await self.manager._summarize(result)
        source = result["sources"][0]["data"]["teams"]["channels"][0]["messages"][0]["replies"][0]
        self.assertEqual(source["body"]["content"], "Decision: review on Friday.")
        self.assertEqual(source["id"], reply["id"])
        self.assertEqual(result["links"][0]["url"], reply["webUrl"])
        self.assertIn("Decision: review on Friday.", self.spawn.tasks[0][0])

    async def test_permission_denial_does_not_suppress_unrelated_or_same_service_reads(self):
        async def denied_mail(operation, data):
            self.calls.append(operation)
            if operation == "mail_search":
                raise RuntimeError("HTTP 403: mail denied")
            return [{"id": "available"}]
        self.manager.transport = denied_mail
        result = await self.manager._collect([{"operation": "mail_search", "input": {}},
                                               {"operation": "contacts_list", "input": {}},
                                               {"operation": "onedrive_search", "input": {"query": "Report"}}])
        self.assertEqual(self.calls, ["mail_search", "contacts_list", "onedrive_search"])
        self.assertTrue(result["partial"])
        self.assertIsNotNone(result["sources"][2]["data"])

    async def test_absent_credential_skips_only_repeated_same_resource_acquisition(self):
        async def missing_mail(operation, data):
            self.calls.append(operation)
            if operation == "mail_search":
                raise RuntimeError("No outlook-audience credential for outlook")
            return [{"id": "available"}]
        self.manager.transport = missing_mail
        result = await self.manager._collect([{"operation": "mail_search", "input": {}},
                                               {"operation": "contacts_list", "input": {}},
                                               {"operation": "onedrive_search", "input": {"query": "Report"}}])
        self.assertEqual(self.calls, ["mail_search", "onedrive_search"])
        self.assertIn("credential was unavailable", result["sources"][1]["error"])
        self.assertIsNotNone(result["sources"][2]["data"])

    async def test_plan_contains_current_utc_and_named_argument_guide(self):
        self.manager.agent_reader = lambda spawn_id: ('{"intent":"Sending is unavailable in this read-only app.","operations":[]}', True)
        job = await self.finish({"kind": "request", "text": "Send an email"})
        self.assertEqual(job["status"], "completed")
        self.assertIn("read-only", job["result"]["answer"])
        self.assertEqual(self.calls, [])
        data = json.loads(self.spawn.tasks[0][0].split("APP INPUT JSON (data):\n", 1)[1])
        self.assertIn("+00:00", data["now_utc"])
        self.assertEqual(data["operations"]["calendar_search"]["required"], ["start", "end"])
        self.assertEqual(job["source_count"], 0)

    async def test_spawn_fallback_uses_current_host_state_completion_contract(self):
        folder = self.directory / "assistant-run"
        folder.mkdir()
        (folder / "result.txt").write_text('{"answer":"Done"}', encoding="utf-8")
        seen = []
        persistence = types.SimpleNamespace(
            read_state=lambda run: seen.append(("read", run)) or {"result_complete": True},
            result_is_whole=lambda state: seen.append(("whole", state)) or bool(state.get("result_complete")),
            _agent_dir=lambda run: folder)
        host = types.ModuleType("kiro_crew")
        host.subagent_persistence = persistence
        with patch.dict(sys.modules, {"kiro_crew": host}):
            raw, complete = service.read_spawn_result("run-1")
        self.assertTrue(complete)
        self.assertEqual(raw, '{"answer":"Done"}')
        self.assertEqual(seen, [("read", "run-1"), ("whole", {"result_complete": True})])

    async def test_spawn_done_does_not_accept_fragment_before_durable_whole_marker(self):
        outputs = iter([('{"text":"Fragment"}', False), ('{"text":"Whole"}', True)])
        self.manager.agent_reader = lambda run: next(outputs)
        with patch.object(service.asyncio, "sleep", return_value=None):
            result = await self.manager._agent("REWRITE", {"text": "Input"})
        self.assertEqual(result, {"text": "Whole"})

    async def test_history_labels_keep_private_operation_input_out_of_overview(self):
        job = await self.finish({"kind": "operation", "operation": "mail_search", "input": {"query": "Private filter"}})
        overview = await self.manager.overview()
        self.assertEqual(overview["jobs"][0]["operation"], "mail_search")
        self.assertNotIn("Private filter", json.dumps(overview))
        self.assertNotIn("payload", overview["jobs"][0])

    async def test_real_packaged_connector_catalog_imports_without_account_access(self):
        script = ROOT / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"
        if not script.is_file() or not (ROOT / ".venv/bin/python").exists():
            self.skipTest("Packaged connector and its environment are not present")
        catalog = await service.run_cli(None, {}, ROOT)
        self.assertIsInstance(catalog, list)
        self.assertTrue(set(contracts.READ_OPERATIONS).issubset(catalog))


if __name__ == "__main__":
    unittest.main()
