"""Offline source-bound chat actions. No Microsoft requests or membership changes."""
from __future__ import annotations

import asyncio
import copy
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import service
from backend.source_content import compact_source
from backend.teams_coverage import compact_brief

ROOT = Path(__file__).resolve().parents[1]


class ChatLeaveJobsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="vwe-chat-jobs-", dir=ROOT / "tests")
        self.ctx = types.SimpleNamespace(data_dir=Path(self.temp.name), spawn=None)
        self.reads, self.leaves = [], []
        self.review = {"chat": {"id": "chat-one", "topic": "Working group", "chatType": "group"},
                       "approved": {"chat_id": "chat-one", "expected_user_id": "owner",
                                    "expected_membership_id": "own-membership",
                                    "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()},
                       "can_leave": True}

        async def read(operation, data):
            self.reads.append((operation, copy.deepcopy(data)))
            return copy.deepcopy(self.review) if operation == "chat_leave_review" else []

        async def leave(data):
            self.leaves.append(copy.deepcopy(data))
            return {"chat_id": data["chat_id"], "left": True, "status": "left"}

        self.manager = service.Jobs(self.ctx, transport=read, chat_leave_transport=leave)

    async def asyncTearDown(self):
        await self.manager.shutdown()
        self.temp.cleanup()

    async def reviewed(self):
        previous_leaves = len(self.leaves)
        run = await self.manager.start({"kind": "operation", "operation": "chat_leave_review",
                                        "input": {"chat_id": "chat-one"}})
        await self.manager.task
        self.assertEqual((await self.manager.get(run["id"]))["status"], "completed")
        self.assertEqual(len(self.leaves), previous_leaves)
        return {"run_id": run["id"], "chat_id": "chat-one", "confirm": True}

    async def test_attention_and_review_do_not_leave_chat(self):
        await self.manager.save_settings({"chat_rule": {"chat_id": "chat-one", "name": "Working group", "mode": "off"}})
        await self.reviewed()
        self.assertEqual(self.leaves, [])

    async def test_confirmed_leave_uses_stored_self_identity_and_restores_receipt(self):
        await self.manager.save_settings({"chat_rule": {"chat_id": "other", "name": "Another chat", "mode": "mentions"}})
        payload = await self.reviewed()
        run = await self.manager.start_chat_leave(payload)
        await self.manager.task
        detail = await self.manager.get(run["id"])
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(self.leaves, [self.review["approved"]])
        self.assertTrue(detail["result"]["chat_leave"]["left"])
        reopened = service.Jobs(self.ctx)
        overview = await reopened.overview()
        self.assertEqual(overview["chat_leaves"][0]["chat_id"], "chat-one")
        self.assertTrue(overview["chat_leaves"][0]["result"]["chat_leave"]["left"])
        modes = {r["chat_id"]: r["mode"] for r in overview["settings"]["chat_rules"]}
        self.assertEqual(modes, {"other": "mentions", "chat-one": "off"})

    async def test_confirmation_is_source_bound_and_cannot_supply_membership(self):
        payload = await self.reviewed()
        for invalid in ({**payload, "confirm": False}, {**payload, "chat_id": "another"},
                        {**payload, "expected_membership_id": "someone-else"},
                        {**payload, "run_id": "0" * 32}):
            with self.assertRaises(ValueError):
                await self.manager.start_chat_leave(invalid)
        self.assertEqual(self.leaves, [])

    async def test_fresh_membership_review_after_leaving_is_persisted_without_another_leave(self):
        payload = await self.reviewed()
        action = await self.manager.start_chat_leave(payload)
        await self.manager.task
        receipt = await self.manager.get(action["id"])
        fresh = await self.reviewed()
        reopened = service.Jobs(self.ctx)
        overview = await reopened.overview()
        proof = next(row for row in overview["chat_memberships"] if row["review_id"] == fresh["run_id"])
        self.assertEqual(proof["chat_id"], "chat-one")
        self.assertGreater(datetime.fromisoformat(proof["checked_at"]), datetime.fromisoformat(receipt["updated_at"]))
        self.assertEqual(len(self.leaves), 1)

    async def test_generic_run_cannot_leave(self):
        for payload in ({"kind": "chat_leave"}, {"kind": "operation", "operation": "chat_leave",
                        "input": self.review["approved"]}):
            with self.assertRaises(ValueError):
                await self.manager.start(payload)
        self.assertEqual(self.leaves, [])

    async def test_double_confirmation_consumes_review_once(self):
        payload = await self.reviewed()
        replies = await asyncio.gather(self.manager.start_chat_leave(payload), self.manager.start_chat_leave(payload),
                                       return_exceptions=True)
        await self.manager.task
        self.assertEqual(len(self.leaves), 1)
        self.assertEqual(sum(isinstance(r, ValueError) for r in replies), 1)
        with self.assertRaisesRegex(ValueError, "already used"):
            await self.manager.start_chat_leave(payload)

    async def test_unconfirmed_outcome_is_persistent_and_never_retried(self):
        async def interrupted(data):
            self.leaves.append(data)
            raise RuntimeError("Connection lost after sending the request")
        self.manager.chat_leave_transport = interrupted
        payload = await self.reviewed()
        run = await self.manager.start_chat_leave(payload)
        await self.manager.task
        detail = await self.manager.get(run["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertTrue(detail["result"]["chat_leave"]["requires_review"])
        reopened = service.Jobs(self.ctx, chat_leave_transport=interrupted)
        with self.assertRaisesRegex(ValueError, "already used"):
            await reopened.start_chat_leave(payload)
        self.assertEqual(len(self.leaves), 1)

    async def test_unsupported_chat_or_expired_review_does_not_write(self):
        for field in ("can_leave", "type", "expiry"):
            self.review["can_leave"] = field != "can_leave"
            self.review["chat"]["chatType"] = "meeting" if field == "type" else "group"
            self.review["approved"]["expires_at"] = (datetime.now(timezone.utc) + timedelta(minutes=-1 if field == "expiry" else 30)).isoformat()
            payload = await self.reviewed()
            with self.assertRaises(ValueError):
                await self.manager.start_chat_leave(payload)
        self.assertEqual(self.leaves, [])

    async def test_restart_marks_inflight_leave_uncertain_without_replay(self):
        payload = await self.reviewed()
        entered = asyncio.Event()
        async def pending(data):
            self.leaves.append(data)
            entered.set()
            await asyncio.Future()
        self.manager.chat_leave_transport = pending
        run = await self.manager.start_chat_leave(payload)
        await asyncio.wait_for(entered.wait(), 2)
        # Persisted state can be read by a new gateway even before old process cleanup.
        reopened = service.Jobs(self.ctx, chat_leave_transport=pending)
        detail = await reopened.get(run["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertIn("Check Teams", detail["error"])
        with self.assertRaisesRegex(ValueError, "already used"):
            await reopened.start_chat_leave(payload)
        self.assertEqual(len(self.leaves), 1)

    async def test_saved_chat_modes_override_caller_brief_settings(self):
        await self.manager.save_settings({"chat_rule": {"chat_id": "important", "name": "Working group", "mode": "mentions"}})
        run = await self.manager.start({"kind": "operation", "operation": "daily_brief", "input": {
            "chat_rules": [{"chat_id": "ignored", "name": "Other", "mode": "brief"}]}})
        await self.manager.task
        self.assertEqual((await self.manager.get(run["id"]))["status"], "completed")
        self.assertEqual(self.reads[-1][1]["chat_rules"], [{"chat_id": "important", "name": "Working group", "mode": "mentions"}])

    def test_review_compaction_retains_action_identity_and_chat_type(self):
        compact, _ = compact_source("chat_leave_review", self.review)
        self.assertEqual(compact["approved"], self.review["approved"])
        self.assertEqual(compact["chat"]["chatType"], "group")
        self.assertTrue(compact["can_leave"])

    def test_busy_chats_fit_transport_without_discarding_other_sources(self):
        raw = {"email": [{"id": "important-mail", "subject": "Action needed"}],
               "calendar": [{"id": "meeting", "subject": "Review"}],
               "teams": {"chats": [{"chat": {"id": "chat-" + str(i), "topic": "Working group"},
                    "messages": [{"id": f"message-{i}-{j}", "body": {"content": "Large message " * 200},
                                  "webUrl": "https://teams.microsoft.com/l/chat/message-" + str(i) + "-" + str(j)}
                                 for j in range(100)]} for i in range(8)], "channels": []}}
        value, notes = compact_brief(raw, 30_000)
        self.assertEqual(value["email"][0]["id"], "important-mail")
        self.assertEqual(value["calendar"][0]["id"], "meeting")
        self.assertTrue(any("remaining messages" in note for note in notes))
        self.assertEqual(len(value["teams"]["chats"]), 8)


if __name__ == "__main__":
    unittest.main()
