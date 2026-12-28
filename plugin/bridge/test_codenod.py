"""Tests for the CodeNod bridge.  Run:  python3 -m unittest discover bridge"""
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="codenod-test-")
os.environ["CODENOD_HOME"] = os.path.join(TMP, "home")
os.environ["CODENOD_PORT"] = "8798"
import codenod  # noqa: E402

codenod.BAD_TOKEN_DELAY = 0.01


def load(path):
    with open(path) as f:
        return f.read()


def tearDownModule():
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)


class Text(unittest.TestCase):
    def test_strict_escapes_everything_but_ascii(self):
        # Cyrillic a, zero-width space, right-to-left override, emoji
        self.assertEqual(codenod.strict("p\u0430y\u200b\u202ex\U0001F600"),
                         "p\\u0430y\\u200b\\u202ex\\U0001f600")
        self.assertEqual(codenod.strict("a\r\nb\tc\rd"), "a\nb  c\\rd")

    def test_clean_keeps_letters(self):
        self.assertEqual(codenod.clean("Hyv\u00e4\u200b"), "Hyv\u00e4\\u200b")

    def test_strip_context(self):
        self.assertEqual(codenod.strip_context(
            "<ide_selection>x</ide_selection>fix <system-reminder>y\nz</system-reminder>it"),
            "fix it")


class Detail(unittest.TestCase):
    def test_bash(self):
        title, lines = codenod.describe("Bash", {"command": "rm -rf build\nls",
                                                 "dangerouslyDisableSandbox": True}, "/p")
        self.assertEqual(title, "Run command")
        self.assertEqual(lines, ["!Runs outside the sandbox", " rm -rf build", " ls"])

    def test_edit_is_a_diff(self):
        title, lines = codenod.describe("Edit", {
            "file_path": "/p/a.txt", "old_string": "one\ntwo\nthree", "new_string": "one\n2\nthree"},
            "/p")
        self.assertEqual(title, "Edit file")
        self.assertEqual(lines, ["@a.txt", " one", "-two", "+2", " three"])

    def test_edit_outside_project_is_flagged(self):
        _, lines = codenod.describe("Edit", {"file_path": "/home/u/.zshrc",
                                             "old_string": "", "new_string": "x"}, "/p")
        self.assertEqual(lines[0], "!Outside this project:")

    def test_outside(self):
        self.assertFalse(codenod.outside("/p/a/b.txt", "/p"))
        self.assertFalse(codenod.outside("a/b.txt", "/p"))
        self.assertTrue(codenod.outside("/p/../etc/passwd", "/p"))
        self.assertTrue(codenod.outside("../x", "/p"))
        self.assertTrue(codenod.outside("/px/a", "/p"))
        self.assertTrue(codenod.outside("/etc/hosts", "/p/"))

    def test_write_new_and_existing(self):
        d = tempfile.mkdtemp(dir=TMP)
        title, lines = codenod.describe("Write", {"file_path": "new.txt", "content": "hi"}, d)
        self.assertEqual((title, lines), ("Create file", ["@new.txt", "+hi"]))
        with open(os.path.join(d, "old.txt"), "w") as f:
            f.write("a\nb\n")
        title, lines = codenod.describe("Write", {"file_path": os.path.join(d, "old.txt"),
                                                  "content": "a\nc\n"}, d)
        self.assertEqual(title, "Replace file")
        self.assertIn("-b", lines)
        self.assertIn("+c", lines)

    def test_write_uses_what_the_hook_read(self):
        title, lines = codenod.describe("Write", {"file_path": "/nowhere/x", "content": "b"}, "/p",
                                        {"exists": True, "text": "a"})
        self.assertEqual((title, lines[-2:]), ("Replace file", ["-a", "+b"]))
        title, lines = codenod.describe("Write", {"file_path": "/nowhere/x", "content": "b"}, "/p",
                                        {"exists": True, "text": None})
        self.assertEqual(title, "Replace file")
        self.assertTrue(any(l.startswith("!") for l in lines))

    def test_mcp_and_unknown(self):
        title, lines = codenod.describe("mcp__mail__send", {"to": "x"}, "/p")
        self.assertEqual(title, "send")
        self.assertEqual(lines[0], "@From: mail")

    def test_every_line_is_marked(self):
        for tool, data in (("Bash", {"command": "a\n\nb"}),
                           ("Edit", {"file_path": "f", "old_string": "x\ny", "new_string": "x\nz"}),
                           ("NotebookEdit", {"notebook_path": "n", "new_source": "q\nr"}),
                           ("Other", {"k": "v\u0430"})):
            _, lines = codenod.describe(tool, data, "/p")
            for line in "\n".join(lines).split("\n"):
                self.assertIn(line[:1], "+-@! ", (tool, line))
                self.assertTrue(all(" " <= c <= "~" for c in line), (tool, line))

    def test_fit(self):
        text, cut = codenod.fit_detail(["x" * 10], 4)
        self.assertEqual((text, cut), ("xxxx", 6))


