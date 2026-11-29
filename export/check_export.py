#!/usr/bin/env python3
"""Two checks of the words that must not read in the public tree, and the gate of the tree that the export makes.

    export/check_export.py [--repo DIR] [--list] [--tsv FILE] [--strict] [--links]                      the report of this repository (below)
    export/check_export.py [--repo DIR] [--kept FILE] [--tree DIR] [--history DIR]                      the gate of an exported tree and its history (the end of this text)

THE REPORT lists the PUBLIC text files (export/allowlist.txt, minus export/private.txt) that name something private. It is REPORT ONLY: it prints a summary and exits 0, however many files it finds,
until the changes that cut the crossings have brought the count to zero (export/README.md, "The scan of words"); --strict, which exits 1 when anything is found, would then be the gate. The gate of the export
is the other command, which keeps the files of today's count in a list (export/check_export_kept.txt) and refuses everything new. With --links the report also runs the check of the links, and that one is not
report only: it reads every markdown file of the tree that the export makes (the overlay files at their public names, and CHANGELOG.md as public_changelog.py makes it) and exits 1 when a relative link names a
file or a heading that this tree does not have, when README.md does not reach a document of docs/, or when the changelog's newest release is not the file VERSION. The scan of words reads that text too.
For every tracked text file that classify.py puts on the public list it counts the mentions of private headers and targets, private paths, private documents, private web files,
private tools, the site's half of the seam (its folder, the Map Maker's part of it and the tests that read them), the program ants_server, nginx and the stack, and private test targets (KINDS). --list prints one row for every file (area, file, hits, kinds, examples); --tsv writes the
same rows to a file. Extend KINDS when a new private name appears.

THE GATE reads a folder that holds the exported tree (--tree: the first export's result, the tree of a release, the dry run's tree) and the history of a git repository (--history: every commit that any
branch has), and exits 1 with a line for each finding when it holds any of these (nothing is repaired: the cause is in this repository, and the export is made again):
  - a path that the list of public files (export/classify.py, with the overlay at its public names) does not give, a path of FORBIDDEN_PATHS (the folder export/, the container files, the game server's folders and
    the other private folders), or a file of that list that is missing; in the history: any path that was ever added, changed or removed under such a name
  - a word of KINDS in a text file, more times than the kept list allows: `PATTERN | kind=n, kind=n | why` per line (the patterns are those of the lists; a kind is a name of KINDS or SECRETS; n is the most
    mentions of that kind that one file matching the pattern may hold), which are the mentions of today that are not cut yet. A new kind in a file, or more mentions than n, is a finding; a line that nothing needs
    any more, and an n that is higher than any file's count, are named at the end (delete the line, lower n)
  - a string that looks like a secret (SECRETS: a token, a key block, a webhook address, a variable of the password manager, the value of a variable named SECRET, TOKEN or PASSWORD, a local home folder, a
    password in a URL, an API key or a password with a value, an IPv4 address that is not loopback, private, documentation or an obvious example), in the files (more times than the kept list allows) and in
    every line that any commit of the history added, also the diff of a merge against its first parent (a line is allowed there when a kept line names its file and kind: no count); only its first letters and
    its length are printed
  - a commit message of the history that holds a word of KINDS or a secret-looking string (the messages have no kept list; the first export replaces such a message, so that none is left to find)
  - a problem of the links (the same check as --links, on the folder: a link that lands nowhere, a document that README.md does not reach, a changelog whose newest release is not the file VERSION)
"""
import argparse
import collections
import os
import re
import subprocess
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import classify as C  # noqa: E402
import public_changelog as PC  # noqa: E402

