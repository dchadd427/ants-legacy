#!/usr/bin/env python3
"""Post player-visible What's New release notes to Discord #whats-new.

Reads CHANGELOG.md through tools/changelog_to_html.py (the same parser that
builds the in-app whats_new.json popup), applies an additional strict filter
against admin/backend/secret terms, and posts idempotently to the #whats-new
channel under the Information category.

Usage:
  python3 tools/post_whats_new_discord.py --dry-run
  python3 tools/post_whats_new_discord.py --version 0.24.0 --dry-run
  python3 tools/post_whats_new_discord.py --env-file /path/to/.env
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tools import changelog_to_html  # noqa: E402

DISCORD_API = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://github.com/dchadd427/ants, 1)"
CATEGORY_TYPE = 4
TEXT_CHANNEL_TYPES = (0, 5)  # 0 = guild text, 5 = guild announcement
DISCORD_MAX_CHARS = 2000

# Extra guard beyond changelog_to_html.OPERATOR_SIDE: refuse to post if any
# player-facing bullet mentions admin, backend, infrastructure, or secret terms.
RESTRICTED_TERMS = re.compile(
    r"(?:^|(?<=\W))\.env\b"
    r"|\b(?:admins?|backend|server-side|secrets?|tokens?|passwords?|credentials?"
    r"|nginx|docker|systemd|postgres(?:ql)?|sqlite|ssh|webhooks?|operators?"
    r"|deploy(?:s|ed|ing|ment)?|vps|databases?|internal)\b",
    re.I,
)


class WhatsNewError(Exception):
    """Base error for Discord What's New posting."""


class UnsafeContentError(WhatsNewError):
    """Raised when a bullet contains restricted admin/backend/secret terms."""


class ReleaseNotFoundError(WhatsNewError):
    """Raised when the requested release is missing or has no player bullets."""


class ChannelNotFoundError(WhatsNewError):
    """Raised when the target Discord channel cannot be resolved."""


def load_env_file(path):
    """Parse KEY=VALUE pairs from an env file without mutating os.environ."""
    values = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key:
                values[key] = val
    return values


def segments_to_markdown(segs):
    """Render changelog_to_html segments back to clean Discord markdown."""
    parts = []
    for kind, text in segs:
        if kind == "b":
            parts.append("**%s**" % text)
        else:
            parts.append(text)
    return "".join(parts).strip()


def check_player_visible_only(players, fixes):
    """Refuse to post if any bullet mentions admin/backend/server-secret terms."""
    hits = []
    for line in list(players) + list(fixes):
        m = RESTRICTED_TERMS.search(line)
        if m:
            hits.append("%r in: %s" % (m.group(0), line[:100]))
    if hits:
        raise UnsafeContentError(
            "refusing to post non-player/restricted content to Discord:\n  "
            + "\n  ".join(hits)
        )


def extract_release_notes(md, version):
    """Return (players, fixes) markdown lines for `version` from CHANGELOG.md.

    Uses changelog_to_html.whats_new() and changelog_to_html.operator_side() so
    only **For players:** and **Fixes:** bullets are ever read, then applies
    check_player_visible_only().
    """
    ver = version.strip().lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise ValueError("invalid version %r (expected X.Y.Z)" % version)

    # First run changelog_to_html.whats_new() so the newest releases pass the
    # exact same parser and operator_side() gate as the in-app popup.
    data = changelog_to_html.whats_new(md, ver)
    for rel in data["releases"]:
        if rel["version"] == ver:
            players = [segments_to_markdown(s) for s in rel["items"]]
            fixes = [segments_to_markdown(s) for s in rel["fixes"]]
            if not players and not fixes:
                raise ReleaseNotFoundError("release v%s has no player-visible bullets" % ver)
            check_player_visible_only(players, fixes)
            return players, fixes

    # Fallback for older releases outside the newest WHATS_NEW_RELEASES window.
    for number, _date, raw_players, raw_fixes in changelog_to_html.shipped_lines(md):
        if number == ver:
            if not raw_players and not raw_fixes:
                raise ReleaseNotFoundError("release v%s has no player-visible bullets" % ver)
            refused = changelog_to_html.operator_side(number, raw_players, raw_fixes)
            if refused:
                raise changelog_to_html.OperatorLine(
                    'a line under "For players" or "Fixes" names the operator\'s side:\n  '
                    + "\n  ".join(refused)
                )
            players = [segments_to_markdown(changelog_to_html.segments(t)) for t in raw_players]
            fixes = [segments_to_markdown(changelog_to_html.segments(t)) for t in raw_fixes]
            check_player_visible_only(players, fixes)
            return players, fixes

    raise ReleaseNotFoundError("release v%s not found in changelog or has no player-visible bullets" % ver)


