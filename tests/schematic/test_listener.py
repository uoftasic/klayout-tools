"""The xschem-tools listener (roadmap SCH-9, SCH-10; ``schematic.listener``): replies to the contract's fixtures,
replies checked against ``messages.schema.json``, the socket rules (one reply per line, too-large lines, several
requests per connection), and xschem-tools' instance paths matched against the 5T OTA's link.

    python3 -m unittest tests.schematic.test_listener
"""

import json
import os
import re
import socket
import threading
import time
import unittest

from tests.power._util import REPO

from klayout_tools.schematic import listener, xfollow

CONTRACT = os.path.join(REPO, "docs", "contracts", "xschem")
FIX = os.path.join(CONTRACT, "fixtures", "messages")

try:
    import jsonschema
except ImportError:          # pragma: no cover - in the image
    jsonschema = None


def _fixture(kind, name):
    with open(os.path.join(FIX, kind, name), "rb") as f:
        return f.read().rstrip(b"\n")


class Handler:
    def __init__(self):
        self.calls = []

    def select_instances(self, schematic, instances):
        self.calls.append(("select", schematic, list(instances)))
        if schematic.endswith("tb_inv.sch"):
            raise listener.ProbeError("not_linked", "no open layout is linked to %s" % schematic)
        return {"found": instances[:1], "missing": instances[1:], "layout": {"file": None, "cell": "inv"}}

    def push_to_layout(self, schematic):
        self.calls.append(("push", schematic))
        if len([c for c in self.calls if c[0] == "push"]) > 1:
            raise listener.ProbeError("busy", "an update is already queued")
        return {"layout": {"file": "/foss/designs/demo/inv.gds", "cell": "inv"}}