DERIVED = {'CHANGELOG.md': PC.public_text}      # the files that the export writes from the working copy (a script of this folder), not copies: what the checks read is what it makes
TEXT = ('.cpp', '.hpp', '.h', '.inc', '.in', '.txt', '.md', '.py', '.js', '.sh', '.bat', '.html', '.css', '.yml', '.yaml', '.json', '.cmake', '.tsv', '.csv', '.webmanifest', '')
SKIP_PREFIX = ('Community-Maps/', 'asset_catalog/sprites', 'asset_catalog/sounds', 'third_party/mbedtls', 'tests/data/lvl_core')
KINDS = collections.OrderedDict([
    ('include-private-header', re.compile(r'#\s*include\s*[<"]ants_(server|ctl|db|history)/')),
    ('link-private-target', re.compile(r'\b(ants_server_core|ants_history_core|ants_thumb|ants_ctl|ants_db|ants_sqlite|ants_history)\b(?!/)')),
    ('server-source-path', re.compile(r'\b(src|include)/ants_(server|ctl|db|history|thumb)\b')),
    ('hub', re.compile(r'(?<![A-Za-z])hub/[a-z_]+\.py|(?<![A-Za-z./])hub/(?:store/)?|python3? -m hub|\bhub\.(?:admin|server|chat|config)\b')),
    ('dockerfile', re.compile(r'\bDockerfile(?:\.[a-z]+)?\b|docker-compose[A-Za-z.-]*\.yml|docker/(?:nginx\.conf|trusted-proxies|turn)')),
    ('private-doc', re.compile(r'\b(?:SERVER|SERVER_REPLAYS|HISTORY_SERVICE|MAP_SUBMISSIONS|MAP_AI|MAP_PAGES|REPLAY_COUNTS|ADDRESS_LIMITS|ANT_3D_MODELS|SITE_NAV|SITE_STATS|HOME_SCREEN|HOME_CHAT|HOME_GAMES|ANALYTICS|HUB(?:_[A-Z]+)?)\.md\b')),
    ('site-page', re.compile(r'(?<![A-Za-z_])(?:lobby\.html|matches?\.html|admin(?:_[a-z_]+)?\.(?:html|js|css)|legal\.html|site_nav\.(?:js|css)|analytics\.js|history_page\.js|hub_here\.js|replay_(?:plays|likes|activity)\.(?:js|css)|map_(?:plays|library)\.js|match_stats\.(?:js|css)|death_map\.(?:js|css)|lobby_(?:rules|chat|direct)\.(?:js|css)|map_picker\.(?:js|css)|mapmaker_(?:ai|ai_tools|submit)\.(?:js|css)|room_sheet|seat_menu|game_modes\.js|game_type\.(?:js|css)|web/home/)')),
    ('private-tool', re.compile(r'tools/(?:web_without_docker|changelog_to_html|seo_files|map_pages|make_ai_skills|image_files_diff|image_manifest|link_inputs|relink_outputs|front_page_art|ant_models)')),
    ('ants_server', re.compile(r'\bants_server\b(?!_core)')),
    ('nginx/stack', re.compile(r'\bnginx\b|portainer|docker compose|docker-compose', re.I)),
    ('server::', re.compile(r'\bserver::|ants::server\b')),
    ('private-test', re.compile(r'\b(?:test_server|test_db|test_ctl|test_history_service|test_wss_match|test_rejoin\b|test_network_app|test_start_menu_app|test_rejoin_app|test_prediction_link)\b')),
    ('site-seam', re.compile(r'\bmapmaker_site\b|(?<![A-Za-z_./-])web/site/|\bsite_pages\b|\btest_web_site_hooks\b|\bweb_site_hooks(?:_check|_mutants)?\b')),
    ('private-path', re.compile(r'tests/(?:test_server|test_db|test_ctl|test_app_server)|tests/scripts/(?:test_hub|test_nginx|web_home|web_lobby|test_web_home|test_web_lobby)|third_party/sqlite|imgconv/|ai_skills/')),
])


def area(f):
    if f.startswith('docs/'):
        return 'docs'
    if f.startswith('tests/scripts/'):
        return 'tests/scripts'
    if f.startswith('tests/data/'):
        return 'tests/data'
    if f.startswith(('tests/test_', 'tests/common', 'tests/e2e')):
        return 'tests/C++'
    if f.startswith(('src/', 'include/')):
        return 'src+include'
    if f.startswith(('web/', 'asset_catalog')):
        return 'web'
    if f.startswith('tools/'):
        return 'tools'
    return 'root/build/ci'


def exported_text(repo, tracked):
    """The text that the export puts at the public name of a tracked file: the file's own, or what the script of DERIVED makes from it."""
    with open(os.path.join(repo, tracked), encoding='utf-8', errors='replace') as fh:
        text = fh.read()
    return DERIVED[tracked](text) if tracked in DERIVED else text


def public_names(repo, allow, private):
    """{public name: the tracked file that the export copies there} (an overlay file stands at its name without its folder)."""
    pub = C.classify(C.tracked_files(repo), allow, private)[0]
    return {C.public_name(f): f for f in pub}