def version_marker(version):
    """The idempotency header prefix checked in recent #whats-new messages."""
    return "**Ants v%s" % version.strip().lstrip("v")


def version_marker_re(version):
    """Regex matching **Ants vX.Y.Z without prefix collisions (e.g. 0.24.1 vs 0.24.10)."""
    ver = version.strip().lstrip("v")
    return re.compile(r"\*\*Ants v" + re.escape(ver) + r"(?![0-9.])")


def validate_token(token):
    if not token or any(c.isspace() or ord(c) < 32 for c in token):
        raise WhatsNewError("invalid Discord bot token format")


def validate_snowflake(value, label):
    if not re.fullmatch(r"\d+", str(value)):
        raise WhatsNewError("invalid Discord %s (expected numeric ID)" % label)


def _redact_error(text, token):
    out = str(text)
    if token:
        out = out.replace(token, "<redacted>")
    return re.sub(r"\b\d{5,}\b", "<id>", out)


def format_discord_message(version, players, fixes):
    """Format a clean Discord markdown announcement for a release."""
    ver = version.strip().lstrip("v")
    if not players and not fixes:
        raise ValueError("release v%s has no player-visible bullets" % ver)
    check_player_visible_only(players, fixes)

    sections = ["**Ants v%s — What's New**" % ver]
    if players:
        sections.append("**New & improved**\n" + "\n".join("- %s" % line for line in players))
    if fixes:
        sections.append("**Fixes**\n" + "\n".join("- %s" % line for line in fixes))
    msg = "\n\n".join(sections)
    if len(msg) > DISCORD_MAX_CHARS:
        raise ValueError(
            "formatted message is %d chars (Discord limit is %d)" % (len(msg), DISCORD_MAX_CHARS)
        )
    return msg