class SelfApproval(unittest.TestCase):
    def test_reading_the_pairing_words_is_flagged(self):
        for tool, data in (("Bash", {"command": "cat ~/.codenod/watch_token"}),
                           ("Read", {"file_path": os.path.join(codenod.HOME, "hook_token")}),
                           ("Bash", {"command": "curl -X POST http://127.0.0.1:%d/w/decide" % codenod.PORT})):
            _, lines = codenod.describe(tool, data, "/p")
            self.assertTrue(lines[0].startswith("!Touches CodeNod itself"), (tool, data))

    def test_ordinary_requests_are_not_flagged(self):
        _, lines = codenod.describe("Bash", {"command": "npm test"}, "/p")
        self.assertEqual(lines, [" npm test"])


class StateSize(unittest.TestCase):
    def test_state_fits_small_watches(self):
        st = codenod.Store()
        for n in range(5):
            st.event({"hook_event_name": "UserPromptSubmit", "session_id": "s%d" % n,
                      "cwd": "/p%d" % n, "prompt": "\u00e4\u4e2d" * 200})
            st.event({"hook_event_name": "Stop", "session_id": "s%d" % n,
                      "last_assistant_message": "\u4e2d\u6587" * 300})
        st.pending["r"] = {"sid": "s0", "agent": None, "tool": "Bash", "input": {},
                           "title": "Run command", "name": "p0", "detail": " " + "\\" * 1999,
                           "cut": 5, "decision": None}
        snap = st.snapshot()
        self.assertLessEqual(len(codenod.json_bytes(snap)), codenod.STATE_MAX)
        self.assertEqual(snap["req"]["detail"], " " + "\\" * 1999)   # never cut here
        self.assertGreaterEqual(len(snap["sessions"]), 1)

    def test_small_state_is_untouched(self):
        st = codenod.Store()
        st.event({"hook_event_name": "UserPromptSubmit", "session_id": "a", "cwd": "/p",
                   "prompt": "Fix the cart"})
        self.assertEqual(st.snapshot()["sessions"][0]["prompt"], "Fix the cart")