def check_links(repo, allow, private):
    """The findings of the links of the exported tree: [(file, line, text)]. A relative link in a markdown file must name a file of that tree (a folder: one with files in it, or a
    README.md), a link with a heading must name a real heading of a markdown file, and README.md must reach every document of docs/ by relative links."""
    names = public_names(repo, allow, private)
    version = None
    if 'CHANGELOG.md' in names and 'CHANGELOG.md' in DERIVED and os.path.isfile(os.path.join(repo, 'VERSION')):
        with open(os.path.join(repo, 'VERSION'), encoding='utf-8') as fh:
            version = fh.read().strip()
    return links_problems(set(names), lambda name: exported_text(repo, names[name]), version)


def links_problems(names, read, version):
    """The findings of the links of a tree whose files are `names` (public names), whose text `read(name)` gives; `version` (the file VERSION's line, or None) is what the newest release of the changelog must be."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'tools'))
    import check_hygiene as H  # noqa: E402  (the tool that the exported tree runs too: one reading of links and headings)
    folders = {name.rsplit('/', 1)[0] for name in names if '/' in name}
    texts, anchors, edges, out = {}, {}, {}, []

    def text_of(name):
        if name not in texts:
            texts[name] = read(name)
        return texts[name]

    def anchors_of(name):
        if name not in anchors:
            anchors[name] = H.headings_of(text_of(name))
        return anchors[name]

    for name in sorted(n for n in names if n.endswith('.md')):
        here = os.path.dirname(name)
        edges[name] = set()
        for n, line in H.prose_lines(text_of(name)):
            line = H.INLINE_CODE.sub('', line)
            for target in H.LINK.findall(line) + H.REFDEF.findall(line):
                if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', target) or target.startswith('?'):
                    continue
                file_part, _, anchor = target.partition('#')
                file_part = file_part.split('?')[0]
                if file_part and '.' not in file_part and '/' not in file_part:
                    continue          # (not a path: `[esp+0x14](arg)` in a table of the reverse engineering)
                path = name if not file_part else os.path.normpath(os.path.join(here, urllib.parse.unquote(file_part))).replace(os.sep, '/')
                anchor = urllib.parse.unquote(anchor.split('?')[0]).lower()
                if path in names:
                    edges[name].add(path)
                elif path + '/README.md' in names:
                    edges[name].add(path + '/README.md')
                elif path not in folders and path != '.':
                    out.append((name, n, 'the link to %s names a file that the exported tree does not have' % path))
                    continue
                if anchor and path in names and path.endswith('.md') and anchor not in anchors_of(path):
                    out.append((name, n, 'the link to %s#%s names no heading of the exported page' % (path, anchor)))
    if version is not None and 'CHANGELOG.md' in names:
        top = re.search(r'^## v(\d+\.\d+\.\d+)\b', text_of('CHANGELOG.md'), re.M)
        if not top or top.group(1) != version:
            out.append(('CHANGELOG.md', 0, 'the newest release of the exported changelog is %s, not the file VERSION (%s): a release that has only lines for operators is left out there, so it needs a line for players' % ('v' + top.group(1) if top else 'none', version)))
    seen, todo = {'README.md'}, ['README.md']
    while todo:
        for nxt in sorted(edges.get(todo.pop(), ())):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    if 'README.md' not in names:
        out.append(('README.md', 0, 'the exported tree has no README.md (an overlay file)'))
    for name in sorted(names):
        if name.startswith('docs/') and name.endswith('.md') and name not in seen:
            out.append((name, 0, 'not reachable from README.md by relative links in the exported tree'))
    return out


def is_scanned(f):
    """Whether the scan of words reads this public name (a text file that is not one of the big data folders)."""
    base = os.path.basename(f)
    return not f.startswith(SKIP_PREFIX) and (os.path.splitext(f)[1].lower() in TEXT or base in ('LICENSE', 'VERSION', 'CMakeLists.txt', 'CODEOWNERS'))


def words_in(text):
    """(how many times each kind of KINDS reads in the text {kind: n}, examples) for the kinds that read in it."""
    found = collections.OrderedDict()
    examples = []
    for k, rx in KINDS.items():
        ms = list(rx.finditer(text))
        if ms:
            found[k] = len(ms)
            examples += sorted({m.group(0) for m in ms})[:2]
    return found, examples


def scan(repo, allow, private):
    """(public text file count, rows): a row for every public text file that names something private: (area, file, hits, 'kind=n;kind=n', examples)."""
    pub = C.classify(C.tracked_files(repo), allow, private)[0]
    rows = []
    scanned = 0
    for f in pub:
        if not is_scanned(f):
            continue
        try:
            text = exported_text(repo, f)
        except OSError:
            continue
        scanned += 1
        found, examples = words_in(text)
        if found:
            rows.append((area(f), f, sum(found.values()), ';'.join('%s=%d' % kv for kv in found.items()), ' | '.join(dict.fromkeys(examples))[:140]))
    rows.sort()
    return scanned, rows


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# The gate of the exported tree and its history (the end of the text at the top): the first export, the export of a release and the dry run run it, and none of them goes on when it finds anything.

FORBIDDEN_PATHS = collections.OrderedDict([       # paths that no exported tree has and no commit of its history ever touched, whatever the two lists say: a second reading of the lists, by name
    ('export-folder', re.compile(r'^export/')),
    ('container-files', re.compile(r'(?:^|/)(?:Dockerfile[^/]*|docker-compose[^/]*|\.dockerignore)$|^docker/(?!resolve_build_id\.sh$)')),
    ('hub', re.compile(r'^hub/')),
    ('server-libraries', re.compile(r'^(?:src|include)/ants_(?:server|ctl|db|history|thumb)/|^third_party/sqlite')),
    ('server-tests', re.compile(r'^tests/(?:test_server|test_db|test_ctl|test_app_server|suites_server\.sh)')),
    ('site-folders', re.compile(r'^(?:web/home/|web/site/|imgconv/|ai_skills/|docs/private/)')),
    ('private-hooks', re.compile(r'(?:^|/)private\.cmake$|_private\.(?:py|sh)$')),
    ('private-data', re.compile(r'^tests/data/bot_names_blocklist')),
    ('private-tools', re.compile(r'^tools/(?:web_without_docker|changelog_to_html|seo_files|map_pages|make_ai_skills|image_files_diff|image_manifest|link_inputs|relink_outputs|front_page_art|ant_models)')),
])
_NOT_A_PLACEHOLDER = r'(?!(?i:changeme|change-me|example|placeholder|your|password|passwd|secret|xxx|redacted|dummy|none|null|undefined|true|false|string)|[$<{%*.])'    # the start of a value that is not one: a made-up word, or a reference (`$X`, `<x>`, `{x}`, `%s`)
_HOME_PLACEHOLDER = r'(?i:user|username|you|yourname|your-name|me|someone|name|example|runner|shared|public|default)'                                                  # a folder name that is no person's
_OCTET = r'(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)'
_ADDRESS_THAT_LEAKS_NOTHING = r'(?!(?:127|10)\.|0\.0\.0\.0(?!\d|\.\d)|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.|255\.255\.255\.255(?!\d|\.\d)|1\.2\.3\.4(?!\d|\.\d))'   # loopback, private, documentation, any host, the broadcast, the example of every book
_URL_USERINFO = r'''[^/\s:@<>${}*"'()\[\]]+'''
SECRETS = collections.OrderedDict([               # strings that look like a secret: a value, never the name of a setting (the name `ANTS_SERVER_SECRET` in a document is fine, a value after it is not)
    ('github-token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}')),
    ('aws-key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('slack-token', re.compile(r'\bxox[abprs]-[A-Za-z0-9-]{10,}')),
    ('private-key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    ('webhook', re.compile(r'https?://(?:(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+|hooks\.slack\.com/services/\S+)|/api/stacks/webhooks/[0-9a-fA-F-]{16,}')),
    ('password-manager', re.compile(r'\bBW_[A-Z][A-Z_]{2,}\b')),
    ('secret-value', re.compile(r'\b[A-Z][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|API_KEY)[ \t]*[=:][ \t]*["\']?[A-Za-z0-9+/_.-]{12,}')),
    # the kinds below come last: where two kinds read the same text, the one that is named first in this list is the one that is reported
    ('local-path', re.compile(r'(?<![\w/.<$~-])/(?:Users|home)/(?!%s/)[A-Za-z0-9._-]+/|\b[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)(?!%s(?:\\|/))[A-Za-z0-9._-]+(?:\\{1,2}|/)' % (_HOME_PLACEHOLDER, _HOME_PLACEHOLDER))),
    ('url-password', re.compile(r'\b[a-z][a-z0-9+.-]*://%s:(?!(?i:pass(?:word|wd)?|pwd|secret|token|changeme|x+|redacted|example)@)%s@' % (_URL_USERINFO, _URL_USERINFO))),
    ('api-key', re.compile(r'(?<![A-Za-z0-9])(?i:api[_-]?key)["\']?[ \t]*[=:][ \t]*(?:["\']%s[A-Za-z0-9+/_.~=-]{12,}|(?=[A-Za-z0-9+/_.~=-]*\d)%s[A-Za-z0-9+/_.~=-]{12,})' % (_NOT_A_PLACEHOLDER, _NOT_A_PLACEHOLDER))),
    ('password-value', re.compile(r'(?<![A-Za-z0-9])(?i:password|passwd|pwd)["\']?[ \t]*[=:][ \t]*(?:"%s[^"\s]{7,}"|\'%s[^\'\s]{7,}\'|(?=[A-Za-z0-9._~+/=-]*\d)%s[A-Za-z0-9._~+/=-]{8,})' % (_NOT_A_PLACEHOLDER, _NOT_A_PLACEHOLDER, _NOT_A_PLACEHOLDER))),
    ('ipv4', re.compile(r'(?<![\w.])%s(?:%s\.){3}%s(?!\w|\.\d)' % (_ADDRESS_THAT_LEAKS_NOTHING, _OCTET, _OCTET))),
])
SECRET_FREE = {'private-key': ('third_party/mbedtls/',), 'ipv4': ('third_party/mbedtls/',)}     # kinds that read in the files of a vendored library as names of its constants (PEM headers of its parser) and as the numbers of the sections of the RFCs that it cites
ALL_SECRETS = re.compile('|'.join('(?:%s)' % rx.pattern for rx in SECRETS.values()))
ALL_KINDS = collections.OrderedDict(list(KINDS.items()) + list(SECRETS.items()))     # the names that a line of the kept list may use
NEUTRAL_MESSAGE = 'Changes from the working repository'                              # what the first export puts in place of a commit message that names something private
KEPT_FILE = os.path.join(HERE, 'check_export_kept.txt')
Finding = collections.namedtuple('Finding', 'kind path detail')


def read_kept(path):
    """The kept list: [(pattern, regex, {kind: n})] of a file of lines `PATTERN | kind=n, kind=n | why`: n (1 or more) is the most mentions of the kind that one file of the pattern may hold. A missing file is an
    empty list; a line that does not parse, a kind without a count, a kind that KINDS and SECRETS do not have or one that is named twice is a ValueError."""
    out = []
    if not os.path.isfile(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            parts = [p.strip() for p in line.split('|', 2)]
            specs = [k.strip() for k in parts[1].split(',')] if len(parts) > 1 else []
            if not parts[0] or not specs or not all(specs):
                raise ValueError('%s:%d: a kept line is `PATTERN | kind=n, kind=n | why`' % (path, n))
            kinds = collections.OrderedDict()
            for spec in specs:
                name, _eq, count = (x.strip() for x in spec.partition('='))
                if not count.isdigit() or int(count) < 1:
                    raise ValueError('%s:%d: `%s` has no count: a kind of a kept line is name=n, n a whole number of 1 or more (the most mentions that one file may hold)' % (path, n, spec))
                if name not in ALL_KINDS:
                    raise ValueError('%s:%d: no such kind of words or secrets: %s' % (path, n, name))
                if name in kinds:
                    raise ValueError('%s:%d: the kind %s is named twice' % (path, n, name))
                kinds[name] = int(count)
            out.append((parts[0], C.glob_to_regex(parts[0]), kinds))
    return out


class KeptUse:
    """What the lines of the kept list were needed for: for each (line, kind) the most mentions that one file of the tree holds, and the (line, kind) pairs that a line of the history needed."""

    def __init__(self):
        self.tree = {}
        self.history = set()

    def saw(self, lines, kind, count):
        for i in lines:
            self.tree[(i, kind)] = max(self.tree.get((i, kind), 0), count)


def allowance(kept, path, kind):
    """(n, [index]): the most mentions of the kind that the kept list allows in this file (the largest n of the lines that name the file and the kind; 0 when there is none), and those lines."""
    lines = [i for i, (_p, rx, kinds) in enumerate(kept) if kind in kinds and rx.match(path)]
    return max((kept[i][2][kind] for i in lines), default=0), lines


def kept_notes(kept, use):
    """The lines of the kept list to change, as notes: a (line, kind) that nothing needs (delete it), and one whose n is higher than the most that any file holds (lower it)."""
    out = []
    for i, (pattern, _rx, kinds) in enumerate(kept):
        for kind, n in kinds.items():
            most = use.tree.get((i, kind), 0)
            if (i, kind) in use.history:
                continue
            if most == 0:
                out.append('the kept list has a line that nothing needs (delete it): %s | %s=%d' % (pattern, kind, n))
            elif most < n:
                out.append('the kept list allows more than the tree holds (lower the count to %d): %s | %s=%d' % (most, pattern, kind, n))
    return out


def tree_files(tree):
    """The files of a folder, as paths with '/', without its .git."""
    out = []
    for root, dirs, names in os.walk(tree):
        dirs[:] = sorted(d for d in dirs if d != '.git')
        out.extend(os.path.relpath(os.path.join(root, n), tree).replace(os.sep, '/') for n in sorted(names) if not (root == tree and n == '.git'))
    return out


def forbidden_kind(path):
    """The name of the class of FORBIDDEN_PATHS that this path is in, or None."""
    return next((k for k, rx in FORBIDDEN_PATHS.items() if rx.search(path)), None)


def secrets_in(path, text):
    """[(kind, text)] of the strings that look like a secret in the text of a file with this name. A string that overlaps one that an earlier kind of SECRETS found is that kind's, not reported twice."""
    out, spans = [], []
    if not ALL_SECRETS.search(text):
        return out
    for kind, rx in SECRETS.items():
        if path.startswith(SECRET_FREE.get(kind, ())):
            continue
        found = list(rx.finditer(text))
        out.extend((kind, m.group(0)) for m in found if not any(m.start() < end and start < m.end() for start, end in spans))
        spans.extend(m.span() for m in found)
    return out


