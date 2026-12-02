#!/usr/bin/env python3
"""Unit tests for tools/post_whats_new_discord.py."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tools import changelog_to_html  # noqa: E402
from tools import post_whats_new_discord as mod  # noqa: E402


SAMPLE_CHANGELOG = """# What's new

## v1.2.3 - 2026-12-01 - Brighter hills

**For players:**
- **Faster map picker.** Pick a map by name or size in one click.
- Better ping display in the room ([details](docs/NETWORK_PORT.md)).

**Rules / network:** network protocol 99: internal protocol detail that must never appear.

**Fixes:**
- Fixed a crash when leaving a replay early.

**For operators:**
- New `ANTS_SECRET_KEY` and nginx docker deploy tweak for the admin page.

**Details:** [commits](https://github.com/dchadd427/ants-server/compare/aaaa1111...bbbb2222)

## v1.2.2 - 2026-11-30 - Players only

**For players:**
- Ants now carry food smoothly across bridges.

**Details:** [commits](https://github.com/dchadd427/ants-server/compare/00001111...22223333)

## v1.2.1 - 2026-11-29 - Fixes only

**Fixes:**
- Fixed sound volume slider resetting after a match.

**Details:** [commits](https://github.com/dchadd427/ants-server/compare/11112222...33334444)

## v1.2.0 - 2026-11-28 - Operator only

**For operators:**
- Rotated database backups and nginx logs.

**Details:** [commits](https://github.com/dchadd427/ants-server/compare/44445555...66667777)
"""


class FormattingTests(unittest.TestCase):
    def test_players_and_fixes(self):
        players, fixes = mod.extract_release_notes(SAMPLE_CHANGELOG, "1.2.3")
        msg = mod.format_discord_message("1.2.3", players, fixes)
        expected = (
            "**Ants v1.2.3 — What's New**\n\n"
            "**New & improved**\n"
            "- **Faster map picker.** Pick a map by name or size in one click.\n"
            "- Better ping display in the room (details).\n\n"
            "**Fixes**\n"
            "- Fixed a crash when leaving a replay early."
        )
        self.assertEqual(msg, expected)
        # Never includes Rules / network, For operators, or Details/commit hashes.
        for forbidden in ("protocol 99", "ANTS_SECRET_KEY", "nginx", "aaaa1111", "bbbb2222", "http://", "https://"):
            self.assertNotIn(forbidden, msg)

    def test_players_only_omits_fixes_section(self):
        players, fixes = mod.extract_release_notes(SAMPLE_CHANGELOG, "1.2.2")
        msg = mod.format_discord_message("1.2.2", players, fixes)
        self.assertIn("**New & improved**\n- Ants now carry food smoothly across bridges.", msg)
        self.assertNotIn("**Fixes**", msg)

    def test_fixes_only_omits_new_and_improved_section(self):
        players, fixes = mod.extract_release_notes(SAMPLE_CHANGELOG, "1.2.1")
        msg = mod.format_discord_message("1.2.1", players, fixes)
        self.assertNotIn("**New & improved**", msg)
        self.assertIn("**Fixes**\n- Fixed sound volume slider resetting after a match.", msg)

    def test_operator_only_release_fails_cleanly(self):
        with self.assertRaises(mod.ReleaseNotFoundError):
            mod.extract_release_notes(SAMPLE_CHANGELOG, "1.2.0")

    def test_missing_version_fails_cleanly(self):
        with self.assertRaises(mod.ReleaseNotFoundError):
            mod.extract_release_notes(SAMPLE_CHANGELOG, "9.9.9")

    def test_empty_bullets_rejected_by_formatter(self):
        with self.assertRaises(ValueError):
            mod.format_discord_message("1.2.3", [], [])

    def test_discord_length_limit_enforced(self):
        long_bullet = "A" * 2001
        with self.assertRaises(ValueError):
            mod.format_discord_message("1.2.3", [long_bullet], [])

    def test_fallback_for_release_older_than_newest_eight(self):
        entries = ["# What's new\n"]
        for i in range(10, 0, -1):
            entries.append(
                "## v1.0.%d - 2026-12-%02d - Release %d\n\n"
                "**For players:**\n- Player bullet for release %d.\n" % (i, i, i, i)
            )
        md = "\n".join(entries)
        players, fixes = mod.extract_release_notes(md, "1.0.1")
        self.assertEqual(players, ["Player bullet for release 1."])
        self.assertEqual(fixes, [])


class StrictSafetyFilterTests(unittest.TestCase):
    RESTRICTED_SAMPLES = [
        "Updated the admin panel layout.",
        "Faster backend matchmaking queue.",
        "New server-side validation check.",
        "Rotated signing secret.",
        "Refreshed auth token handling.",
        "Stricter password rules.",
        "Credential rotation improved.",
        "Read settings from .env on startup.",
        "Tuned nginx compression.",
        "Smaller docker image.",
        "Added systemd restart policy.",
        "Upgraded postgres driver.",
        "Compacted sqlite storage.",
        "Hardened ssh access.",
        "Added release webhook.",
        "Operator runbook updated.",
        "Zero-downtime deploy script.",
        "Moved to a faster vps.",
        "Migrated database indices.",
        "Cleaned up internal metrics.",
    ]

    def test_rejects_every_restricted_term(self):
        for sample in self.RESTRICTED_SAMPLES:
            with self.subTest(sample=sample):
                with self.assertRaises(mod.UnsafeContentError):
                    mod.check_player_visible_only([sample], [])

    def test_rejects_restricted_term_in_fixes_too(self):
        with self.assertRaises(mod.UnsafeContentError):
            mod.check_player_visible_only(["New map added."], ["Fixed docker container startup."])

    def test_changelog_operator_side_gate_runs(self):
        bad_md = """# What's new

## v2.0.0 - 2026-12-01 - Bad

**For players:**
- Added `ANTS_HUB_FOO` setting for everyone.
"""
        with self.assertRaises(changelog_to_html.OperatorLine):
            mod.extract_release_notes(bad_md, "2.0.0")

    def test_allows_normal_player_facing_wording(self):
        mod.check_player_visible_only(
            [
                "The countdown card now shows your round trip to the server.",
                "Bots choose safer paths around fire walls and water.",
            ],
            ["Fixed keyboard focus when closing the Settings menu."],
        )


class DiscordApiAndIdempotencyTests(unittest.TestCase):
    def test_find_whats_new_channel_under_information_category(self):
        channels = [
            {"id": "10", "type": 4, "name": "Community"},
            {"id": "11", "type": 0, "name": "whats-new", "parent_id": "10"},
            {"id": "20", "type": 4, "name": "Information"},
            {"id": "21", "type": 0, "name": "rules", "parent_id": "20"},
            {"id": "22", "type": 0, "name": "whats-new", "parent_id": "20"},
        ]

        def fake_req(method, path, token, payload=None):
            self.assertEqual(method, "GET")
            self.assertEqual(path, "/guilds/999/channels")
            self.assertEqual(token, "tok")
            return channels

        cid = mod.find_whats_new_channel("999", "tok", request_fn=fake_req)
        self.assertEqual(cid, "22")

    def test_find_whats_new_announcement_channel_case_insensitive(self):
        channels = [
            {"id": "30", "type": 4, "name": "INFORMATION"},
            {"id": "31", "type": 5, "name": "Whats-New", "parent_id": "30"},
        ]
        cid = mod.find_whats_new_channel("999", "tok", request_fn=lambda *a, **kw: channels)
        self.assertEqual(cid, "31")

    def test_find_whats_new_missing_category_raises(self):
        channels = [{"id": "10", "type": 4, "name": "General"}]
        with self.assertRaises(mod.ChannelNotFoundError):
            mod.find_whats_new_channel("999", "tok", request_fn=lambda *a, **kw: channels)

    def test_find_whats_new_missing_channel_raises(self):
        channels = [
            {"id": "20", "type": 4, "name": "Information"},
            {"id": "21", "type": 0, "name": "rules", "parent_id": "20"},
        ]
        with self.assertRaises(mod.ChannelNotFoundError):
            mod.find_whats_new_channel("999", "tok", request_fn=lambda *a, **kw: channels)

    def test_already_posted_detects_matching_version(self):
        msgs = [
            {"id": "1", "content": "**Ants v1.2.3 — What's New**\n\n**New & improved**\n- Hi"},
            {"id": "2", "content": "**Ants v1.2.2 — What's New**\n\n**New & improved**\n- Old"},
        ]
        seen = []

        def fake_req(method, path, token, payload=None):
            seen.append((method, path))
            return msgs

        self.assertTrue(mod.already_posted("22", "1.2.3", "tok", request_fn=fake_req))
        self.assertEqual(seen[-1], ("GET", "/channels/22/messages?limit=20"))
        self.assertFalse(mod.already_posted("22", "1.2.4", "tok", request_fn=fake_req))

    def test_discord_request_sends_bot_auth_and_user_agent(self):
        captured = {}

        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_opener(req, timeout=15):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["auth"] = req.get_header("Authorization")
            captured["ua"] = req.get_header("User-agent")
            captured["body"] = req.data
            return FakeResp(json.dumps({"id": "555"}).encode("utf-8"))

        res = mod.discord_request(
            "POST",
            "/channels/22/messages",
            "bot-secret",
            payload={"content": "hello"},
            opener=fake_opener,
        )
        self.assertEqual(res, {"id": "555"})
        self.assertEqual(captured["url"], "https://discord.com/api/v10/channels/22/messages")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["auth"], "Bot bot-secret")
        self.assertEqual(captured["ua"], "DiscordBot (https://github.com/dchadd427/ants, 1)")
        self.assertEqual(json.loads(captured["body"].decode("utf-8")), {"content": "hello"})

    def test_find_whats_new_emoji_prefixed_information_category(self):
        channels = [
            {"id": "40", "type": 4, "name": "📋 INFORMATION"},
            {"id": "41", "type": 0, "name": "whats-new", "parent_id": "40"},
        ]
        cid = mod.find_whats_new_channel("999", "tok", request_fn=lambda *a, **kw: channels)
        self.assertEqual(cid, "41")

    def test_already_posted_no_version_prefix_collision(self):
        msgs = [
            {"id": "1", "content": "**Ants v1.2.10 — What's New**\n\n**New & improved**\n- Ten"},
        ]
        self.assertFalse(mod.already_posted("22", "1.2.1", "tok", request_fn=lambda *a, **kw: msgs))
        self.assertTrue(mod.already_posted("22", "1.2.10", "tok", request_fn=lambda *a, **kw: msgs))

    def test_post_message_disables_mentions(self):
        captured = {}

        def fake_req(method, path, token, payload=None):
            captured["method"] = method
            captured["path"] = path
            captured["payload"] = payload
            return {"id": "777"}

        mod.post_message("22", "hello @everyone", "tok", request_fn=fake_req)
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["path"], "/channels/22/messages")
        self.assertEqual(
            captured["payload"],
            {"content": "hello @everyone", "allowed_mentions": {"parse": []}},
        )

    def test_error_redaction_and_malformed_token_and_ids(self):
        secret_tok = "super-secret-bot-token"
        guild_id = "123456789012345678"

        def failing_opener(req, timeout=15):
            body = io.BytesIO(
                ("bad request for " + secret_tok + " on guild " + guild_id).encode("utf-8")
            )
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, body)

        with self.assertRaises(mod.WhatsNewError) as ctx:
            mod.discord_request("GET", "/guilds/%s/channels" % guild_id, secret_tok, opener=failing_opener)
        err_msg = str(ctx.exception)
        self.assertNotIn(secret_tok, err_msg)
        self.assertNotIn(guild_id, err_msg)
        self.assertIn("<id>", err_msg)

        for bad_tok in ("", "has space", "has\nnewline", "ctrl\x07char"):
            with self.subTest(bad_tok=bad_tok):
                with self.assertRaises(mod.WhatsNewError):
                    mod.validate_token(bad_tok)

        with self.assertRaises(mod.WhatsNewError):
            mod.find_whats_new_channel("not-a-number", "tok", request_fn=lambda *a, **kw: [])
        with self.assertRaises(mod.WhatsNewError):
            mod.already_posted("../bad", "1.2.3", "tok", request_fn=lambda *a, **kw: [])

    def test_main_skips_when_already_posted_and_posts_with_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            cl_path = os.path.join(tmp, "CHANGELOG.md")
            env_path = os.path.join(tmp, "test.env")
            with open(cl_path, "w", encoding="utf-8") as f:
                f.write(SAMPLE_CHANGELOG)
            with open(env_path, "w", encoding="utf-8") as f:
                f.write(
                    "# comment\n"
                    "ANTS_HUB_DISCORD_GUILD=999\n"
                    "ANTS_HUB_DISCORD_BOT_TOKEN='fake-token'\n"
                )

            posted_payloads = []

            def fake_req(method, path, token, payload=None):
                if method == "GET" and path == "/guilds/999/channels":
                    return [
                        {"id": "20", "type": 4, "name": "Information"},
                        {"id": "22", "type": 0, "name": "whats-new", "parent_id": "20"},
                    ]
                if method == "GET" and path.startswith("/channels/22/messages"):
                    return [{"id": "1", "content": "**Ants v1.2.3 — What's New**\n..."}]
                if method == "POST" and path == "/channels/22/messages":
                    posted_payloads.append(payload)
                    return {"id": "2"}
                raise AssertionError("unexpected call: %s %s" % (method, path))

            with mock.patch.object(mod, "discord_request", side_effect=fake_req), mock.patch.dict(
                os.environ, {}, clear=True
            ):
                buf = io.StringIO()
                with mock.patch("sys.stdout", buf):
                    rc = mod.main(["--version", "1.2.3", "--changelog", cl_path, "--env-file", env_path])
                self.assertEqual(rc, 0)
                self.assertIn("already posted", buf.getvalue())
                self.assertEqual(posted_payloads, [])

                buf2 = io.StringIO()
                with mock.patch("sys.stdout", buf2):
                    rc2 = mod.main(
                        ["--version", "1.2.3", "--changelog", cl_path, "--env-file", env_path, "--force"]
                    )
                self.assertEqual(rc2, 0)
                self.assertEqual(len(posted_payloads), 1)
                self.assertIn("**Ants v1.2.3 — What's New**", posted_payloads[0]["content"])
                self.assertEqual(posted_payloads[0]["allowed_mentions"], {"parse": []})


class DryRunCliTests(unittest.TestCase):
    def test_dry_run_on_real_changelog_and_version(self):
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as f:
            ver = f.read().strip()
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "tools", "post_whats_new_discord.py"), "--dry-run"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("**Ants v%s — What's New**" % ver), proc.stdout)
        self.assertIn("\n- ", proc.stdout)


if __name__ == "__main__":
    unittest.main()
