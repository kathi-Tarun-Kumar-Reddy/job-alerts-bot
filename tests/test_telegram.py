import io
import json
import unittest
import urllib.error

from jobbot.tracking import application_tracker as tracker
from jobbot.telegram import telegram_bot
from jobbot.telegram.telegram_notifier import (TelegramClient, TelegramError, build_details_message, build_job_message,
                               build_keyboard, job_key)
from tests.testing_support import FakeTelegram, make_config

USER, CHAT = "555", "1001"
JOB_ID = "gh:acme:1"
KEY = job_key(JOB_ID)


def record(**kw):
    base = {"title": "DevOps Engineer", "company": "Acme <Labs>", "location": "Hyderabad",
            "url": "https://boards.greenhouse.io/acme/jobs/1", "apply_url": "https://boards.greenhouse.io/acme/jobs/1",
            "priority": "HIGH", "match_score": 86.4, "discovered_at": "2026-12-10T06:00:00+00:00",
            "posted_at": "2026-12-10T05:30:00+00:00", "notified": True, "ai_status": "NOTIFIED",
            "status": "PENDING_REVIEW", "callback_key": KEY, "description": "Run <b>Kubernetes</b> & AWS",
            "matched_skills": ["AWS"], "missing_skills": ["Python"]}
    base.update(kw)
    return base


def context(state=None, client=None, user=USER, chat=CHAT):
    return telegram_bot.BotContext(make_config(), state if state is not None else {JOB_ID: record()},
                                   {}, client or FakeTelegram(), user, chat)


def callback(data, user=USER, chat=CHAT, qid="q1"):
    return {"id": qid, "from": {"id": int(user)}, "data": data, "message": {"chat": {"id": int(chat)}}}


def command(text, user=USER, chat=CHAT):
    return {"from": {"id": int(user)}, "chat": {"id": int(chat)}, "text": text}


class MessageTests(unittest.TestCase):
    def test_job_message_contents_and_escaping(self):
        job = {"title": "DevOps <Engineer>", "company": "A&B", "location": "Hyderabad", "source": "Greenhouse",
               "posted": "2026-12-10T05:30:00Z"}
        result = {"score": 84.2, "matched_skills": ["AWS", "Kubernetes"], "missing_skills": ["Python"],
                  "optional_missing_skills": ["Go"], "experience": {"label": "4-6 years"},
                  "location": {"status": "PREFERRED_CITY"}, "data_quality": "FULL"}
        text = build_job_message(job, result, "HIGH", "IMMEDIATE", "2026-12-10T06:00:00Z")
        for expected in ("HIGH PRIORITY", "DevOps &lt;Engineer&gt;", "A&amp;B", "84%", "IMMEDIATE",
                         "4-6 years", "• AWS", "Python", "Go (optional)", "Greenhouse", "11:00 AM IST"):
            self.assertIn(expected, text)

    def test_unknown_posting_time_is_labelled_unknown(self):
        job = {"title": "SRE", "company": "X", "location": "", "source": "LinkedIn email alert", "posted": None}
        result = {"score": 55, "location": {"status": "UNKNOWN"}, "data_quality": "LIMITED"}
        text = build_job_message(job, result, "REVIEW", "UNKNOWN", "2026-12-10T06:00:00Z")
        self.assertIn("📅 Posted: Unknown", text)
        self.assertIn("unverified", text)
        self.assertIn("Limited job data", text)

    def test_keyboard_has_all_buttons(self):
        kb = build_keyboard(JOB_ID, "https://jobs.lever.co/zeta/abc/apply")["inline_keyboard"]
        flat = [b for row in kb for b in row]
        self.assertEqual(flat[0], {"text": "🚀 APPLY NOW", "url": "https://jobs.lever.co/zeta/abc/apply"})
        self.assertEqual([b["text"] for b in flat[1:]],
                         ["⭐ SAVE JOB", "📋 VIEW DETAILS", "✅ MARK AS APPLIED", "❌ NOT INTERESTED"])
        for b in flat[1:]:
            self.assertLessEqual(len(b["callback_data"].encode()), 64)
            self.assertTrue(telegram_bot.CALLBACK.match(b["callback_data"]))

    def test_unsafe_apply_url_not_used(self):
        kb = build_keyboard(JOB_ID, "javascript:alert(1)")["inline_keyboard"]
        self.assertNotIn("url", kb[0][0])

    def test_details_message_is_bounded_and_escaped(self):
        text = build_details_message(JOB_ID, record(description="x & y " * 2000), 3000)
        self.assertLessEqual(len(text), 4000)
        self.assertFalse(text.rstrip("…").endswith("&am"))
        self.assertIn("Acme &lt;Labs&gt;", text)