class StoreFlow(unittest.TestCase):
    def ev(self, name, **kw):
        kw.update(hook_event_name=name, session_id="s1", cwd="/x/proj")
        return kw

    def test_status(self):
        st = codenod.Store()
        st.event(self.ev("UserPromptSubmit", prompt="<ide_x>a</ide_x>do it"))
        st.event(self.ev("PreToolUse", tool_name="Read", tool_input={"file_path": "/x/a.py"}))
        snap = st.snapshot()
        s = snap["sessions"][0]
        self.assertEqual((s["name"], s["state"], s["prompt"], s["act"], s["tools"]),
                         ("proj", "working", "do it", "Read: a.py", 1))
        self.assertEqual(snap["api"], codenod.API)
        st.event(self.ev("Stop", last_assistant_message="All done"))
        self.assertEqual(st.snapshot()["sessions"][0]["state"], "done")
        st.event(self.ev("SessionEnd"))
        self.assertEqual(st.snapshot()["sessions"], [])

    def ask_in_thread(self, st, connected=lambda: True, **kw):
        out = {}
        ev = self.ev("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"}, **kw)
        t = threading.Thread(target=lambda: out.setdefault("d", st.ask(ev, connected, wait=5)))
        t.start()
        for _ in range(100):
            if st.snapshot()["req"]:
                break
            time.sleep(0.01)
        return t, out

    def test_watch_decides(self):
        st = codenod.Store()
        t, out = self.ask_in_thread(st)
        req = st.snapshot()["req"]
        self.assertEqual((req["title"], req["detail"]), ("Run command", " ls"))
        self.assertEqual(st.peek()["n"], 1)
        self.assertTrue(st.decide(req["id"], "allow"))
        t.join()
        self.assertEqual(out["d"], "allow")
        self.assertTrue(st.decide(req["id"], "allow"))      # a retry is fine
        self.assertFalse(st.decide(req["id"], "deny"))      # a change is not
        self.assertIsNone(st.snapshot()["req"])

    def test_unknown_id(self):
        self.assertFalse(codenod.Store().decide("nope", "allow"))

    def test_answered_on_computer(self):
        st = codenod.Store()
        t, out = self.ask_in_thread(st)
        st.event(self.ev("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}))
        t.join()
        self.assertIsNone(out["d"])

    def test_hook_gone(self):
        st = codenod.Store()
        t, out = self.ask_in_thread(st, connected=lambda: False)
        t.join()
        self.assertIsNone(out["d"])
        self.assertIsNone(st.snapshot()["req"])

    def test_timeout_is_no_decision(self):
        st = codenod.Store()
        ev = self.ev("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})
        self.assertIsNone(st.ask(ev, lambda: True, wait=0.2))

    def test_questions_stay_on_computer(self):
        st = codenod.Store()
        ev = self.ev("PermissionRequest", tool_name="AskUserQuestion", tool_input={})
        self.assertIsNone(st.ask(ev, lambda: True, wait=1))
        self.assertEqual(st.snapshot()["sessions"][0]["state"], "needs_mac")

    def test_pending_is_capped(self):
        st = codenod.Store()
        for i in range(codenod.MAX_PENDING):
            st.pending[str(i)] = {"sid": "s", "decision": None}
        ev = self.ev("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})
        self.assertIsNone(st.ask(ev, lambda: True, wait=1))


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = codenod.Store()
        cls.server = codenod.make_server(lambda: "w" * 32, lambda: "h" * 32, port=0,
                                         store=cls.store, log=False)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, token=None, body=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Authorization": "Bearer " + token} if token else {}
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        conn.request(method, path, data, headers)
        res = conn.getresponse()
        try:
            return res.status, json.loads(res.read() or b"null")
        finally:
            conn.close()

    def test_tokens_are_separate(self):
        self.assertEqual(self.call("GET", "/w/state")[0], 401)
        self.assertEqual(self.call("GET", "/w/state", "h" * 32)[0], 401)
        self.assertEqual(self.call("GET", "/w/state", "w" * 32)[0], 200)
        self.assertEqual(self.call("POST", "/h/event", "w" * 32, {"hook_event_name": "Stop"})[0], 401)
        self.assertEqual(self.call("POST", "/h/event", "h" * 32, {"hook_event_name": "Stop"})[0], 200)

    def test_wrong_length_token(self):
        self.assertEqual(self.call("GET", "/w/state", "w")[0], 401)

    def test_bad_requests(self):
        w = "w" * 32
        self.assertEqual(self.call("POST", "/w/decide", w, raw="not json")[0], 400)
        self.assertEqual(self.call("POST", "/w/decide", w, raw="[1]")[0], 400)
        self.assertEqual(self.call("POST", "/w/decide", w, {"id": "x", "decision": "maybe"})[0], 400)
        self.assertEqual(self.call("POST", "/w/decide", w, {"id": 5, "decision": "allow"})[0], 400)
        self.assertEqual(self.call("POST", "/w/decide", w, raw="x" * 5000)[0], 400)
        self.assertEqual(self.call("POST", "/w/decide", w, {"id": "x", "decision": "allow"})[0], 410)
        self.assertEqual(self.call("GET", "/nope", w)[0], 404)
        self.assertEqual(self.call("DELETE", "/w/state", w)[0], 405)

    def test_peek(self):
        code, body = self.call("GET", "/w/peek", "w" * 32)
        self.assertEqual((code, body["api"]), (200, codenod.API))


class Hooks(unittest.TestCase):
    def test_install_keeps_other_hooks_and_cleans_old(self):
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "settings.json")
        theirs = {"type": "command", "command": "echo mine"}
        old = {"type": "command", "command": "test -f /a/vanta.py || exit 0; exec py /a/vanta.py hook"}
        with open(path, "w") as f:
            json.dump({"model": "x", "hooks": {"Stop": [{"hooks": [theirs, old]}]}}, f)
        os.chmod(path, 0o600)
        codenod.edit_hooks(path, True, quiet=True)
        s = json.loads(load(path))
        self.assertEqual(s["model"], "x")
        self.assertIn(theirs, s["hooks"]["Stop"][0]["hooks"])
        self.assertNotIn(old, s["hooks"]["Stop"][0]["hooks"])
        self.assertTrue(codenod.hooks_installed(path))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        codenod.edit_hooks(path, False, quiet=True)
        s = json.loads(load(path))
        self.assertEqual(s["hooks"], {"Stop": [{"hooks": [theirs]}]})
        self.assertFalse(codenod.hooks_installed(path))

    def test_broken_settings_are_left_alone(self):
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "settings.json")
        with open(path, "w") as f:
            f.write("{broken")
        with self.assertRaises(ValueError):
            codenod.edit_hooks(path, True, quiet=True)
        self.assertEqual(load(path), "{broken")

    def test_decision_output(self):
        self.assertEqual(codenod.decision_output("allow")["hookSpecificOutput"]["decision"],
                         {"behavior": "allow"})
        self.assertTrue(codenod.decision_output("stop")["hookSpecificOutput"]["decision"]["interrupt"])
        self.assertIsNone(codenod.decision_output(None))
        self.assertIsNone(codenod.decision_output("yes"))

    def test_hook_is_silent_without_bridge(self):
        out = io.StringIO()
        codenod.hook(io.StringIO(json.dumps({"hook_event_name": "PermissionRequest"})), out)
        self.assertEqual(out.getvalue(), "")
        codenod.hook(io.StringIO("garbage"), out)
        self.assertEqual(out.getvalue(), "")


class Tokens(unittest.TestCase):
    def test_token_file(self):
        path = os.path.join(codenod.HOME, "t_test")
        tf = codenod.TokenFile(path)
        first = tf.get()
        self.assertEqual(len(first), 32)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(codenod.HOME).st_mode & 0o777, 0o700)
        time.sleep(0.01)
        second = codenod.write_token(path)
        self.assertEqual(tf.get(), second)
        os.unlink(path)
        self.assertIsNone(tf.get())

    def test_grouped(self):
        self.assertEqual(codenod.grouped("1a2b3c4d5e"), "1a2b-3c4d-5e")

    def test_launch_files(self):
        import plistlib
        p = plistlib.loads(codenod.launch_agent_plist())
        self.assertEqual(p["ProgramArguments"][1:], [codenod.SCRIPT, "serve"])
        self.assertIn("ExecStart=", codenod.systemd_unit())


if __name__ == "__main__":
    unittest.main()


class WordTokens(unittest.TestCase):
    def test_word_list(self):
        self.assertEqual(len(codenod.WORDS), 1024)
        self.assertEqual(len(set(codenod.WORDS)), 1024)
        self.assertTrue(all(w.isalpha() and w.islower() and 3 <= len(w) <= 5 for w in codenod.WORDS))

    def test_new_watch_token_is_five_words(self):
        t = codenod.new_secret(words=True).split("-")
        self.assertEqual(len(t), 5)
        self.assertTrue(all(w in codenod.WORDS for w in t))
        self.assertEqual(len(codenod.new_secret()), 32)

    def test_normalize(self):
        self.assertEqual(codenod.normalize_token(" Maple Orbit-TIGER\n"), "mapleorbittiger")
        self.assertEqual(codenod.normalize_token("1a2b-3c4d"), "1a2b3c4d")


class Login(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = codenod.Store()
        cls.server = codenod.make_server(lambda: "maple-orbit-tiger-lunar-fence", lambda: "h" * 32,
                                         port=0, store=cls.store, log=False)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path, auth):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path, headers={"Authorization": auth})
            res = conn.getresponse()
            return res.status, json.loads(res.read())
        finally:
            conn.close()

    def test_words_typed_any_way(self):
        for typed in ("maple-orbit-tiger-lunar-fence", "Maple Orbit Tiger Lunar Fence",
                      "mapleorbittigerlunarfence"):
            self.assertEqual(self.get("/w/peek", "Bearer " + typed)[0], 200, typed)
        self.assertEqual(self.get("/w/peek", "Bearer maple-orbit-tiger-lunar")[0], 401)
        self.assertEqual(self.get("/w/peek", "maple-orbit-tiger-lunar-fence")[0], 401)

    def test_status_needs_hook_token_and_tracks_watch(self):
        self.assertEqual(self.get("/h/status", "Bearer maple-orbit-tiger-lunar-fence")[0], 401)
        self.store.watch_seen = None
        self.assertIsNone(self.get("/h/status", "Bearer " + "h" * 32)[1]["watch_seen"])
        self.get("/w/state", "Bearer maple-orbit-tiger-lunar-fence")
        info = self.get("/h/status", "Bearer " + "h" * 32)[1]
        self.assertEqual((info["watch_seen"], info["version"]), (0, codenod.VERSION))

    def test_wrong_guesses_wait_their_turn(self):
        old, codenod.BAD_TOKEN_DELAY = codenod.BAD_TOKEN_DELAY, 0.3
        try:
            start = time.time()
            ts = [threading.Thread(target=self.get, args=("/w/peek", "Bearer nope")) for _ in range(4)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertGreaterEqual(time.time() - start, 1.15)   # 4 x 0.3 s, not 0.3 s
        finally:
            codenod.BAD_TOKEN_DELAY = old


class Lifecycle(unittest.TestCase):
    """The hook starts the bridge; setup can stop and restart it."""

    def setUp(self):
        codenod.read_token(codenod.HOOK_TOKEN_FILE, create=True)
        codenod.read_token(codenod.WATCH_TOKEN_FILE, create=True)

    def tearDown(self):
        codenod.stop_bridge()

    def test_hook_starts_bridge_then_quit_stops_it(self):
        self.assertFalse(codenod.port_open())
        codenod.hook(io.StringIO(json.dumps({"hook_event_name": "SessionStart",
                                             "session_id": "s", "cwd": "/x/p"})), io.StringIO())
        info = codenod.bridge_info()
        self.assertEqual(info["version"], codenod.VERSION)
        codenod.stop_bridge()
        self.assertFalse(codenod.port_open())
        self.assertIsNone(codenod.bridge_info())

    def test_no_autostart_before_setup(self):
        os.rename(codenod.WATCH_TOKEN_FILE, codenod.WATCH_TOKEN_FILE + ".away")
        try:
            self.assertFalse(codenod.start_bridge())
        finally:
            os.rename(codenod.WATCH_TOKEN_FILE + ".away", codenod.WATCH_TOKEN_FILE)


class PairPage(unittest.TestCase):
    """The page holding the pairing words is private to the user and escapes what it shows."""

    def test_page_is_private_and_escaped(self):
        import subprocess
        saved = subprocess.run
        subprocess.run = lambda *a, **k: None
        try:
            self.assertTrue(codenod.open_pair_page("https://me.ts.net", "<b>maple</b> orbit"))
        finally:
            subprocess.run = saved
        path = os.path.join(codenod.HOME, "pair.html")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path) as f:
            page = f.read()
        self.assertIn("&lt;b&gt;maple&lt;/b&gt; orbit", page)
        self.assertNotIn("<b>maple</b>", page)