def redacted(s):
    return '%s... (%d characters)' % (s[:4], len(s))


def message_problems(text):
    """[str] of what a commit message holds that must not read in the public repository: a word of KINDS ('kind (n)') and a string that looks like a secret ('kind: first letters... (n characters)'). The message has no kept
    list: the same function decides which message the first export replaces (NEUTRAL_MESSAGE) and which one the gate refuses."""
    words, _examples = words_in(text)
    return ['%s (%d)' % kv for kv in words.items()] + ['%s: %s' % (kind, redacted(found)) for kind, found in secrets_in('', text)]


def read_text(full):
    """The text of a file, or None for a file that is not text (a NUL byte in its first 8 KB)."""
    with open(full, 'rb') as fh:
        head = fh.read(8192)
        return None if b'\0' in head else (head + fh.read()).decode('utf-8', 'replace')


def check_tree(tree, repo, allow, private, kept, use=None):
    """The findings of the folder `tree`, which holds the exported tree of the checkout `repo` (its two lists, its overlay): [Finding]. `kept` is read_kept's list; `use` (a KeptUse, or None) is told which lines of
    it the tree needed (for kept_notes). A kind that a file holds more often than the kept list allows is a finding; the secrets of that kind are each one finding then."""
    expected = public_names(repo, allow, private)
    files = tree_files(tree)
    use = use if use is not None else KeptUse()
    out, texts = [], {}
    for f in files:
        kind = forbidden_kind(f)
        if kind:
            out.append(Finding('path', f, 'a path of the class %s: the exported tree has none' % kind))
        elif f not in expected:
            out.append(Finding('path', f, 'not a file of the public list (export/classify.py --list public)'))
    present = set(files)
    out.extend(Finding('missing', f, 'a file of the public list that the tree does not have') for f in sorted(set(expected) - present))
    for f in files:
        try:
            text = read_text(os.path.join(tree, *f.split('/')))
        except OSError as error:
            out.append(Finding('path', f, 'cannot be read: %s' % error))
            continue
        if text is None:                # (a file that is not text: its path is judged above, and the files that can be binary are on the public list by name; what is in them is not read)
            continue
        texts[f] = text
        if is_scanned(f):
            found, examples = words_in(text)
            for k, count in found.items():
                allowed, lines = allowance(kept, f, k)
                use.saw(lines, k, count)
                if count > allowed:
                    out.append(Finding('words', f, '%s (%d): %s%s' % (k, count, ' | '.join(e for e in examples if KINDS[k].search(e))[:100], ' (the kept list allows %d)' % allowed if allowed else '')))
        by_kind = collections.OrderedDict()
        for k, m in secrets_in(f, text):
            by_kind.setdefault(k, []).append(m)
        for k, matches in by_kind.items():
            allowed, lines = allowance(kept, f, k)
            use.saw(lines, k, len(matches))
            if len(matches) > allowed:
                out.extend(Finding('secret', f, '%s: %s%s' % (k, redacted(m), ' (%d of the kind, the kept list allows %d)' % (len(matches), allowed) if allowed else '')) for m in matches)
    version = texts['VERSION'].strip() if 'VERSION' in texts else None
    out.extend(Finding('links', '%s%s' % (f, ':%d' % n if n else ''), why) for f, n, why in links_problems(present, lambda name: texts.get(name, ''), version))
    return out