class CallbackTests(unittest.TestCase):
    def test_save_job(self):
        ctx = context()
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"s:{KEY}")), "changed")
        rec = ctx.view(JOB_ID)
        self.assertEqual(rec["status"], tracker.SAVED)
        self.assertTrue(rec["saved"])
        self.assertIn("saved_at", rec)
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"s:{KEY}")), "unchanged", "idempotent")
        self.assertEqual(len(ctx.view(JOB_ID)["history"]), 1)
        self.assertNotIn("history", ctx.state[JOB_ID], "pipeline state is never written by the bot")

    def test_view_details(self):
        ctx = context()
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"d:{KEY}")), "details")
        self.assertIn("Kubernetes", ctx.client.sent[-1]["text"])
        self.assertFalse(ctx.changed)

    def test_mark_as_applied(self):
        ctx = context()
        telegram_bot.handle_callback(ctx, callback(f"a:{KEY}"))
        rec = ctx.view(JOB_ID)
        self.assertEqual(rec["status"], tracker.APPLIED)
        first = rec["applied_at"]
        telegram_bot.handle_callback(ctx, callback(f"a:{KEY}"))
        rec = ctx.view(JOB_ID)
        self.assertEqual(rec["applied_at"], first, "second click keeps the original timestamp")
        self.assertEqual(tracker.get_job_action(rec), tracker.SKIP_APPLIED)
        self.assertIn("Duplicate application prevented".lower(), ctx.client.answers[-1][1].lower())

    def test_save_after_applied_keeps_applied(self):
        ctx = context()
        telegram_bot.handle_callback(ctx, callback(f"a:{KEY}"))
        telegram_bot.handle_callback(ctx, callback(f"s:{KEY}"))
        self.assertEqual(ctx.view(JOB_ID)["status"], tracker.APPLIED)

    def test_not_interested(self):
        ctx = context()
        telegram_bot.handle_callback(ctx, callback(f"n:{KEY}"))
        rec = ctx.view(JOB_ID)
        self.assertEqual(rec["status"], tracker.NOT_SUITABLE)
        self.assertTrue(tracker.should_skip_record(rec))
        self.assertEqual(rec["notified"], True, "history preserved")

    def test_unauthorized_user_and_chat(self):
        ctx = context()
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"a:{KEY}", user="999")), "unauthorized")
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"a:{KEY}", chat="2002")), "unauthorized")
        self.assertEqual(ctx.state[JOB_ID]["status"], "PENDING_REVIEW")
        self.assertEqual(ctx.client.sent, [])

    def test_missing_authorized_id_fails_closed(self):
        ctx = context(user="")
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"a:{KEY}")), "unauthorized")

    def test_invalid_and_expired_callbacks(self):
        ctx = context()
        for data in ("x:" + KEY, "a:zzz", "a:" + KEY + ";rm -rf", "", "a:" + "0" * 13):
            self.assertEqual(telegram_bot.handle_callback(ctx, callback(data)), "invalid", data)
        self.assertEqual(telegram_bot.handle_callback(ctx, callback("a:" + "0" * 12)), "expired")

    def test_legacy_record_without_callback_key(self):
        rec = record()
        rec.pop("callback_key")
        ctx = context({JOB_ID: rec})
        self.assertEqual(telegram_bot.handle_callback(ctx, callback(f"s:{KEY}")), "changed")