class Setup(unittest.TestCase):
    """setup/status with Tailscale faked. The real token must never be printed in plugin mode."""

    def setUp(self):
        self.saved = {k: getattr(codenod, k) for k in
                      ("tailscale_json", "tailscale", "open_pair_page", "bridge_info", "start_bridge",
                       "port_open", "address_answers")}
        self.settings = os.path.join(tempfile.mkdtemp(dir=TMP), "settings.json")
        os.environ["CODENOD_CLAUDE_SETTINGS"] = self.settings
        # Never see the plugins installed in the real ~/.claude.
        self.saved_config = os.environ.get("CLAUDE_CONFIG_DIR")
        self.config = tempfile.mkdtemp(dir=TMP)
        os.environ["CLAUDE_CONFIG_DIR"] = self.config
        self.opened = []
        codenod.open_pair_page = lambda a, t: self.opened.append((a, t)) or True
        codenod.bridge_info = lambda: {"version": codenod.VERSION, "watch_seen": None}
        codenod.start_bridge = lambda: False
        self.answers = (True, "")
        self.https_checks = 0

        def answers(st, timeout):
            self.https_checks += 1
            return self.answers
        codenod.address_answers = answers
        self.serving = False
        self.serve_says = None   # what "tailscale serve" prints when it doesn't start sharing
        self.funnel = False
        self.other = None     # what Tailscale already shares, if not the bridge

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(codenod, k, v)
        del os.environ["CODENOD_CLAUDE_SETTINGS"]
        if self.saved_config is None:
            del os.environ["CLAUDE_CONFIG_DIR"]
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.saved_config

    def install_plugin(self, enabled=None):
        """Record the plugin as Claude Code does; enabled None leaves settings alone."""
        os.makedirs(os.path.join(self.config, "plugins"))
        with open(os.path.join(self.config, "plugins", "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {"codenod@codenod": [{"scope": "user"}]}}, f)
        if enabled is not None:
            with open(self.settings, "w") as f:
                json.dump({"enabledPlugins": {"codenod@codenod": enabled}}, f)

    def fake_tailscale(self, state):
        def ts_json(*args):
            if state is None:
                return None
            if args[0] == "serve":
                web = {"Web": {"me.tail1.ts.net:443": {"Handlers": {"/": {
                    "Proxy": "http://127.0.0.1:%d" % codenod.PORT}}}}} if self.serving else {}
                if self.other and not self.serving:
                    web = {"Web": {"me.tail1.ts.net:443": {"Handlers": {"/": {"Proxy": self.other}}}}}
                if self.funnel:
                    web["AllowFunnel"] = {"me.tail1.ts.net:443": True}
                return web
            return state

        def ts(*args, timeout=10):
            if args[:2] == ("serve", "--bg"):
                if self.serve_says is not None:
                    return 1, self.serve_says
                self.serving = True
            return 0, ""
        codenod.tailscale_json, codenod.tailscale = ts_json, ts

    def run_check(self, fix, plugin=True):
        out = io.StringIO()
        old, sys.stdout = sys.stdout, out
        try:
            codenod.check(fix, plugin)
        finally:
            sys.stdout = old
        text = out.getvalue()
        token = codenod.read_token(codenod.WATCH_TOKEN_FILE)
        if plugin:
            self.assertNotIn(codenod.normalize_token(token), codenod.normalize_token(text))
        return text

    READY = {"BackendState": "Running", "CertDomains": ["me.tail1.ts.net"],
             "Self": {"DNSName": "me.tail1.ts.net."}, "Peer": {"a": {"OS": "iOS"}}}

    def test_no_tailscale(self):
        self.fake_tailscale(None)
        text = self.run_check(True)
        self.assertIn("Tailscale isn't installed", text)
        self.assertIn("Next: Install Tailscale", text)
        self.assertEqual(self.opened, [])

    def test_https_off(self):
        self.fake_tailscale(dict(self.READY, CertDomains=None))
        self.assertIn("Next: Turn on MagicDNS and HTTPS", self.run_check(True))

    def test_setup_runs_serve_and_opens_page(self):
        self.fake_tailscale(self.READY)
        text = self.run_check(True)
        self.assertTrue(self.serving)
        self.assertIn("serves https://me.tail1.ts.net to the bridge", text)
        self.assertIn("Your phone is on Tailscale", text)
        self.assertIn("Next: On your phone, open Garmin Connect", text)
        self.assertEqual(self.opened[0][0], "https://me.tail1.ts.net")
        self.assertIn("not shown here", text)

    def test_serve_needs_an_ok_in_the_browser(self):
        self.fake_tailscale(self.READY)
        self.serve_says = ("Serve is not enabled on your tailnet.\nTo enable, visit:\n\n"
                           "         https://login.tailscale.com/f/serve?node=abc123\n")
        text = self.run_check(True)
        self.assertIn("Tailscale needs your OK", text)
        self.assertIn("Next: Open https://login.tailscale.com/f/serve?node=abc123 in your browser",
                      text)
        self.assertEqual(self.opened, [])     # no pairing page while the address doesn't work

    def test_serve_fails_another_way(self):
        self.fake_tailscale(self.READY)
        self.serve_says = "some error"
        text = self.run_check(True)
        self.assertIn('Couldn\'t run "tailscale serve": some error', text)
        self.assertEqual(self.opened, [])

    def test_https_address_checked(self):
        self.serving = True
        self.fake_tailscale(self.READY)
        self.assertIn("ok  https://me.tail1.ts.net answers over HTTPS", self.run_check(False))
        self.answers = (False, "timed out")
        text = self.run_check(False)
        self.assertIn("doesn't answer over HTTPS from this computer (timed out)", text)
        self.assertIn("Next: Wait a minute", text)

    def test_https_check_skipped_when_watch_is_connected(self):
        self.serving = True
        self.fake_tailscale(self.READY)
        self.answers = (False, "timed out")
        codenod.bridge_info = lambda: {"version": codenod.VERSION, "watch_seen": 4}
        self.assertIn("Next: Nothing", self.run_check(False))
        self.assertEqual(self.https_checks, 0)

    def test_status_changes_nothing(self):
        self.fake_tailscale(self.READY)
        text = self.run_check(False)
        self.assertFalse(self.serving)
        self.assertIn("doesn't serve the bridge yet", text)
        self.assertEqual(self.opened, [])

    def test_funnel_warning(self):
        self.serving, self.funnel = True, True
        self.fake_tailscale(self.READY)
        self.assertIn("!!  Tailscale Funnel is ON", self.run_check(False))

    def test_all_done(self):
        self.serving = True
        self.fake_tailscale(self.READY)
        codenod.bridge_info = lambda: {"version": codenod.VERSION, "watch_seen": 4}
        text = self.run_check(True)
        self.assertIn("Watch connected", text)
        self.assertIn("Next: Nothing", text)
        self.assertEqual(self.opened, [])

    def test_plugin_setup_removes_old_hooks(self):
        self.fake_tailscale(None)
        codenod.edit_hooks(self.settings, True, quiet=True)
        self.assertIn("would answer twice", self.run_check(False))
        self.run_check(True)
        self.assertFalse(codenod.hooks_installed(self.settings))

    def test_cli_setup_adds_hooks_and_prints_token(self):
        self.fake_tailscale(self.READY)
        text = self.run_check(True, plugin=False)
        self.assertTrue(codenod.hooks_installed(self.settings))
        self.assertIn(codenod.read_token(codenod.WATCH_TOKEN_FILE), text)

    def test_cli_status_sees_installed_plugin(self):
        self.fake_tailscale(None)
        self.install_plugin(enabled=True)
        text = self.run_check(False, plugin=False)
        self.assertIn("Claude Code hooks: from the CodeNod plugin", text)
        self.assertNotIn("hooks not installed", text)

    def test_cli_setup_with_plugin_adds_no_second_hooks(self):
        self.fake_tailscale(self.READY)
        self.install_plugin()
        self.run_check(True, plugin=False)
        self.assertFalse(codenod.hooks_installed(self.settings))

    def test_cli_status_ignores_disabled_plugin(self):
        self.fake_tailscale(None)
        self.install_plugin(enabled=False)
        self.assertIn("hooks not installed", self.run_check(False, plugin=False))

    def test_cli_status_without_plugin(self):
        self.fake_tailscale(None)
        self.assertIn("hooks not installed", self.run_check(False, plugin=False))

    def test_never_shares_another_program_on_the_port(self):
        self.fake_tailscale(self.READY)
        codenod.bridge_info = lambda: None
        codenod.port_open = lambda timeout=0.0: True
        text = self.run_check(True)
        self.assertFalse(self.serving)
        self.assertIn("Something else is using port", text)

    def test_warns_when_sharing_a_port_that_isnt_codenod(self):
        self.serving = True
        self.fake_tailscale(self.READY)
        codenod.bridge_info = lambda: None
        codenod.port_open = lambda timeout=0.0: True
        self.assertIn("!!  Tailscale shares port", self.run_check(False))

    def test_keeps_what_tailscale_already_shares(self):
        self.other = "http://127.0.0.1:3000"
        self.fake_tailscale(self.READY)
        text = self.run_check(True)
        self.assertFalse(self.serving)
        self.assertIn("!!  Tailscale already shares http://127.0.0.1:3000", text)
        self.assertIn("tailscale serve reset", text)

    def test_says_who_can_reach_the_bridge(self):
        self.serving = True
        self.fake_tailscale(self.READY)
        text = self.run_check(False)
        self.assertIn("only devices on your Tailscale network can reach it", text)
        self.assertNotIn("only your devices", text)


class Windows(unittest.TestCase):
    """Windows isn't supported yet: CodeNod must do nothing there, quietly."""

    def test_bridge_script_does_nothing(self):
        saved = sys.platform, sys.argv, codenod.hook, codenod.check
        called = []
        codenod.hook = codenod.check = lambda *a: called.append(a)
        try:
            sys.platform = "win32"
            for cmd, expected in (("hook", ""), ("status", codenod.WINDOWS_MESSAGE + "\n")):
                sys.argv = ["codenod.py", cmd]
                out = io.StringIO()
                old, sys.stdout = sys.stdout, out
                try:
                    codenod.main()
                finally:
                    sys.stdout = old
                self.assertEqual(out.getvalue(), expected)
        finally:
            sys.platform, sys.argv, codenod.hook, codenod.check = saved
        self.assertEqual(called, [])

    def run_launcher(self, system, *args):
        """Run bin/codenod with a fake uname and a python3 that leaves a mark."""
        import subprocess
        fake = tempfile.mkdtemp(dir=TMP)
        mark = os.path.join(fake, "python-ran")
        for name, body in (("uname", "echo %s" % system), ("python3", "touch %s" % mark)):
            path = os.path.join(fake, name)
            with open(path, "w") as f:
                f.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        launcher = os.path.join(os.path.dirname(HERE), "bin", "codenod")
        res = subprocess.run(["/bin/sh", launcher] + list(args), capture_output=True, text=True,
                             env={"PATH": fake + ":/usr/bin:/bin"})
        return res, os.path.exists(mark)

    def test_launcher_hooks_are_silent(self):
        for system in ("MINGW64_NT-10.0-19045", "MSYS_NT-10.0", "CYGWIN_NT-10.0"):
            res, ran = self.run_launcher(system, "hook")
            self.assertEqual((res.returncode, res.stdout, res.stderr, ran), (0, "", "", False), system)

    def test_launcher_commands_explain(self):
        res, ran = self.run_launcher("MINGW64_NT-10.0-19045", "setup", "--plugin")
        self.assertEqual(res.returncode, 0)
        self.assertIn("Windows isn't supported yet", res.stdout)
        self.assertFalse(ran)

    def test_launcher_runs_python_elsewhere(self):
        res, ran = self.run_launcher("Linux", "hook")
        self.assertTrue(ran)


class Reachable(unittest.TestCase):
    """The pieces of the https check and of "tailscale serve" that don't need Tailscale."""

    def test_bridge_reply(self):
        self.assertTrue(codenod.is_bridge_reply(
            b"HTTP/1.1 401 Unauthorized\r\nServer: CodeNod \r\nContent-Length: 2\r\n\r\n{}"))
        self.assertFalse(codenod.is_bridge_reply(b"HTTP/1.1 401 Unauthorized\r\nServer: nginx\r\n\r\n"))
        self.assertFalse(codenod.is_bridge_reply(b"HTTP/1.1 502 Bad Gateway\r\n\r\n"))
        self.assertFalse(codenod.is_bridge_reply(b""))

    def test_real_bridge_reply_is_recognised(self):
        server = codenod.make_server(lambda: "w", lambda: "h", port=8796, log=False)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            import socket
            with socket.create_connection(("127.0.0.1", 8796), timeout=5) as s:
                s.sendall(b"GET /w/peek HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                reply = b""
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    reply += chunk
            self.assertTrue(codenod.is_bridge_reply(reply))
        finally:
            server.shutdown()
            server.server_close()

    def test_unknown_address(self):
        self.assertEqual(codenod.address_answers({}, 1)[0], False)
        self.assertEqual(codenod.address_answers({"Self": {"DNSName": "a.", "TailscaleIPs": []}}, 1)[0],
                         False)

    def test_approval_link(self):
        self.assertEqual(codenod.approval_link(
            "To enable, visit:\n\n   https://login.tailscale.com/f/serve?node=n1.\n"),
            "https://login.tailscale.com/f/serve?node=n1")
        self.assertIsNone(codenod.approval_link("error: something else"))

    def test_waiting_command_keeps_what_it_said(self):
        fake = os.path.join(TMP, "fake-tailscale")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho 'To enable, visit:'\necho ' https://login.tailscale.com/f/serve?node=x'\n"
                    "exec sleep 30\n")
        os.chmod(fake, 0o755)
        saved = codenod.tailscale_exe
        codenod.tailscale_exe = lambda: fake
        try:
            start = time.time()
            code, said = codenod.tailscale("serve", "--bg", "1", timeout=1)
        finally:
            codenod.tailscale_exe = saved
        self.assertLess(time.time() - start, 10)
        self.assertEqual(codenod.approval_link(said), "https://login.tailscale.com/f/serve?node=x")


class Awake(unittest.TestCase):
    def ev(self, name, sid="s1"):
        return {"hook_event_name": name, "session_id": sid, "cwd": "/x/p"}

    def test_busy_while_working_or_asked(self):
        st = codenod.Store()
        self.assertFalse(st.busy())
        st.event(self.ev("UserPromptSubmit"))
        self.assertTrue(st.busy())
        st.event(self.ev("Stop"))
        self.assertFalse(st.busy())
        st.pending["r"] = {"sid": "s1", "decision": None}
        self.assertTrue(st.busy())            # a request waits for the watch

    def test_forgotten_session_lets_it_sleep(self):
        st = codenod.Store()
        st.event(self.ev("UserPromptSubmit"))
        st.sessions["s1"]["seen"] -= codenod.AWAKE_FOR + 1    # Claude Code quit without saying
        self.assertFalse(st.busy())

    def test_keep_awake_starts_and_stops(self):
        awake = codenod.KeepAwake(["sh", "-c", "read _"])
        awake.update(False)
        self.assertIsNone(awake.proc)
        awake.update(True)
        proc = awake.proc
        self.assertIsNone(proc.poll())        # running
        awake.update(True)
        self.assertIs(awake.proc, proc)       # not started twice
        awake.update(False)
        self.assertIsNone(awake.proc)
        self.assertIsNotNone(proc.poll())     # stopped

    def test_keep_awake_without_a_command(self):
        awake = codenod.KeepAwake(None)
        awake.update(True)
        self.assertIsNone(awake.proc)
        awake = codenod.KeepAwake([os.path.join(TMP, "no-such-program")])
        awake.update(True)
        self.assertIsNone(awake.command)
        awake.update(True)                    # tries no more, and doesn't fail
