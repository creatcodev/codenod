#!/usr/bin/env python3
"""CodeNod bridge: approve or deny what Claude Code wants to do, from your Garmin watch.

  codenod.py setup             set up everything it can, check the rest, say what's next
  codenod.py status            check that everything is connected (changes nothing)
  codenod.py pair              show the address and token for the phone settings
  codenod.py serve             run the bridge (Claude Code also starts it by itself)
  codenod.py install [DIR]     add the Claude Code hooks (all projects, or just DIR)
  codenod.py uninstall [DIR]   remove them again
  codenod.py autostart on|off  start the bridge when you log in (macOS, Linux)
  codenod.py stop              stop the bridge (Claude Code starts it again)
  codenod.py new-token         replace the watch token (the old one stops working)
  codenod.py demo              serve made-up requests for trying the watch app
  codenod.py hook              called by Claude Code, not by you

With the CodeNod plugin for Claude Code, /codenod:setup runs "setup --plugin":
the plugin provides the hooks, and the token is shown in a page on this
computer instead of in the chat, so it never reaches Claude.

Only the Python standard library is used (Python 3.8 or newer). The bridge
listens on 127.0.0.1 only. Use "tailscale serve" to reach it from your phone.

Safety rules this file keeps:
  * If anything goes wrong, a hook makes no decision, so Claude Code shows its
    normal prompt. Nothing is ever approved by default or on a timeout.
  * The watch and the hooks use different tokens. The watch token can only
    read status and answer requests; it cannot create them.
  * What the watch shows is what runs: approval text is plain ASCII and every
    other character is shown as an escape such as \\u0430.
  * Nothing is sent anywhere except to your own watch, and nothing is logged
    except the time, the decision and the tool's name.
"""
import json
import os
import re
import sys
import time

APP = "CodeNod"
VERSION = "1.0.0"
API = 2                      # the watch checks this to spot an old bridge

PORT = int(os.environ.get("CODENOD_PORT", "8787"))
HOME = os.environ.get("CODENOD_HOME", os.path.expanduser("~/.codenod"))
WATCH_TOKEN_FILE = os.path.join(HOME, "watch_token")
HOOK_TOKEN_FILE = os.path.join(HOME, "hook_token")
SCRIPT = os.path.abspath(__file__)

PERMISSION_WAIT = 3600       # seconds a request waits for the watch
DETAIL_MAX = 2000            # characters of a request sent to the watch
DIFF_FILE_MAX = 512 * 1024   # larger files are not read to make a diff
SESSION_TTL = 12 * 3600
MAX_SESSIONS = 5
MAX_PENDING = 20             # more than this go straight to the normal prompt
HOOK_BODY_MAX = 16 * 1024 * 1024
WATCH_BODY_MAX = 4 * 1024
STATE_MAX = 8 * 1024         # bytes of state sent to the watch; small watches run out of memory
BAD_TOKEN_DELAY = 1.0        # wrong tokens are answered one at a time, this slowly
TOKEN_WORDS = 5              # 5 words from 1024 = 50 bits; at 1 guess a second,
                             # guessing takes millions of years
SERVE_WAIT = 20              # seconds setup waits for "tailscale serve"
HTTPS_WAIT = 15              # seconds status waits for the https address to answer
HTTPS_WAIT_SETUP = 60        # setup waits longer: the first visit gets the certificate
AWAKE_FOR = 30 * 60          # a busy session keeps the computer awake this long after its
                             # last event (a long command sends none while it runs)

# These need a real answer, not a yes or no, so they are left to the computer.
MAC_ONLY_TOOLS = ("AskUserQuestion", "ExitPlanMode")

STATUS_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                 "PostToolUseFailure", "Notification", "Stop", "StopFailure",
                 "Interrupt", "SessionEnd")

# Each line of an approval starts with one of these, which the watch uses to
# colour it and then hides.
TEXT, ADD, REMOVE, NOTE, WARN = " ", "+", "-", "@", "!"


# ---------------------------------------------------------------- text helpers

def clean(text):
    """Status text: keep letters of any language, make invisible ones visible."""
    out = []
    for ch in str(text).replace("\r\n", "\n").replace("\t", "  "):
        if ch == "\n" or ch.isprintable():
            out.append(ch)
        else:
            out.append("\\u%04x" % ord(ch))
    return "".join(out)


def strict(text):
    """Approval text: printable ASCII only.

    Look-alike letters (Cyrillic a for Latin a), zero-width and right-to-left
    characters, and glyphs the watch font may not have are all shown as
    escapes, so the user cannot be shown one thing while another runs.
    """
    out = []
    for ch in str(text).replace("\r\n", "\n").replace("\r", "\\r").replace("\t", "  "):
        if ch == "\n" or " " <= ch <= "~":
            out.append(ch)
        elif ord(ch) <= 0xFFFF:
            out.append("\\u%04x" % ord(ch))
        else:
            out.append("\\U%08x" % ord(ch))
    return "".join(out)


def clip(text, limit):
    text = clean(text).strip()
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def one_line(text, limit):
    return clip(re.sub(r"\s+", " ", str(text)), limit)


def strip_context(prompt):
    """Drop the context blocks editors put around what the user typed."""
    return re.sub(r"<(ide_\w+|system-reminder)>.*?</\1>", "", str(prompt), flags=re.S)


def short_path(path, cwd):
    path = str(path or "")
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        return path[len(cwd.rstrip("/")) + 1:]
    return path


def outside(path, cwd):
    """True if path is not inside cwd, after resolving any ".." in it."""
    path = str(path or "")
    if not cwd:
        return False
    full = os.path.normpath(os.path.join(cwd, path))
    return not full.startswith(os.path.normpath(cwd) + os.sep)


def split_mcp(tool):
    """mcp__server__name -> (name, server); other tools -> (tool, "")."""
    parts = tool.split("__", 2)
    if len(parts) == 3 and parts[0] == "mcp":
        return parts[2], parts[1]
    return tool, ""


# ------------------------------------------------------------ approval detail

def marked(marker, text):
    return [marker + line for line in strict(text).split("\n")]


def diff_lines(old, new):
    """A line diff of two texts, as marked lines, with one line of context."""
    import difflib
    a, b = str(old).split("\n"), str(new).split("\n")
    out = []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(1):
        if out:
            out.append(NOTE + "...")
        for op, i1, i2, j1, j2 in group:
            if op == "equal":
                out += [TEXT + strict(x) for x in a[i1:i2]]
            if op in ("replace", "delete"):
                out += [REMOVE + strict(x) for x in a[i1:i2]]
            if op in ("replace", "insert"):
                out += [ADD + strict(x) for x in b[j1:j2]]
    return out or [NOTE + "(no change)"]