class CommandTests(unittest.TestCase):
    def state(self):
        return {
            JOB_ID: record(),
            "lv:z:2": record(title="SRE", priority="REVIEW", callback_key=job_key("lv:z:2"),
                             discovered_at="2026-12-10T07:00:00+00:00"),
            "lv:z:3": record(title="Old", priority="LOW_MATCH", callback_key=job_key("lv:z:3")),
            "lv:z:4": record(title="Applied one", status="APPLIED", applied_at="2026-12-09T00:00:00+00:00",
                             callback_key=job_key("lv:z:4")),
        }

    def run_cmd(self, text, ctx=None):
        ctx = ctx or context(self.state())
        telegram_bot.handle_command(ctx, command(text))
        return ctx, ctx.client.sent[-1]["text"] if ctx.client.sent else ""

    def test_help_and_start(self):
        for cmd in ("/start", "/help"):
            _, text = self.run_cmd(cmd)
            self.assertIn("/latest", text)
            self.assertIn("APPLY NOW", text)

    def test_latest_sorted_and_filtered(self):
        _, text = self.run_cmd("/latest")
        self.assertLess(text.index("SRE"), text.index("DevOps Engineer"))
        self.assertNotIn("Old", text)

    def test_high_saved_applied(self):
        _, text = self.run_cmd("/high")
        self.assertIn("DevOps Engineer", text)
        self.assertNotIn("<b>SRE</b>", text)
        ctx = context(self.state())
        telegram_bot.handle_callback(ctx, callback(f"s:{KEY}"))
        _, text = self.run_cmd("/saved", ctx)
        self.assertIn("DevOps Engineer", text)
        _, text = self.run_cmd("/applied")
        self.assertIn("Applied one", text)

    def test_stats(self):
        _, text = self.run_cmd("/stats")
        self.assertIn("Tracked jobs: 4", text)

    def test_status_command(self):
        ctx, text = self.run_cmd(f"/status {KEY} interview")
        self.assertEqual(ctx.view(JOB_ID)["status"], "INTERVIEW")
        _, text = self.run_cmd("/status nonsense")
        self.assertIn("Usage", text)

    def test_unauthorized_command_ignored(self):
        ctx = context(self.state())
        self.assertEqual(telegram_bot.handle_command(ctx, command("/stats", user="999")), "unauthorized")
        self.assertEqual(ctx.client.sent, [])


class UpdateLoopTests(unittest.TestCase):
    def test_offset_advances_even_on_errors(self):
        client = FakeTelegram()
        client.updates = [{"update_id": 10, "callback_query": callback(f"a:{KEY}")},
                          {"update_id": 11, "message": None},
                          {"update_id": 12, "message": command("/stats")}]
        ctx = context(client=client)
        telegram_bot.process_updates(ctx)
        self.assertEqual(ctx.bot_state["telegram_offset"], 13)
        self.assertEqual(ctx.view(JOB_ID)["status"], "APPLIED")
        self.assertTrue(ctx.changed)


class ClientTests(unittest.TestCase):
    def test_token_never_in_errors(self):
        token = "123456:SECRET-TOKEN"

        def opener(request, timeout):
            raise urllib.error.URLError(f"failed for {request.full_url}")
        client = TelegramClient(token=token, chat_id="1", opener=opener, sleep=lambda s: None)
        with self.assertRaises(TelegramError) as ctx:
            client.send_message("hi")
        self.assertNotIn("SECRET-TOKEN", str(ctx.exception))

    def test_rate_limit_retry_then_success(self):
        calls = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(request, timeout):
            calls.append(json.loads(request.data))
            if len(calls) == 1:
                return Resp(json.dumps({"ok": False, "error_code": 429,
                                        "parameters": {"retry_after": 1}}).encode())
            return Resp(json.dumps({"ok": True, "result": {"message_id": 7}}).encode())
        slept = []
        client = TelegramClient(token="t", chat_id="1", opener=opener, sleep=slept.append)
        self.assertEqual(client.send_message("hi")["message_id"], 7)
        self.assertEqual(slept, [1])
        self.assertEqual(calls[0]["parse_mode"], "HTML")


if __name__ == "__main__":
    unittest.main(verbosity=2)