def history_paths(git_dir):
    """Every path that any commit of the repository touched, once, as git gives it with -z (no quoting). A merge counts with what it changed against its first parent (git log shows no path of a merge otherwise)."""
    done = subprocess.run(['git', '-C', git_dir, 'log', '--all', '--name-only', '-z', '--no-renames', '--diff-merges=first-parent', '--format='], capture_output=True)
    if done.returncode != 0:
        raise RuntimeError('git log failed in %s: %s' % (git_dir, done.stderr.decode('utf-8', 'replace').strip()))
    return sorted({p.decode('utf-8', 'replace') for p in done.stdout.split(b'\0') if p})


def first_commit_of(git_dir, path):
    """The short name of the newest commit that touched the path (for the message of a finding)."""
    done = subprocess.run(['git', '-C', git_dir, 'log', '--all', '-1', '--format=%h', '--no-renames', '--', path], capture_output=True, text=True)
    return done.stdout.strip() or '?'


def history_messages(git_dir):
    """[(short name of the commit, message)] of every commit of every branch and tag."""
    done = subprocess.run(['git', '-C', git_dir, 'log', '--all', '-z', '--format=%H%x1f%B'], capture_output=True)
    if done.returncode != 0:
        raise RuntimeError('git log failed in %s: %s' % (git_dir, done.stderr.decode('utf-8', 'replace').strip()))
    records = (r.decode('utf-8', 'replace').partition('\x1f') for r in done.stdout.split(b'\0') if r)
    return [(name.strip()[:8], message) for name, _sep, message in records]