def read_small_text(path):
    """The file's text if it is a small readable text file, else None."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > DIFF_FILE_MAX:
            return None
        with open(path, "rb") as f:
            raw = f.read(DIFF_FILE_MAX + 1)
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def file_state(path, cwd):
    """What is on disk now at a Write's path: {"exists": bool, "text": str or None}.

    Read in the hook, which runs inside Claude Code and so may open folders that
    macOS keeps from a bridge started at login.
    """
    path = str(path)
    if cwd and not os.path.isabs(path):
        path = os.path.join(cwd, path)
    exists = os.path.lexists(path)
    return {"exists": exists, "text": read_small_text(path) if exists else None}


def touches_codenod(data):
    """Could this request read the pairing words or answer CodeNod's requests?

    Claude allowed to do that could approve its own requests. A best effort: a
    command can always hide what it does, so this only adds a warning.
    """
    text = json.dumps(data, ensure_ascii=False).lower()
    marks = (".codenod", "codenod.py", "bin/codenod", "watch_token", "hook_token", "/w/decide",
             "127.0.0.1:%d" % PORT, "localhost:%d" % PORT, os.path.normpath(HOME).lower())
    return any(m in text for m in marks)


def describe(tool, data, cwd, before=None):
    """(title, lines) for the approval screen. Every line starts with a marker.

    before is file_state() of a Write's target, if the hook sent it.
    """
    label, server = split_mcp(tool)
    lines = []
    if touches_codenod(data):
        lines += marked(WARN, "Touches CodeNod itself: it could answer its own requests")
    if server:
        lines += marked(NOTE, "From: " + server)

    def file_header(path):
        if outside(path, cwd):
            lines.extend(marked(WARN, "Outside this project:"))
        lines.extend(marked(NOTE, short_path(path, cwd)))

    if tool == "Bash" and "command" in data:
        if data.get("dangerouslyDisableSandbox"):
            lines += marked(WARN, "Runs outside the sandbox")
        if data.get("run_in_background"):
            lines += marked(NOTE, "Runs in the background")
        lines += marked(TEXT, data["command"])
        return "Run command", lines

    if tool == "Edit" and "file_path" in data:
        file_header(data["file_path"])
        if data.get("replace_all"):
            lines += marked(NOTE, "Every match is replaced")
        lines += diff_lines(data.get("old_string", ""), data.get("new_string", ""))
        return "Edit file", lines

    if tool == "MultiEdit" and "file_path" in data:
        file_header(data["file_path"])
        for n, e in enumerate(data.get("edits") or []):
            if not isinstance(e, dict):
                continue
            lines += marked(NOTE, "Change %d%s" % (n + 1, ", every match" if e.get("replace_all") else ""))
            lines += diff_lines(e.get("old_string", ""), e.get("new_string", ""))
        return "Edit file", lines

    if tool == "Write" and "file_path" in data:
        file_header(data["file_path"])
        content = str(data.get("content", ""))
        if not isinstance(before, dict):
            before = file_state(data["file_path"], cwd)
        if before.get("exists"):
            old = before.get("text")
            if not isinstance(old, str):
                lines += marked(WARN, "Replaces a file that can't be compared. Full new text:")
                lines += marked(ADD, content)
            else:
                lines += marked(NOTE, "Changes to the existing file:")
                lines += diff_lines(old, content)
            return "Replace file", lines
        lines += marked(ADD, content)
        return "Create file", lines

    if tool == "NotebookEdit" and "notebook_path" in data:
        file_header(data["notebook_path"])
        mode = str(data.get("edit_mode") or "replace")
        cell = data.get("cell_id") or data.get("cell_number")
        lines += marked(NOTE, "%s cell%s" % (mode.capitalize(), " " + str(cell) if cell is not None else ""))
        if mode != "delete":
            lines += marked(ADD, data.get("new_source", ""))
        return "Edit notebook", lines

    if tool == "WebFetch" and "url" in data:
        lines += marked(TEXT, data["url"])
        return "Open web page", lines

    if tool == "WebSearch" and "query" in data:
        lines += marked(TEXT, data["query"])
        return "Search the web", lines

    lines += marked(TEXT, json.dumps(data, ensure_ascii=True, indent=1))
    return label, lines


def fit_detail(lines, limit=DETAIL_MAX):
    """Join marked lines, cut at limit characters. Returns (text, chars cut)."""
    full = "\n".join(lines)
    if len(full) <= limit:
        return full, 0
    return full[:limit], len(full) - limit


def activity_for(tool, data):
    """One short line for the progress screen."""
    tool = split_mcp(tool)[0]
    for key in ("description", "file_path", "command", "pattern", "url", "query"):
        if data.get(key):
            value = data[key]
            if key == "file_path":
                value = os.path.basename(str(value))
            return one_line("%s: %s" % (tool, value), 110)
    return one_line(tool, 110)


# ---------------------------------------------------------------------- state

class Store:
    def __init__(self):
        import threading
        self.cond = threading.Condition()
        self.sessions = {}
        self.pending = {}    # id -> request, oldest first
        self.answered = {}   # id -> decision made on the watch
        self.watch_seen = None   # when the watch last checked in

    def _session(self, ev):
        sid = str(ev.get("session_id") or "unknown")[:100]
        s = self.sessions.get(sid)
        if s is None:
            if len(self.sessions) >= 50:   # forget the oldest
                del self.sessions[min(self.sessions, key=lambda k: self.sessions[k]["seen"])]
            s = self.sessions[sid] = {
                "id": sid, "name": "", "state": "idle", "act": "", "prompt": "",
                "last": "", "tools": 0, "started": time.time(), "ended": None,
                "seen": time.time(), "at": 0.0}
        if ev.get("cwd") and not s["name"]:
            s["name"] = one_line(os.path.basename(str(ev["cwd"]).rstrip("/")) or "/", 24)
        s["seen"] = time.time()
        return s

    def _drop(self, match):
        for rid in [r for r, q in self.pending.items() if match(q)]:
            del self.pending[rid]
        self.cond.notify_all()

    def event(self, ev):
        with self.cond:
            name = ev.get("hook_event_name")
            sid = str(ev.get("session_id") or "unknown")[:100]
            if name == "SessionEnd":
                self.sessions.pop(sid, None)
                self._drop(lambda q: q["sid"] == sid)
                return
            s = self._session(ev)
            tool = str(ev.get("tool_name") or "")
            data = ev.get("tool_input")
            data = data if isinstance(data, dict) else {}

            if name in ("PostToolUse", "PostToolUseFailure"):
                # It ran, so it was answered on the computer if it is still listed.
                self._drop(lambda q: q["sid"] == sid and q["tool"] == tool
                           and q["input"] == data)

            # Status hooks run in the background and can arrive out of order.
            try:
                at = float(ev.get("codenod_at") or time.time())
            except (TypeError, ValueError):
                at = time.time()
            if at < s["at"]:
                return
            s["at"] = at

            if name == "UserPromptSubmit":
                s.update(state="working", act="Thinking", tools=0, last="",
                         started=time.time(), ended=None,
                         prompt=one_line(strip_context(ev.get("prompt", "")), 120))
                self._drop(lambda q: q["sid"] == sid and not q["agent"])
            elif name in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
                if ev.get("agent_id") and s["state"] == "done":
                    return   # a background agent is still going after the answer
                s.update(state="working", ended=None)
                if name == "PreToolUse":
                    s["tools"] += 1
                    s["act"] = activity_for(tool, data)
            elif name == "Notification":
                if ev.get("notification_type") == "permission_prompt" and \
                        not any(q["sid"] == sid for q in self.pending.values()):
                    s.update(state="needs_mac", act="Waiting for you on the computer")
            elif name in ("Stop", "StopFailure", "Interrupt"):
                s["state"] = {"Stop": "done", "StopFailure": "error",
                              "Interrupt": "stopped"}[name]
                s["ended"] = time.time()
                s["last"] = clip(ev.get("last_assistant_message") or ev.get("error") or "", 400)
                self._drop(lambda q: q["sid"] == sid and not q["agent"])

    def ask(self, ev, still_connected, wait=PERMISSION_WAIT):
        """Hold a permission request until the watch answers. None = no decision."""
        import secrets
        tool = str(ev.get("tool_name") or "?")
        data = ev.get("tool_input")
        data = data if isinstance(data, dict) else {}
        cwd = str(ev.get("cwd") or "")
        title, lines = describe(tool, data, cwd, ev.get("codenod_before"))
        detail, cut = fit_detail(lines)
        with self.cond:
            s = self._session(ev)
            try:
                s["at"] = max(s["at"], float(ev.get("codenod_at") or time.time()))
            except (TypeError, ValueError):
                pass
            if tool in MAC_ONLY_TOOLS:
                s.update(state="needs_mac", act="Claude has a question. Answer on the computer."
                         if tool == "AskUserQuestion" else "Plan ready. Review it on the computer.")
                return None
            if len(self.pending) >= MAX_PENDING:
                return None
            rid = secrets.token_hex(8)
            self.pending[rid] = {
                "sid": s["id"], "agent": ev.get("agent_id"), "tool": tool, "input": data,
                "title": one_line(strict(title), 40), "name": s["name"],
                "detail": detail, "cut": cut, "decision": None}
            self.cond.notify_all()
            deadline = time.time() + wait
            while time.time() < deadline:
                q = self.pending.get(rid)
                if q is None:
                    return None
                if q["decision"]:
                    del self.pending[rid]
                    s["state"] = "working"
                    return q["decision"]
                if not still_connected():
                    break    # answered on the computer, or the session went away
                self.cond.wait(0.5)
            self.pending.pop(rid, None)
            self.cond.notify_all()
            return None

    def decide(self, rid, decision):
        with self.cond:
            if self.answered.get(rid) == decision:
                return True  # the watch retried after a lost reply
            q = self.pending.get(rid)
            if q is None or q["decision"]:
                return False
            q["decision"] = decision
            self.answered[rid] = decision
            while len(self.answered) > 50:
                del self.answered[next(iter(self.answered))]
            self.cond.notify_all()
            return True

    def _waiting(self):
        return [(r, q) for r, q in self.pending.items() if not q["decision"]]

    def busy(self):
        """Is Claude working, or waiting for an answer? Then the computer should stay awake."""
        now = time.time()
        with self.cond:
            if self._waiting():
                return True
            return any(s["state"] in ("working", "needs_mac") and now - s["seen"] < AWAKE_FOR
                       for s in self.sessions.values())

    def status(self):
        with self.cond:
            seen = self.watch_seen
            return {"version": VERSION, "api": API, "pending": len(self._waiting()),
                    "watch_seen": None if seen is None else int(time.time() - seen)}

    def peek(self):
        with self.cond:
            waiting = self._waiting()
            return {"api": API, "n": len(waiting), "id": waiting[0][0] if waiting else ""}

    def snapshot(self):
        now = time.time()
        with self.cond:
            for sid in [k for k, s in self.sessions.items() if now - s["seen"] > SESSION_TTL]:
                del self.sessions[sid]
            waiting = self._waiting()
            asking = {q["sid"] for _, q in waiting}
            rows = sorted(self.sessions.values(), key=lambda s: s["seen"], reverse=True)
            sessions = [{
                "id": s["id"], "name": s["name"],
                "state": "asking" if s["id"] in asking else s["state"],
                "act": s["act"], "prompt": s["prompt"], "last": s["last"],
                "tools": s["tools"], "secs": int((s["ended"] or now) - s["started"]),
            } for s in rows[:MAX_SESSIONS]]
            req = None
            if waiting:
                rid, q = waiting[0]
                req = {"id": rid, "title": q["title"], "name": q["name"],
                       "detail": q["detail"], "cut": q["cut"]}
            state = {"api": API, "pending": len(waiting), "req": req, "sessions": sessions}
        return fit_state(state)


def json_bytes(body):
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def fit_state(state, limit=STATE_MAX):
    """Make the watch's state fit in limit bytes: drop the oldest sessions, then
    shorten their text. The request itself is never cut here (DETAIL_MAX keeps it small)."""
    sessions = state["sessions"]
    while len(json_bytes(state)) > limit and len(sessions) > 1:
        sessions.pop()
    for s in sessions:
        if len(json_bytes(state)) <= limit:
            break
        s["last"], s["prompt"], s["act"] = clip(s["last"], 100), clip(s["prompt"], 60), clip(s["act"], 60)
    return state


# --------------------------------------------------------------------- tokens

def ensure_home():
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    try:
        os.chmod(HOME, 0o700)
    except OSError:
        pass


# The watch token is typed on a phone, so it is made of short common words.
WORDS = """
able acid acre act actor add admit adopt adult after again agent agree ahead aim air
alarm album alert alien alike alive alley allow alpha amber ample angle ankle apple
april apron arch arena argue arm armor army arrow art ask atlas atom attic audio aunt
avoid awake award away axis baby back bacon badge bag bake baker ball band bank barn
base basic basin batch bath beach beam bean bear beard beat bed bee beef begin bell belt
bench berry best bike bill bird birth bit black blade blank blend blind block bloom blue
board boat body bold bolt bone bonus book boost boot boss bow bowl box brain brake brass
brave bread break brick brief bring broad brook broom brown brush buddy build bulb bulk
bunch bus bush busy buyer cabin cable cage cake calm camel camp canal candy canoe cape
car card cargo carry cart case cash cat catch cause cave cedar cell cello chain chair
chalk champ chant charm chart chase cheap check cheek chef chess chest chick chief child
chili chin chip chord cider city claim clap class claw clay clean clear clerk click
cliff climb clock close cloth cloud clown club clue coach coast coat cocoa code coin
cold color comb comet comic cook cool copy coral cord core corn cost couch count court
cover cow crab craft crane crawl cream creek crew crisp crop cross crowd crown crumb
crush crust cube cup curb curl curve cycle daily dairy daisy dance dash data date dawn
day deal deck decor deep deer delay delta denim depth desk dial diary dice diet digit
dish dive dock dog doll dome door dot dough dove down dozen draft drain drama draw dream
dress drift drill drink drive drop drum duck dune dusk dust eager eagle early earth
easel east echo edge eel egg eight elbow elder elk elm email ember empty end enjoy enter
entry envy equal era error essay even event exact exam excel exit extra face fact fade
fair fairy fall fancy farm fast fault feast fence ferry fever fiber field fig film final
find fine fire firm fish fist five flag flame flash flat fleet flint float flock flood
floor flour fluid flute fly foam focus fog folk food foot force fork form fort forum fox
frame fresh frog front frost fruit fuel fun funny fur game gate gauge gear gecko gem
genre giant gift give glad glass glide globe glove glow glue goal goat gold golf good
goose gown grab grace grade grain grand grape grass gravy great green grid grill grin
grip group grove grow guard guess guest guide gulf gum habit hair half hall hand happy
hard harp hat hawk hazel head heart heat hedge hello help herb hero heron hill hint hip
hobby hold home honey hood hook hope horn horse hotel hour house hub hug human humor
hunt hurry husky hut ice icon idea igloo image inch index ink inlet input item ivory ivy
jade jam jar jazz jeans jelly jet jewel job jog join joke jolly joy juice jump just
kayak keen keep key kid kind king kit kite kiwi knee knife knock knot koala label lace
lake lamb lamp land lane large laser latch late laugh lava lawn layer leaf lean learn
leash lemon lens level lever lid light lilac lily limb lime limit line linen lion lip
list live llama load loaf lobby local lock lodge loft logic long loop lotus loud love
lucky lunar lunch lung lyric macro magic mail main major make mango maple march marsh
mask mason mat match math maze meal medal media melon memo menu merit mesh metal meter
mild milk mill mimic mind mint mist mix model modem molar month moon moose moss motor
mouse mouth move movie mud mule mural music myth nail name navy near neck neon nerve
nest net never news next nice night nine noble node noise north nose note novel nurse
nut oak oasis ocean odd offer olive omega onion open opera orbit order organ otter outer
oval oven owl owner pace pack page paint pair palm panda panel paper park party pass
pasta paste patch path patio pause peace peach peak pear pearl pedal pen penny perch pet
phone photo piano pick piece pig pilot pin pine pink pipe pitch pizza place plain plan
plant plate play plaza plot plum plus poem poet point polar pole pond pony pool poppy
porch port post pouch power press price print prize proof prose proud prune pulse pump
pupil puppy quack quail quart queen quest quick quiet quilt quiz quote race radar radio
raft rail rain raise rake ramp ranch range rapid raven ray razor reach ready real red
reef relax relay rent reply rest rib rice rich ride ridge right ring rise river road
roast robe robin robot rock roof room root rope rose rotor rough round route royal ruby
rug rule ruler run rural rush safe sail salad salon salt sand satin sauce sauna save
scale scarf scene scoop scout sea seal seat seed self sense set seven shade shake shape
share shark sharp shed sheep shelf shell shift shine ship shirt shoe shop shore short
show shrub side sight sign silk sing siren six size skate ski skill skin skirt sky slate
sled sleep slice slide slope slow small smart smile smoke snack snail snake snow soap
sock soda sofa soft soil solar solid song sonic sound soup south space spark spice spike
spin split spoon sport spot spray stack staff stage stamp stand star start state steak
steam steel stem step stick still stone stool storm story stove straw style sugar suit
sun sunny super surf swan sweet swim swing syrup table taco tail talk tank tape task
taste taxi tea teach team tent term test text tide tile time tiny tip toe tone tool top
tour town toy tray tree trip true tuna tune turn twin type unit van vase verb view vote
walk wall wand warm wash wasp wave wax way web week west wide wild wind wing wire wise
wish wolf wood wool word work wrap wren yard yarn year yoga zero zinc zone zoo
""".split()


def new_secret(words=False):
    """Five random words for the watch (typed by hand), 128 bits of hex otherwise."""
    import secrets
    if words:
        return "-".join(secrets.choice(WORDS) for _ in range(TOKEN_WORDS))
    return secrets.token_hex(16)


def normalize_token(value):
    """Capitals, spaces and dashes don't matter: "Maple Orbit" = "maple-orbit"."""
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def write_token(path, words=False):
    ensure_home()
    token = new_secret(words)
    tmp = path + ".tmp"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(token)
    os.replace(tmp, path)
    return token