class TestReply(unittest.TestCase):
    def setUp(self):
        self.h = Handler()
        self.validator = None
        if jsonschema is not None:
            with open(os.path.join(CONTRACT, "messages.schema.json")) as f:
                self.validator = jsonschema.Draft202012Validator(json.load(f))

    def reply(self, line):
        out = listener.reply(line, self.h)
        if self.validator is not None:             # every reply is a valid message of the contract
            self.validator.validate(out)
        return out

    def test_contract_version(self):
        with open(os.path.join(CONTRACT, "VERSION")) as f:
            self.assertEqual(listener.CONTRACT_VERSION, f.read().strip())

    def test_ping(self):
        out = self.reply(_fixture("valid", "ping.json"))
        self.assertEqual((out["type"], out["in_reply_to"], out["app"]), ("pong", "1", "klayout-tools"))
        self.assertEqual(self.reply(_fixture("valid", "newer_minor.json"))["type"], "pong")   # same major

    def test_select(self):
        out = self.reply(_fixture("valid", "select_instances.json"))
        self.assertEqual(out, {"version": listener.CONTRACT_VERSION, "type": "ack", "in_reply_to": "2",
                               "found": ["M1"], "missing": ["M2"], "layout": {"file": None, "cell": "inv"}})
        self.assertEqual(self.reply(_fixture("valid", "select_instances_hier_vector.json"))["found"], ["x2[1]/M1"])
        out = self.reply(_fixture("valid", "select_instances_clear.json"))
        self.assertEqual((out["type"], out["in_reply_to"]), ("ack", None))
        self.assertEqual(self.h.calls[-1], ("select", "/foss/designs/demo/inv.sch", []))

    def test_push(self):
        out = self.reply(_fixture("valid", "push_to_layout.json"))
        self.assertEqual((out["type"], out["layout"]["cell"]), ("ack", "inv"))
        self.assertEqual(self.reply(_fixture("valid", "push_to_layout.json"))["code"], "busy")

    def test_errors(self):
        cases = {"not_json.txt": "bad_json", "major_1.json": "bad_version", "no_version.json": "bad_version",
                 "version_not_semver.json": "bad_version", "unknown_type.json": "unknown_type",
                 "push_missing_schematic.json": "bad_message", "relative_schematic.json": "bad_message",
                 "copy_suffix.json": "bad_message", "dot_separator.json": "bad_message",
                 "vector_range.json": "bad_message"}
        for name, code in cases.items():
            out = self.reply(_fixture("invalid", name))
            self.assertEqual((out["type"], out["code"]), ("error", code), name)
        self.assertEqual(self.reply(_fixture("invalid", "extra_field.json"))["type"], "pong")   # unknown fields
        self.assertEqual(self.reply(b'{"version": "0.1.0", "type": "ping", "id": ""}')["code"], "bad_message")
        self.assertEqual(self.reply(b"[1, 2]")["code"], "bad_json")
        self.assertEqual(self.reply(b'\xef\xbb\xbf{"version": "0.1.0", "type": "ping"}')["code"], "bad_json")
        self.assertEqual(self.reply(b'{"version": "0.1.0", "type": "ping"}\r')["type"], "pong")
        line = b'{"version": "0.1.0", "type": "select_instances", "id": "9", "schematic": "/x/tb_inv.sch", ' \
               b'"instances": ["M1"]}'
        out = self.reply(line)
        self.assertEqual((out["code"], out["in_reply_to"]), ("not_linked", "9"))

    def test_handler_failure(self):
        class Broken(Handler):
            def select_instances(self, schematic, instances):
                raise RuntimeError("boom")
        out = listener.reply(_fixture("valid", "select_instances.json"), Broken())
        self.assertEqual((out["code"], out["in_reply_to"]), ("failed", "2"))
        self.assertIn("boom", out["message"])

    def test_long_error_message_is_clipped(self):
        # 1000 bad paths fit in one request line but not in an error's 4096-character message
        bad = ["M%d.x" % i for i in range(1000)]
        line = json.dumps({"version": "0.1.0", "type": "select_instances", "id": "7",
                           "schematic": "/x/inv.sch", "instances": bad}).encode()
        self.assertLess(len(line), listener.MAX_LINE)
        out = self.reply(line)
        self.assertEqual(out["code"], "bad_message")
        self.assertLessEqual(len(out["message"]), listener.MAX_MESSAGE)
        self.assertIn("and 980 more", out["message"])
        self.assertTrue(out["message"].startswith("not instance paths"))
        out = self.reply(json.dumps({"version": "0.1.0", "type": "x" * 9000}).encode())
        self.assertEqual(out["code"], "unknown_type")
        self.assertEqual(len(out["message"]), listener.MAX_MESSAGE)
        self.assertTrue(out["message"].endswith("\u2026"))
        handler = Handler()
        handler.select_instances = lambda schematic, instances: (_ for _ in ()).throw(RuntimeError("y" * 9000))
        self.assertLessEqual(len(listener.reply(_fixture("valid", "select_instances.json"), handler)["message"]),
                             listener.MAX_MESSAGE)

    def test_too_deep(self):
        # json.loads raises RecursionError, not ValueError, on deep nesting
        self.assertEqual(self.reply(b"[" * 60000)["code"], "bad_json")

    def test_lone_surrogate_is_escaped(self):
        # "\ud800" in a request decodes to a lone surrogate, which UTF-8 cannot encode; the echo is a \u escape
        out = listener.reply(b'{"version": "0.8.0", "type": "ping", "id": "\\ud800"}', self.h)
        line = listener.encode(out)
        self.assertTrue(line.endswith(b"\n"))
        self.assertIn(b"\\ud800", line)
        self.assertEqual(json.loads(line)["in_reply_to"], "\ud800")
        self.assertEqual(json.loads(listener.encode({"message": "Ω"}))["message"], "Ω")