def check_history(git_dir, repo, allow, private, kept=(), use=None):
    """(the findings, the number of commits) of the whole history of the git repository at `git_dir` (every commit of every branch and tag): a path that was ever touched and is forbidden or not of the public list
    (a path of the private list is not), a line that a commit added and that looks like a secret (the diff of a merge counts against its first parent), and a commit message that names something private or holds a
    secret-looking string. A secret-looking line of a file is no finding when the kept list names that file and kind (the lines of the history have no count); `use` is told which lines of the kept list that
    took. The findings are [Finding]. A binary file's bytes are not read: the files that can be binary are on the public list by name, which the path check holds."""
    expected = public_names(repo, allow, private)
    use = use if use is not None else KeptUse()
    proc = subprocess.Popen(['git', '-C', git_dir, '-c', 'core.quotepath=false', 'log', '--all', '-p', '-U0', '--no-color', '--no-ext-diff', '--no-renames', '--diff-merges=first-parent', '--format=%x01%H'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, seen, commit, path, commits = [], set(), '', None, 0
    for raw in proc.stdout:
        line = raw.decode('utf-8', 'replace').rstrip('\n')
        if line.startswith('\x01'):
            commit = line[1:9]
            commits += 1
        elif line.startswith('diff --git '):
            rest = line[len('diff --git a/'):]                      # no renames: the line is `a/X b/X`, so X is the first half (None: a name that git quotes, which only the skip of a vendored library needs)
            half = (len(rest) - 3) // 2
            path = rest[:half] if '"' not in line and rest[half:half + 3] == ' b/' and rest[half + 3:] == rest[:half] else None
        elif line.startswith('+') and not line.startswith('+++ ') and ALL_SECRETS.search(line):
            for kind, found in secrets_in(path or '', line):
                key = (path, kind, found)
                if key in seen:
                    continue
                seen.add(key)
                allowed, lines = allowance(kept, path, kind) if path else (0, [])
                if allowed:
                    use.history.update((i, kind) for i in lines)
                else:
                    out.append(Finding('history-secret', path or '?', 'commit %s added %s: %s' % (commit, kind, redacted(found))))
    proc.stdout.close()
    error = proc.stderr.read().decode('utf-8', 'replace').strip()
    if proc.wait() != 0:
        raise RuntimeError('git log failed in %s: %s' % (git_dir, error))
    for p in history_paths(git_dir):
        kind = forbidden_kind(p)
        if kind:
            out.append(Finding('history-path', p, 'commit %s touched a path of the class %s' % (first_commit_of(git_dir, p), kind)))
        elif p not in expected and not (C.in_list(allow, p) and not C.in_list(private, p)):
            out.append(Finding('history-path', p, 'commit %s touched a path that is not on the public list' % first_commit_of(git_dir, p)))
    for name, message in history_messages(git_dir):
        problems = message_problems(message)
        if problems:
            out.append(Finding('history-message', name, 'the message of this commit holds %s' % ', '.join(problems)))
    return out, commits


def gate(args, allow, private):
    """The gate (--tree, --history): prints the findings and returns the exit status, 1 when there is any."""
    findings, notes = [], []
    use = KeptUse()
    try:
        kept = read_kept(args.kept)
        if args.tree:
            findings += check_tree(os.path.abspath(args.tree), os.path.abspath(args.repo), allow, private, kept, use)
            notes.append('the tree %s: %d files read' % (args.tree, len(tree_files(args.tree))))
        if args.history:
            found, commits = check_history(os.path.abspath(args.history), os.path.abspath(args.repo), allow, private, kept, use)
            findings += found
            notes.append('the history of %s: %d commits read' % (args.history, commits))
        if args.tree:
            notes = kept_notes(kept, use) + notes
    except (ValueError, RuntimeError) as error:
        print('check_export: %s' % error, file=sys.stderr)
        return 2
    for f in sorted(findings, key=lambda f: (f.kind, f.path))[:300]:
        print('%-15s %s: %s' % (f.kind, f.path, f.detail))
    if len(findings) > 300:
        print('... and %d more' % (len(findings) - 300))
    for note in notes:
        print('note: ' + note)
    print('export gate: %d finding(s)' % len(findings))
    return 1 if findings else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--repo', default=os.path.dirname(HERE))
    ap.add_argument('--allow', default=os.path.join(HERE, 'allowlist.txt'))
    ap.add_argument('--private', default=os.path.join(HERE, 'private.txt'))
    ap.add_argument('--list', action='store_true', help='print one row for every file that names something private')
    ap.add_argument('--tsv', help='write the rows to this file')
    ap.add_argument('--links', action='store_true', help='also check the links of the exported tree (exit 1 on a problem: this one is not report only)')
    ap.add_argument('--strict', action='store_true', help='exit 1 when any public text file names something private (off: the gate of the export is --tree)')
    ap.add_argument('--tree', help='the gate: the folder that holds the exported tree (exit 1 on a finding)')
    ap.add_argument('--history', help='the gate: the git repository whose whole history is read (exit 1 on a finding); with --tree, both')
    ap.add_argument('--kept', default=KEPT_FILE, help='the kept list of the gate (default: export/check_export_kept.txt)')
    args = ap.parse_args(argv)
    allow, private = C.read_list(args.allow), C.read_list(args.private)
    if args.tree or args.history:
        return gate(args, allow, private)
    broken = []
    if args.links:
        broken = check_links(args.repo, allow, private)
        for f, n, why in broken:
            print('%s%s: %s' % (f, ':%d' % n if n else '', why))
        print('links of the exported tree: %d problem(s)' % len(broken))
    scanned, rows = scan(args.repo, allow, private)
    by_kind = collections.Counter()
    files_of_kind = collections.Counter()
    for _area, _f, _n, kinds, _ex in rows:
        for kv in kinds.split(';'):
            k, n = kv.rsplit('=', 1)
            by_kind[k] += int(n)
            files_of_kind[k] += 1
    by_area = collections.Counter(r[0] for r in rows)
    mode = 'strict' if args.strict else 'report only'
    print('words that must not read in the public tree (%s): %d of %d public text files name something private (%d hits)' % (mode, len(rows), scanned, sum(by_kind.values())))
    if rows:
        print('  by kind: ' + ', '.join('%s %d files' % (k, files_of_kind[k]) for k in KINDS if files_of_kind[k]))
        print('  by area: ' + ', '.join('%s %d' % kv for kv in sorted(by_area.items())))
    if args.list:
        for r in rows:
            print('%-14s %-62s %4d  %s  %s' % r)
    if args.tsv:
        with open(args.tsv, 'w', encoding='utf-8') as o:
            o.write('area\tfile\thits\tkinds\texamples\n')
            for r in rows:
                o.write('\t'.join(map(str, r)) + '\n')
    return 1 if broken or (args.strict and rows) else 0


if __name__ == '__main__':
    sys.exit(main())