def read_token(path, create=False):
    try:
        with open(path) as f:
            token = f.read().strip()
        if token:
            return token
    except FileNotFoundError:
        pass
    if not create:
        raise FileNotFoundError(path)
    return write_token(path, words=(path == WATCH_TOKEN_FILE))


class TokenFile:
    """A token that is read again when its file changes, so new-token works live."""

    def __init__(self, path):
        self.path = path
        self.mtime = None
        self.value = read_token(path, create=True)
        self.mtime = os.stat(path).st_mtime_ns

    def get(self):
        try:
            m = os.stat(self.path).st_mtime_ns
            if m != self.mtime:
                self.value, self.mtime = read_token(self.path), m
        except (OSError, FileNotFoundError):
            self.value = None    # removed: nobody gets in until it is back
        return self.value


# --------------------------------------------------------------------- server

def make_server(watch_token, hook_token, port=PORT, store=None, log=True):
    """watch_token and hook_token are callables returning the current token."""
    import hmac
    import select
    import socket
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import threading
    store = store or Store()
    one_at_a_time = threading.Lock()

    def matches(given, token):
        if not token or not given.startswith("Bearer "):
            return False
        return hmac.compare_digest(normalize_token(given[7:]).encode(),
                                   normalize_token(token).encode())

    class Handler(BaseHTTPRequestHandler):
        timeout = 30                  # a slow or stuck client cannot hold a thread
        server_version = APP
        sys_version = ""

        def log_message(self, *args):
            pass

        def reply(self, code, body):
            raw = json_bytes(body)    # plain UTF-8: escaped text can be six times larger
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                pass

        def authorized(self, token):
            if matches(self.headers.get("Authorization", ""), token()):
                return True
            with one_at_a_time:    # many guesses at once still get one a second
                time.sleep(BAD_TOKEN_DELAY)
            self.reply(401, {"error": "bad token"})
            return False

        def connected(self):
            try:
                if select.select([self.connection], [], [], 0)[0]:
                    return self.connection.recv(1, socket.MSG_PEEK) != b""
                return True
            except OSError:
                return False

        def body(self, limit):
            try:
                size = int(self.headers.get("Content-Length", ""))
                if not 0 <= size <= limit:
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError
                return data
            except (ValueError, socket.timeout):
                self.reply(400, {"error": "bad request"})
                return None

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/h/status":
                if self.authorized(hook_token):
                    self.reply(200, store.status())
            elif path not in ("/w/state", "/w/peek"):
                self.reply(404, {"error": "not found"})
            elif self.authorized(watch_token):
                store.watch_seen = time.time()
                self.reply(200, store.snapshot() if path == "/w/state" else store.peek())

        def do_POST(self):
            if self.path == "/w/decide":
                if not self.authorized(watch_token):
                    return
                body = self.body(WATCH_BODY_MAX)
                if body is None:
                    return
                if body.get("decision") not in ("allow", "deny", "stop") or \
                        not isinstance(body.get("id"), str):
                    self.reply(400, {"error": "bad decision"})
                elif store.decide(body["id"], body["decision"]):
                    self.reply(200, {"ok": True})
                else:
                    self.reply(410, {"error": "already answered"})
            elif self.path == "/h/quit":
                if self.authorized(hook_token):
                    self.reply(200, {"ok": True})
                    import threading
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
            elif self.path in ("/h/event", "/h/ask"):
                if not self.authorized(hook_token):
                    return
                body = self.body(HOOK_BODY_MAX)
                if body is None:
                    return
                if self.path == "/h/event":
                    store.event(body)
                    self.reply(200, {})
                    return
                decision = store.ask(body, self.connected)
                if decision and log:
                    print("%s  %s from watch: %s" % (time.strftime("%H:%M:%S"), decision,
                                                    one_line(strict(body.get("tool_name")), 40)),
                          flush=True)
                self.reply(200, {"decision": decision})
            else:
                self.reply(404, {"error": "not found"})

        def do_PUT(self):
            self.reply(405, {"error": "method not allowed"})

        do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    return Server(("127.0.0.1", port), Handler)