class TestServer(unittest.TestCase):
    def setUp(self):
        self.h = Handler()
        self.server = listener.Server(self.h, 0)
        self.stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while not self.stop:
            self.server.poll()
            time.sleep(0.005)

    def tearDown(self):
        self.stop = True
        self.thread.join(2)
        self.server.close()

    def _talk(self, payload, replies):
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=2) as s:
            s.sendall(payload)
            got = b""
            while got.count(b"\n") < replies:
                chunk = s.recv(65536)
                if not chunk:
                    break
                got += chunk
            return [json.loads(line) for line in got.decode().splitlines()]

    def test_binds_loopback_only(self):
        self.assertEqual(self.server.sock.getsockname()[0], "127.0.0.1")

    def test_requests_in_order(self):
        lines = [_fixture("valid", "ping.json"), _fixture("valid", "select_instances.json"), b"nonsense"]
        out = self._talk(b"\n".join(lines) + b"\n", 3)
        self.assertEqual([m["type"] for m in out], ["pong", "ack", "error"])
        self.assertEqual(out[2]["code"], "bad_json")

    def test_split_line(self):
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=2) as s:
            line = _fixture("valid", "ping.json") + b"\n"
            s.sendall(line[:10])
            time.sleep(0.05)
            s.sendall(line[10:])
            self.assertEqual(json.loads(s.recv(4096))["type"], "pong")

    def test_too_large(self):
        out = self._talk(b"x" * (listener.MAX_LINE + 10), 1)
        self.assertEqual(out[0]["code"], "too_large")

    def test_size_cap_boundary(self):
        # the contract's cap counts the newline: a line of exactly MAX_LINE bytes is read; one byte more is refused,
        # the connection closed, and the server goes on serving
        ping = _fixture("valid", "ping.json").strip()
        at_cap = ping + b" " * (listener.MAX_LINE - len(ping) - 1) + b"\n"
        self.assertEqual(len(at_cap), listener.MAX_LINE)
        self.assertEqual(self._talk(at_cap, 1)[0]["type"], "pong")
        over = ping + b" " * (listener.MAX_LINE - len(ping)) + b"\n"
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=5) as s:
            s.sendall(over)
            got = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break                                           # closed after the reply
                got += chunk
        self.assertEqual([json.loads(line)["code"] for line in got.splitlines()], ["too_large"])
        self.assertEqual(self._talk(_fixture("valid", "ping.json") + b"\n", 1)[0]["type"], "pong")

    def test_size_cap_is_the_contracts(self):
        with open(os.path.join(REPO, "docs", "contracts", "xschem", "messages.md")) as f:
            text = f.read()
        caps = {int(n.replace(",", "")) for n in re.findall(r"(?:at most|longer than) ([\d,]+) bytes", text)}
        self.assertEqual(caps, {listener.MAX_LINE})

    def test_bad_lines_do_not_stop_the_server(self):
        # a lone surrogate echoed back, a nesting too deep to parse, then a handler reply that is not JSON: each
        # is answered, and the server goes on answering this and other connections
        self.h.select_instances = lambda schematic, instances: {"found": [object()]}
        lines = [b'{"version": "0.8.0", "type": "ping", "id": "\\ud800"}', b"[" * 60000,
                 _fixture("valid", "select_instances.json"), _fixture("valid", "ping.json")]
        out = self._talk(b"\n".join(lines) + b"\n", 4)
        self.assertEqual([m["type"] for m in out], ["pong", "error", "error", "pong"])
        self.assertEqual(out[0]["in_reply_to"], "\ud800")
        self.assertEqual([m.get("code") for m in out[1:3]], ["bad_json", "failed"])
        self.assertEqual(self._talk(_fixture("valid", "ping.json") + b"\n", 1)[0]["type"], "pong")
        self.assertTrue(self.thread.is_alive())

    def test_port_taken(self):
        with self.assertRaises(OSError):
            listener.Server(self.h, self.server.port)


class TestMatchPaths(unittest.TestCase):
    def test_ota(self):
        with open(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds.kt.json")) as f:
            instances = json.load(f)["instances"]
        name = sorted(instances)[0]                    # a device as the layout names it, e.g. XM1
        plain = name[1:] if name[:1] == "X" and name[1:2].isalpha() else name
        found, missing, names = xfollow.match_paths([plain, "M999"], instances)
        self.assertEqual((found, missing), ([plain], ["M999"]))
        self.assertIn(name, names)

    def test_blocks_and_copies(self):
        instances = {"XM1#1": {}, "XM1#2": {}, "x2[1]/XM1": {}, "x2[1]/XM2": {}, "x2[0]/XM1": {}, "xb": {}}
        found, missing, names = xfollow.match_paths(["M1", "x2[1]/M2", "x2[1]", "xb/M7", "x3"], instances)
        self.assertEqual(found, ["M1", "x2[1]/M2", "x2[1]", "xb/M7"])
        self.assertEqual(missing, ["x3"])
        # copies of an m > 1 device; a flattened block's devices; a block kept as a cell
        self.assertEqual(names, ["XM1#1", "XM1#2", "x2[1]/XM2", "x2[1]/XM1", "xb"])


if __name__ == "__main__":
    unittest.main()