def discord_request(method, path, token, payload=None, timeout=15, opener=None):
    """Send a Discord REST API v10 request using stdlib urllib."""
    validate_token(token)
    url = DISCORD_API + path
    headers = {
        "Authorization": "Bot " + token,
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    send = opener if opener is not None else urllib.request.urlopen
    safe_path = _redact_error(path, token)
    try:
        with send(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = _redact_error(e.read().decode("utf-8", errors="replace")[:200], token)
        except Exception:
            pass
        raise WhatsNewError("Discord API %s %s failed with HTTP %d: %s" % (method, safe_path, e.code, detail)) from None
    except urllib.error.URLError as e:
        reason = _redact_error(e.reason, token)
        raise WhatsNewError("Discord API %s %s failed: %s" % (method, safe_path, reason)) from None


def find_whats_new_channel(
    guild_id,
    token,
    channel_name="whats-new",
    category_name="Information",
    request_fn=None,
):
    """Find #whats-new under the Information category in the Discord guild."""
    validate_snowflake(guild_id, "guild ID")
    req_fn = request_fn if request_fn is not None else discord_request
    channels = req_fn("GET", "/guilds/%s/channels" % guild_id, token)
    cat_target = category_name.strip().lower()
    cat_re = re.compile(r"(?:^|\W)" + re.escape(cat_target) + r"(?:$|\W)")
    chan_target = channel_name.strip().lower().lstrip("#")

    category_ids = {
        str(ch.get("id"))
        for ch in channels
        if ch.get("type") == CATEGORY_TYPE and cat_re.search(str(ch.get("name", "")).lower())
    }
    if not category_ids:
        raise ChannelNotFoundError("category %r not found in guild" % category_name)

    for ch in channels:
        if (
            ch.get("type") in TEXT_CHANNEL_TYPES
            and str(ch.get("parent_id")) in category_ids
            and str(ch.get("name", "")).strip().lower() == chan_target
        ):
            return str(ch["id"])

    raise ChannelNotFoundError(
        "channel #%s not found under category %r" % (chan_target, category_name)
    )


def already_posted(channel_id, version, token, limit=20, request_fn=None):
    """Return True if **Ants v{version} appears in the last `limit` messages."""
    validate_snowflake(channel_id, "channel ID")
    req_fn = request_fn if request_fn is not None else discord_request
    marker_re = version_marker_re(version)
    messages = req_fn("GET", "/channels/%s/messages?limit=%d" % (channel_id, limit), token)
    return any(marker_re.search(str(msg.get("content", ""))) for msg in messages)


def post_message(channel_id, content, token, request_fn=None):
    """Post `content` to the Discord channel and return the created message."""
    validate_snowflake(channel_id, "channel ID")
    req_fn = request_fn if request_fn is not None else discord_request
    payload = {"content": content, "allowed_mentions": {"parse": []}}
    return req_fn("POST", "/channels/%s/messages" % channel_id, token, payload=payload)


def read_default_version(version_path):
    with open(version_path, encoding="utf-8") as f:
        return f.read().strip()


def resolve_setting(cli_value, env_key, env_file_values):
    if cli_value:
        return cli_value.strip()
    if os.environ.get(env_key):
        return os.environ[env_key].strip()
    return env_file_values.get(env_key, "").strip()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Post player-visible What's New release notes to Discord #whats-new."
    )
    parser.add_argument(
        "--version",
        default="",
        help="release version X.Y.Z to post (default: VERSION file)",
    )
    parser.add_argument(
        "--changelog",
        default=os.path.join(REPO_ROOT, "CHANGELOG.md"),
        help="path to CHANGELOG.md (default: repo CHANGELOG.md)",
    )
    parser.add_argument(
        "--env-file",
        default="",
        help="optional env file with ANTS_HUB_DISCORD_GUILD and ANTS_HUB_DISCORD_BOT_TOKEN",
    )
    parser.add_argument(
        "--channel-id",
        default="",
        help="explicit Discord channel ID (default: discover #whats-new under Information)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print the formatted message without calling Discord",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="post even if this version already appears in recent #whats-new messages",
    )
    args = parser.parse_args(argv)

    try:
        version = args.version.strip() or read_default_version(os.path.join(REPO_ROOT, "VERSION"))
        with open(args.changelog, encoding="utf-8") as f:
            md = f.read()
        players, fixes = extract_release_notes(md, version)
        message = format_discord_message(version, players, fixes)

        if args.dry_run:
            print(message)
            return 0

        env_values = load_env_file(args.env_file) if args.env_file else {}
        token = resolve_setting("", "ANTS_HUB_DISCORD_BOT_TOKEN", env_values)
        if not token:
            raise WhatsNewError("ANTS_HUB_DISCORD_BOT_TOKEN is not set")
        validate_token(token)

        channel_id = resolve_setting(args.channel_id, "ANTS_HUB_DISCORD_WHATS_NEW_CHANNEL", env_values)
        if channel_id:
            validate_snowflake(channel_id, "channel ID")
        else:
            guild_id = resolve_setting("", "ANTS_HUB_DISCORD_GUILD", env_values)
            if not guild_id:
                raise WhatsNewError("ANTS_HUB_DISCORD_GUILD is not set (or pass --channel-id)")
            validate_snowflake(guild_id, "guild ID")
            channel_id = find_whats_new_channel(guild_id, token)

        if not args.force and already_posted(channel_id, version, token):
            print("already posted: Ants v%s is already in #whats-new" % version.lstrip("v"))
            return 0

        post_message(channel_id, message, token)
        print("posted: Ants v%s What's New to Discord" % version.lstrip("v"))
        return 0
    except (WhatsNewError, changelog_to_html.OperatorLine, ValueError, OSError) as e:
        print("post_whats_new_discord: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