def keep_awake_command():
    """A command that keeps this computer from going to sleep by itself until it is
    stopped or the bridge exits, or None if there is none. The screen can still turn
    off, and closing a laptop's lid still puts it to sleep."""
    import shutil
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        return ["caffeinate", "-i", "-w", str(os.getpid())]
    if sys.platform.startswith("linux") and shutil.which("systemd-inhibit"):
        # "read" ends when the bridge exits and its end of the pipe closes.
        return ["systemd-inhibit", "--what=idle", "--who=" + APP,
                "--why=Claude Code is working", "--mode=block", "sh", "-c", "read _"]
    return None


class KeepAwake:
    """Runs keep_awake_command() while Claude Code is busy, so the watch can still
    reach the computer when the user has walked away."""

    def __init__(self, command):
        self.command, self.proc = command, None

    def update(self, busy):
        import subprocess
        running = self.proc is not None and self.proc.poll() is None
        if busy and not running and self.command:
            try:
                self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.command, self.proc = None, None   # can't on this computer: stop trying
        elif not busy and self.proc is not None:
            if running:
                self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdin.close()
            self.proc = None


def keep_awake_loop(store, awake, every=15):
    while True:
        awake.update(store.busy())
        time.sleep(every)


def serve():
    import threading
    watch, hook_tok = TokenFile(WATCH_TOKEN_FILE), TokenFile(HOOK_TOKEN_FILE)
    store = Store()
    try:
        server = make_server(watch.get, hook_tok.get, store=store)
    except OSError as e:
        sys.exit("Can't listen on 127.0.0.1:%d (%s). Is the bridge already running?" % (PORT, e))
    print("%s bridge %s on http://127.0.0.1:%d (Ctrl+C to stop)" % (APP, VERSION, PORT), flush=True)
    if os.environ.get("CODENOD_KEEP_AWAKE") != "0":
        threading.Thread(target=keep_awake_loop, args=(store, KeepAwake(keep_awake_command())),
                         daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ----------------------------------------------------------------------- demo

DEMO_TOKEN = "demo"

DEMO_REQUESTS = [
    ("Bash", {"command": "npm test -- --watch=false"}, "/Users/you/shop"),
    ("Edit", {"file_path": "/Users/you/shop/src/cart.js",
              "old_string": "function total(items) {\n  return items.length;\n}",
              "new_string": "function total(items) {\n  return items.reduce((s, i) => s + i.price, 0);\n}"},
     "/Users/you/shop"),
    ("Bash", {"command": "git push origin main", "dangerouslyDisableSandbox": True}, "/Users/you/shop"),
    ("Write", {"file_path": "/Users/you/shop/data/prices.csv",
               "content": "\n".join("item%d,%d.99" % (i, i) for i in range(300))}, "/Users/you/shop"),
]


def demo(port=8797):
    """Made-up sessions and requests for the simulator and screenshots.

    Uses the fixed token "demo" and controls nothing: answers are only printed.
    """
    import threading
    store = Store()
    now = time.time()
    for sid, cwd, prompt, act in (
            ("demo1", "/Users/you/shop", "Make the cart total use prices", "Thinking"),
            ("demo2", "/Users/you/blog", "Fix the broken links on the about page",
             "Edit: about.md")):
        store.event({"hook_event_name": "UserPromptSubmit", "session_id": sid, "cwd": cwd,
                     "prompt": prompt, "codenod_at": now})
        store.sessions[sid]["act"] = act
        store.sessions[sid]["tools"] = 7
        store.sessions[sid]["started"] = now - 95

    def feed():
        n = 0
        while True:
            tool, data, cwd = DEMO_REQUESTS[n % len(DEMO_REQUESTS)]
            n += 1
            d = store.ask({"tool_name": tool, "tool_input": data, "cwd": cwd,
                           "session_id": "demo1"}, lambda: True, wait=600)
            print("%s  demo answer: %s" % (time.strftime("%H:%M:%S"), d or "none"), flush=True)
            time.sleep(10)

    if not os.environ.get("CODENOD_DEMO_QUIET"):   # set it to show sessions only
        threading.Thread(target=feed, daemon=True).start()
    server = make_server(lambda: DEMO_TOKEN, lambda: None, port=port, store=store, log=False)
    print("%s demo on http://127.0.0.1:%d with token \"%s\". Nothing real is controlled."
          % (APP, port, DEMO_TOKEN), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ----------------------------------------------------------------------- hook

def decision_output(decision):
    if decision == "allow":
        d = {"behavior": "allow"}
    elif decision == "deny":
        d = {"behavior": "deny", "message": "The user denied this from their watch."}
    elif decision == "stop":
        d = {"behavior": "deny", "interrupt": True,
             "message": "The user denied this from their watch and asked you to stop."}
    else:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": d}}


def start_bridge():
    """Start the bridge in the background, once setup has made the tokens."""
    import subprocess
    if os.environ.get("CODENOD_NO_AUTOSTART") or not os.path.exists(WATCH_TOKEN_FILE):
        return False
    ensure_home()
    path = os.path.join(HOME, "bridge.log")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as log:
        os.chmod(path, 0o600)
        subprocess.Popen([sys.executable, SCRIPT, "serve"], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True)
    return True


def port_open(timeout=0.0):
    """True once something listens on the bridge's port (waits up to timeout)."""
    import socket
    end = time.time() + timeout
    while True:
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.5).close()
            return True
        except OSError:
            if time.time() >= end:
                return False
            time.sleep(0.1)


def hook(stdin=None, stdout=None):
    at = time.time()
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        import http.client
        ev = json.load(stdin)
        if not isinstance(ev, dict):
            return
        ev["codenod_at"] = at
        asking = ev.get("hook_event_name") == "PermissionRequest"
        if not asking:
            ev.pop("tool_response", None)   # can be huge and is never shown
        elif ev.get("tool_name") == "Write" and isinstance(ev.get("tool_input"), dict):
            ev["codenod_before"] = file_state(ev["tool_input"].get("file_path", ""),
                                              str(ev.get("cwd") or ""))
        body = json.dumps(ev)
        headers = {"Authorization": "Bearer " + read_token(HOOK_TOKEN_FILE),
                   "Content-Type": "application/json"}
        for attempt in (1, 2):
            try:
                conn = http.client.HTTPConnection("127.0.0.1", PORT,
                                                  timeout=PERMISSION_WAIT + 30 if asking else 2)
                conn.request("POST", "/h/ask" if asking else "/h/event", body, headers)
                res = conn.getresponse()
                break
            except ConnectionRefusedError:
                # Not running: start it (Claude Code starting is the usual moment).
                if attempt == 2 or not start_bridge() or not port_open(3):
                    return
        reply = json.loads(res.read())
        if asking and res.status == 200:
            out = decision_output(reply.get("decision"))
            if out:
                stdout.write(json.dumps(out) + "\n")
                stdout.flush()
    except Exception:
        pass    # no decision: Claude Code shows its normal prompt


# ---------------------------------------------------------------------- setup

def settings_path(args):
    if args:
        return os.path.join(os.path.abspath(os.path.expanduser(args[0])), ".claude",
                            "settings.local.json")
    return os.environ.get("CODENOD_CLAUDE_SETTINGS") or os.path.expanduser("~/.claude/settings.json")


def hook_command():
    import shlex
    script = shlex.quote(SCRIPT)
    # Does nothing if this file is ever moved or deleted.
    return "test -f %s || exit 0; exec %s %s hook" % (script, shlex.quote(sys.executable), script)


def is_ours(h):
    cmd = str(h.get("command", ""))
    return cmd.endswith(" hook") and ("codenod.py" in cmd or "vanta.py" in cmd)


def edit_hooks(path, add, quiet=False):
    import shutil
    settings = {}
    if os.path.exists(path):
        with open(path) as f:
            settings = json.load(f)     # stop here rather than overwrite a broken file
        if not isinstance(settings, dict):
            raise ValueError("%s is not a settings object" % path)
        shutil.copy2(path, path + ".codenod-backup")
    hooks = settings.setdefault("hooks", {})
    for name in list(hooks):
        groups = hooks[name] if isinstance(hooks[name], list) else []
        for group in groups:
            if isinstance(group, dict):
                group["hooks"] = [h for h in group.get("hooks", []) if not is_ours(h)]
        hooks[name] = [g for g in groups if not isinstance(g, dict) or g.get("hooks")]
        if not hooks[name]:
            del hooks[name]
    if add:
        for name in STATUS_EVENTS:
            h = {"type": "command", "command": hook_command(), "timeout": 5}
            if name not in ("SessionEnd", "Interrupt"):
                h["async"] = True
            hooks.setdefault(name, []).append({"hooks": [h]})
        hooks.setdefault("PermissionRequest", []).append({"hooks": [
            {"type": "command", "command": hook_command(), "timeout": PERMISSION_WAIT + 60}]})
    if not hooks:
        del settings["hooks"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".codenod-tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
        f.write("\n")
    if os.path.exists(path):
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    if not quiet:
        print("%s the hooks in %s" % ("Added" if add else "Removed", path))
        if add:
            print("Start a new Claude Code session for them to take effect.")


def hooks_installed(path, current=False):
    """Are CodeNod hooks in this settings file? current: and do they run this copy?"""
    try:
        with open(path) as f:
            hooks = json.load(f).get("hooks", {})
        return any(is_ours(h) and (not current or SCRIPT in str(h.get("command")))
                   for g in hooks.get("PermissionRequest", []) for h in g.get("hooks", []))
    except (OSError, ValueError, AttributeError):
        return False


def plugin_installed():
    """Is the CodeNod plugin installed in Claude Code and not turned off?
    status and setup run from a terminal know nothing of the plugin otherwise."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(config, "plugins", "installed_plugins.json")) as f:
            names = [k for k in json.load(f).get("plugins", {}) if k.startswith("codenod@")]
    except (OSError, ValueError, AttributeError):
        return False
    try:
        with open(settings_path([])) as f:
            enabled = json.load(f).get("enabledPlugins", {})
        enabled = enabled if isinstance(enabled, dict) else {}
    except (OSError, ValueError, AttributeError):
        enabled = {}
    return any(enabled.get(name) is not False for name in names)


TAILSCALE_APPS = ("/Applications/Tailscale.app/Contents/MacOS/Tailscale",)


def tailscale_exe():
    import shutil
    return shutil.which("tailscale") or next((p for p in TAILSCALE_APPS if os.path.exists(p)), None)


def tailscale(*args, timeout=10):
    """Run the Tailscale CLI. Returns (exit code, output) or None if it isn't installed."""
    import subprocess
    exe = tailscale_exe()
    if not exe:
        return None
    try:
        out = subprocess.run([exe] + list(args), capture_output=True, timeout=timeout, text=True)
        return out.returncode, (out.stdout or "") + (out.stderr or "")
    except subprocess.TimeoutExpired as e:
        # It may be waiting for the user, such as an OK in the browser: keep what it said.
        said = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")
                       for x in (e.stdout, e.stderr))
        return 1, said or "it didn't finish in %d seconds" % timeout
    except Exception as e:
        return 1, str(e)


def approval_link(text):
    """The link Tailscale prints when something needs the user's OK in the browser."""
    m = re.search(r"https://login\.tailscale\.com/\S+", text or "")
    return m.group(0).rstrip(".,)") if m else None


def tailscale_json(*args):
    got = tailscale(*args, "--json")
    if not got:
        return None
    try:
        return json.loads(got[1][got[1].index("{"):])
    except ValueError:
        return {}


def tailscale_address(st=None):
    """The https address of this computer on Tailscale, if it can be found."""
    st = st if st is not None else tailscale_json("status")
    try:
        name = st["Self"]["DNSName"].rstrip(".")
        return "https://" + name if name else None
    except (TypeError, KeyError, AttributeError):
        return None


def serves_bridge(serve):
    """Is "tailscale serve" sending this computer's https address to the bridge?"""
    text = json.dumps(serve or {})
    return ("127.0.0.1:%d" % PORT) in text or ("localhost:%d" % PORT) in text


def other_shared(serve):
    """What "tailscale serve" already sends this computer's https address to, if
    that isn't the bridge. Running "tailscale serve" for CodeNod would replace it."""
    web = (serve or {}).get("Web") if isinstance(serve, dict) else None
    for host, site in (web or {}).items():
        handler = ((site or {}).get("Handlers") or {}).get("/") if str(host).endswith(":443") else None
        if handler and not serves_bridge(handler):
            return one_line(handler.get("Proxy") or handler.get("Path") or "something else", 60)
    return None


def funnel_on(serve):
    return any((serve or {}).get("AllowFunnel", {}).values()) if isinstance(serve, dict) else False


def phone_on_tailscale(st):
    peers = (st or {}).get("Peer") or {}
    return any(str(p.get("OS", "")).lower() in ("ios", "android") for p in peers.values()
               if isinstance(p, dict))


def is_bridge_reply(reply):
    """Is this raw HTTP reply the bridge turning away a request without pairing words?"""
    head, _, rest = bytes(reply).partition(b"\r\n")
    return head.split()[1:2] == [b"401"] and b"\r\nserver: " + APP.lower().encode() in \
        b"\r\n" + rest.lower()


def address_answers(st, timeout):
    """(True, "") if the bridge answers at this computer's Tailscale https address,
    else (False, why). The first visit also makes Tailscale get the HTTPS certificate,
    which can take a while, so the watch's first try doesn't time out waiting for it.

    It connects to this computer's own Tailscale IP, so it works whatever DNS this
    computer uses. It doesn't check the certificate: the phone does that."""
    import socket
    import ssl
    try:
        name = st["Self"]["DNSName"].rstrip(".")
        ip = next(a for a in st["Self"]["TailscaleIPs"] if "." in a)
    except (TypeError, KeyError, AttributeError, StopIteration):
        return False, "this computer's Tailscale address is unknown"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    reply = b""
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=name) as tls:
                tls.sendall(("GET /w/peek HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n"
                             % name).encode())
                while len(reply) < 4096:
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    reply += chunk
    except (OSError, ssl.SSLError) as e:
        return False, one_line(str(e) or type(e).__name__, 80)
    if is_bridge_reply(reply):
        return True, ""
    return False, one_line(reply.split(b"\r\n", 1)[0].decode("latin-1"), 80) or "no answer"


def grouped(token):
    """Old hex tokens: 1a2b-3c4d-... The watch removes the dashes again."""
    return "-".join(token[i:i + 4] for i in range(0, len(token), 4))


def shown_token():
    token = read_token(WATCH_TOKEN_FILE, create=True)
    return token if "-" in token else grouped(token)


PAIR_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>CodeNod pairing</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body {{ font: 18px/1.5 -apple-system, system-ui, sans-serif; max-width: 40em; margin: 3em auto;
        padding: 0 1em; color: #111; }}
 .v {{ font: 600 26px/1.4 ui-monospace, Menlo, monospace; background: #f3f3f3; padding: .4em .6em;
       border-radius: 8px; overflow-wrap: anywhere; }}
 small {{ color: #555; }}
</style></head><body>
<h1>Pair your watch with CodeNod</h1>
<p>On your phone, open <b>Garmin Connect</b>, tap your watch, then
<b>Activities &amp; Apps</b> (or <b>Connect IQ Apps</b>) &rarr; <b>CodeNod</b> &rarr; <b>Settings</b>.
Enter:</p>
<p>Bridge address</p><p class="v">{address}</p>
<p>Pairing words</p><p class="v">{token}</p>
<p><small>Capitals, spaces and dashes in the words don't matter. Then open CodeNod on your watch
and run <b>/codenod:status</b> in Claude Code to check.</small></p>
<p><small>Keep the words private and close this page when you're done. To replace them, run
<b>/codenod:new-token</b>. This page was made on your computer; nothing was sent anywhere.</small></p>
</body></html>
"""


def open_pair_page(address, token):
    """Show the pairing details in a browser on this computer, not in the chat."""
    import html
    import subprocess
    ensure_home()
    path = os.path.join(HOME, "pair.html")
    page = PAIR_PAGE.format(address=html.escape(address), token=html.escape(token))
    tmp = path + ".tmp"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(page)
    os.replace(tmp, path)
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.run([opener, path], capture_output=True, timeout=10, check=True)
        return True
    except Exception:
        return False


def pair(page=False, st=None):
    address = tailscale_address(st) or "(not ready: run setup to set up Tailscale first)"
    token = shown_token()
    if page:
        if open_pair_page(address, token):
            print("Opened your bridge address and pairing words in a page on this computer.\n"
                  "They are not shown here, so they stay out of the chat.")
        else:
            print("Couldn't open a browser. Run this in a terminal to see them:\n  %s %s pair"
                  % (sys.executable, SCRIPT))
        return
    print("""Enter these in %s's settings in the Garmin Connect app on your phone
(your watch > Activities & Apps > CodeNod > Settings):

  Bridge address   %s
  Pairing words    %s

Capitals, spaces and dashes in the words don't matter. Keep them private: with
them, someone who can reach your bridge can answer Claude Code's requests on
this computer. "new-token" replaces them.""" % (APP, address, token))


def new_token(page=False):
    write_token(WATCH_TOKEN_FILE, words=True)
    print("Made new pairing words. The old ones no longer work; enter the new ones on your phone.\n")
    pair(page)


def bridge_info():
    """The running bridge's /h/status, or None if it isn't running (or isn't ours)."""
    import http.client
    try:
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
        conn.request("GET", "/h/status", headers={
            "Authorization": "Bearer " + read_token(HOOK_TOKEN_FILE)})
        res = conn.getresponse()
        return json.loads(res.read()) if res.status == 200 else None
    except Exception:
        return None


def stop_bridge():
    import http.client
    try:
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
        conn.request("POST", "/h/quit", "{}", {
            "Authorization": "Bearer " + read_token(HOOK_TOKEN_FILE),
            "Content-Type": "application/json"})
        conn.getresponse().read()
    except Exception:
        pass
    end = time.time() + 5
    while port_open() and time.time() < end:
        time.sleep(0.1)


class Checklist:
    def __init__(self):
        self.rows, self.next = [], None

    def ok(self, text):
        self.rows.append(("ok", text))

    def todo(self, text, next_step, mark="--"):
        self.rows.append((mark, text))
        self.next = self.next or next_step

    def show(self):
        print("%s %s\n" % (APP, VERSION))
        for mark, text in self.rows:
            print("  %s  %s" % (mark, text))
        print("\nNext: " + (self.next or "Nothing. Open CodeNod on your watch, and start a new "
                                         "Claude Code session if one was already open."))


def check(fix, plugin):
    """Setup (fix=True) or status (fix=False). Never prints the token."""
    c = Checklist()
    again = "/codenod:setup" if plugin else "setup"
    c.ok("Python %d.%d" % sys.version_info[:2])

    if fix:
        read_token(HOOK_TOKEN_FILE, create=True)
        read_token(WATCH_TOKEN_FILE, create=True)
    if os.path.exists(WATCH_TOKEN_FILE) and os.path.exists(HOOK_TOKEN_FILE):
        c.ok("Tokens made, readable only by you (%s)" % HOME)
    else:
        c.todo("Tokens not made yet", "Run %s." % again)

    glob = settings_path([])
    if plugin or plugin_installed():
        if hooks_installed(glob):
            if fix:
                edit_hooks(glob, False, quiet=True)
                c.ok("Removed the old CodeNod hooks from %s (the plugin has its own)" % glob)
            else:
                c.todo("Old CodeNod hooks in %s would answer twice" % glob,
                       "Run /codenod:setup to remove them.")
        c.ok("Claude Code hooks: from the CodeNod plugin")
    elif hooks_installed(glob, current=True) or \
            hooks_installed(settings_path([os.getcwd()]), current=True):
        c.ok("Claude Code hooks installed")
    elif fix:
        edit_hooks(glob, True, quiet=True)
        c.ok("Added the Claude Code hooks to %s (start a new session to use them)" % glob)
    else:
        c.todo("Claude Code hooks not installed", "Run %s." % again)

    info = bridge_info()
    if info and info.get("version") != VERSION and fix:
        stop_bridge()
        info = None
    if not info and fix and start_bridge() and port_open(5):
        time.sleep(0.3)
        info = bridge_info()
        if info:
            c.ok("Started the bridge on 127.0.0.1:%d (it also starts with Claude Code)" % PORT)
    elif info:
        c.ok("Bridge %s running on 127.0.0.1:%d" % (info.get("version"), PORT))
    if not info:
        if port_open():
            c.todo("Something else is using port %d" % PORT,
                   "Free port %d, or set CODENOD_PORT to another port." % PORT, "!!")
        else:
            c.todo("Bridge not running", "Run %s, or start a Claude Code session." % again)

    seen = info.get("watch_seen") if info else None
    served = False
    st = tailscale_json("status")
    if st is None:
        c.todo("Tailscale isn't installed",
               "Install Tailscale on this computer and your phone from "
               "https://tailscale.com/download, sign in to the same account on both, "
               "then run %s again." % again)
    elif st.get("BackendState") != "Running":
        c.todo("Tailscale isn't connected on this computer",
               "Open Tailscale on this computer, sign in and connect, then run %s again." % again)
    elif not st.get("CertDomains"):
        c.todo("HTTPS certificates are off in Tailscale",
               "Turn on MagicDNS and HTTPS Certificates at https://login.tailscale.com/admin/dns, "
               "then run %s again." % again)
    else:
        c.ok("Tailscale connected, with HTTPS certificates")
        serve = tailscale_json("serve", "status")
        other = other_shared(serve)
        if other and not serves_bridge(serve):
            c.todo("Tailscale already shares %s at %s" % (other, tailscale_address(st)),
                   "CodeNod needs that address. See what is shared: tailscale serve status. If you "
                   "don't need it any more, run: tailscale serve reset   then run %s again." % again, "!!")
        elif not serves_bridge(serve) and fix and info:
            # Only once the bridge answers: never share another program on this port.
            # On a new Tailscale account this waits for an OK in the browser, so don't wait long.
            got = tailscale("serve", "--bg", str(PORT), timeout=SERVE_WAIT)
            serve = tailscale_json("serve", "status")
            if not serves_bridge(serve):
                said = got[1] if got else ""
                link = approval_link(said)
                if link:
                    c.todo("Tailscale needs your OK to share this computer's address with your devices",
                           "Open %s in your browser, click Enable (or Approve), then run %s again."
                           % (link, again))
                else:
                    c.todo("Couldn't run \"tailscale serve\": %s" % one_line(said, 160),
                           "Run: tailscale serve --bg %d   then run %s again." % (PORT, again))
        if serves_bridge(serve) and not info and port_open():
            c.todo("Tailscale shares port %d, but CodeNod isn't what is running there" % PORT,
                   "Stop sharing it now: tailscale serve reset   then free port %d and run %s again."
                   % (PORT, again), "!!")
        elif serves_bridge(serve):
            served = True
            c.ok("Tailscale serves %s to the bridge (only devices on your Tailscale network "
                 "can reach it, and only with the pairing words)" % tailscale_address(st))
            # A watch that checked in lately already proves the address works.
            if info and (seen is None or seen >= 120):
                answers, why = address_answers(st, HTTPS_WAIT_SETUP if fix else HTTPS_WAIT)
                if answers:
                    c.ok("%s answers over HTTPS" % tailscale_address(st))
                else:
                    c.todo("%s doesn't answer over HTTPS from this computer (%s)"
                           % (tailscale_address(st), why),
                           "Wait a minute (Tailscale may still be getting the HTTPS certificate), then "
                           "run %s again. If it keeps failing, quit Tailscale on this computer, open "
                           "it again and run %s." % (again, again))
        elif not fix and not other:
            c.todo("Tailscale doesn't serve the bridge yet", "Run %s." % again)
        if funnel_on(serve):
            c.todo("Tailscale Funnel is ON: your bridge can be reached from the internet",
                   "Turn it off now: tailscale funnel reset   then run %s again." % again, "!!")
        if phone_on_tailscale(st):
            c.ok("Your phone is on Tailscale")
        else:
            c.todo("No phone found on your Tailscale",
                   "Install Tailscale on your phone, sign in with the same account and "
                   "connect it, then run %s again." % again)

    if seen is not None and seen < 120:
        c.ok("Watch connected (checked in %d seconds ago)" % seen)
    elif seen is not None:
        c.ok("Watch was connected %d minutes ago (open CodeNod to connect again)" % (seen // 60))
    else:
        where = "the page that opened" if plugin else "below"
        c.todo("Watch hasn't connected yet",
               "On your phone, open Garmin Connect > your watch > Activities & Apps > CodeNod > "
               "Settings, enter the bridge address and pairing words from %s, then open CodeNod on "
               "the watch and run %s." % (where, "/codenod:status" if plugin else "status"))
    c.show()
    if fix and seen is None and served:    # only once Tailscale shares the address
        print()
        pair(page=plugin, st=st)


def status(plugin=False):
    check(False, plugin)


def setup(plugin=False):
    check(True, plugin)


LAUNCH_LABEL = "com.codenod.bridge"


def launch_agent_path():
    return os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LAUNCH_LABEL)


def launch_agent_plist():
    import plistlib
    return plistlib.dumps({
        "Label": LAUNCH_LABEL,
        "ProgramArguments": [sys.executable, SCRIPT, "serve"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": os.path.join(HOME, "bridge.log"),
        "StandardErrorPath": os.path.join(HOME, "bridge.log"),
        "EnvironmentVariables": {"CODENOD_PORT": str(PORT), "CODENOD_HOME": HOME},
    })


def systemd_unit_path():
    return os.path.expanduser("~/.config/systemd/user/codenod.service")


def systemd_unit():
    import shlex
    return """[Unit]
Description=%s bridge for Claude Code

[Service]
ExecStart=%s %s serve
Environment=CODENOD_PORT=%d
Environment=CODENOD_HOME=%s
Restart=on-failure

[Install]
WantedBy=default.target
""" % (APP, shlex.quote(sys.executable), shlex.quote(SCRIPT), PORT, HOME)


def autostart(args):
    import subprocess
    on = (args[:1] or [""])[0]
    if on not in ("on", "off"):
        sys.exit("Use: codenod.py autostart on|off")
    ensure_home()
    if sys.platform == "darwin":
        path, uid = launch_agent_path(), str(os.getuid())
        subprocess.run(["launchctl", "bootout", "gui/%s/%s" % (uid, LAUNCH_LABEL)],
                       capture_output=True)
        if on == "on":
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(launch_agent_plist())
            subprocess.run(["launchctl", "bootstrap", "gui/" + uid, path], check=True)
            print("The bridge now starts when you log in. Log: %s" % os.path.join(HOME, "bridge.log"))
        else:
            if os.path.exists(path):
                os.unlink(path)
            print("The bridge no longer starts at login.")
    elif sys.platform.startswith("linux"):
        path = systemd_unit_path()
        if on == "on":
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(systemd_unit())
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
            subprocess.run(["systemctl", "--user", "enable", "--now", "codenod"], check=True)
            print("The bridge now starts when you log in.")
        else:
            subprocess.run(["systemctl", "--user", "disable", "--now", "codenod"])
            if os.path.exists(path):
                os.unlink(path)
            print("The bridge no longer starts at login.")
    else:
        sys.exit("autostart works on macOS and Linux only.")


WINDOWS_MESSAGE = ("CodeNod works with Claude Code on macOS and Linux. Windows isn't supported yet, so\n"
                   "CodeNod does nothing here and Claude Code asks you on this computer as usual.")


def main():
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if sys.platform == "win32":
        # Not supported yet: hooks make no decision and print nothing.
        if cmd != "hook":
            print(WINDOWS_MESSAGE)
        return
    if cmd == "hook":
        hook()
    elif cmd == "serve":
        serve()
    elif cmd == "demo":
        # Its own port, so it never ends up behind "tailscale serve" by mistake.
        demo(int(os.environ.get("CODENOD_PORT", "8797")))
    elif cmd == "setup":
        setup("--plugin" in args)
    elif cmd == "pair":
        pair(page="--plugin" in args)
    elif cmd == "status":
        status("--plugin" in args)
    elif cmd == "new-token":
        new_token(page="--plugin" in args)
    elif cmd == "autostart":
        autostart(args)
    elif cmd == "stop":
        was = port_open()
        stop_bridge()
        print("The bridge is still running." if port_open()
              else ("Stopped the bridge." if was else "The bridge was not running."))
    elif cmd in ("install", "uninstall"):
        edit_hooks(settings_path(args), cmd == "install")
    elif cmd in ("--version", "version"):
        print(VERSION)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
