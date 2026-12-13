"""The xschem-to-KLayout channel (roadmap SCH-9, SCH-10): a listener on 127.0.0.1 for the xschem contract's
newline-delimited JSON messages (``docs/contracts/xschem/messages.md``, section 2).

This module is the protocol and the sockets, with no KLayout in it: ``reply(line, handler)`` answers one line,
``Server`` accepts connections and is driven by calling ``poll()``: ``schematic.ui`` calls it when a Qt socket
notifier says a socket is readable, so every message is handled on KLayout's GUI thread, between events, and
no Python runs while xschem is quiet. The handler does the work:

    handler.select_instances(schematic, instances) -> {"found": [...], "missing": [...], "layout": {...}}
    handler.push_to_layout(schematic)              -> {"layout": {...}}   (the update itself is queued)

and raises ``ProbeError(code, message)`` for the contract's error codes (``not_linked``, ``ambiguous``,
``busy``, ``failed``).
"""

import errno
import json
import os
import re
import socket
import time

CONTRACT_VERSION = "0.8.1"          # docs/contracts/xschem/VERSION (tests.schematic.test_listener checks it)
PORT = 2023
HOST = "127.0.0.1"
MAX_LINE = 65536                    # bytes, the newline included
IDLE_S = 10.0

_SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_PATH = re.compile(r"^[^/\s,#:.]+(/[^/\s,#:.]+)*$")      # messages.schema.json: instance_path


class ProbeError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def port():
    """``$KT_LAYOUT_PORT``, else 2023."""
    try:
        return int(os.environ.get("KT_LAYOUT_PORT") or PORT)
    except ValueError:
        return PORT


def _app_version():
    try:
        from klayout_tools import __version__
        return __version__
    except ImportError:
        return ""


MAX_MESSAGE = 4096                  # characters in an error's message (messages.schema.json)


def _clip(message, limit=MAX_MESSAGE):
    """``message`` cut to ``limit`` characters, ending in "…" when it was longer."""
    return message if len(message) <= limit else message[:limit - 1] + "\u2026"


def _listing(items, limit=20):
    """The first ``limit`` items, comma separated, then "… and N more" for the rest."""
    shown = ", ".join(items[:limit])
    return shown if len(items) <= limit else "%s … and %d more" % (shown, len(items) - limit)


def _error(code, message, in_reply_to=None):
    return {"version": CONTRACT_VERSION, "type": "error", "in_reply_to": in_reply_to, "code": code,
            "message": _clip(message)}


def _schematic(msg):
    path = msg.get("schematic")
    if not isinstance(path, str) or not path:
        raise ProbeError("bad_message", "schematic is missing or not a string")
    if not os.path.isabs(path):
        raise ProbeError("bad_message", "schematic must be an absolute path: %s" % path)
    return path


def reply(line, handler):
    """The reply (a dict) to one received line (bytes, without its newline)."""
    try:
        text = line.decode("utf-8")
        if text.startswith("﻿"):
            raise ValueError("a BOM")
        msg = json.loads(text.rstrip("\r"))
    except (ValueError, RecursionError):          # RecursionError: nested too deep for the parser
        return _error("bad_json", "the line is not one JSON object")
    if not isinstance(msg, dict):
        return _error("bad_json", "the line is not one JSON object")
    rid = msg.get("id")
    if rid is not None and not (isinstance(rid, str) and 1 <= len(rid) <= 64):
        return _error("bad_message", "id must be a string of 1 to 64 characters")
    version = msg.get("version")
    m = _SEMVER.match(version) if isinstance(version, str) else None
    if m is None or m.group(1) != CONTRACT_VERSION.split(".")[0]:
        return _error("bad_version", "this side implements contract %s; got %r" % (CONTRACT_VERSION, version), rid)
    kind = msg.get("type")
    try:
        if kind == "ping":
            return {"version": CONTRACT_VERSION, "type": "pong", "in_reply_to": rid, "app": "klayout-tools",
                    "app_version": _app_version()}
        if kind == "select_instances":
            schematic = _schematic(msg)
            instances = msg.get("instances")
            if not isinstance(instances, list) or not all(isinstance(i, str) for i in instances):
                raise ProbeError("bad_message", "instances must be a list of instance paths")
            bad = [i for i in instances if not _PATH.match(i)]
            if bad:
                raise ProbeError("bad_message", "not instance paths (one bit, '/' between levels, no SPICE "
                                                "prefix or #copy): %s" % _listing(bad))
            got = handler.select_instances(schematic, instances)
        elif kind == "push_to_layout":
            got = handler.push_to_layout(_schematic(msg))
        else:
            return _error("unknown_type", "unknown message type %r" % (kind,), rid)
    except ProbeError as e:
        return _error(e.code, str(e), rid)
    except Exception as e:     # noqa: BLE001 - reported to the sender
        return _error("failed", "%s: %s" % (type(e).__name__, e), rid)
    out = {"version": CONTRACT_VERSION, "type": "ack", "in_reply_to": rid}
    out.update(got or {})
    return out


def encode(msg):
    """One line of JSON. ASCII only: text the sender sent (an id, an instance path) may hold a lone surrogate
    (``"\\ud800"`` decodes to one), which has no UTF-8 encoding; a ``\\u`` escape carries it."""
    return (json.dumps(msg) + "\n").encode("ascii")


class _Conn:
    def __init__(self, sock):
        self.sock = sock
        self.inbuf = b""
        self.outbuf = b""
        self.seen = time.monotonic()
        self.closing = False        # close once outbuf is sent


class Server:
    """A non-blocking listener on 127.0.0.1; ``poll()`` does all pending work and returns at once. OSError from
    the constructor when the port is taken."""

    def __init__(self, handler, port_=None, host=HOST):
        self.handler = handler
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind((host, port() if port_ is None else port_))
            self.sock.listen(8)
        except OSError:
            self.sock.close()
            raise
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.conns = []
        self.on_drop = None         # called with a connection's socket before it is closed

    def fileno(self):
        return self.sock.fileno()

    def sockets(self):
        """The open connections' sockets."""
        return [c.sock for c in self.conns]

    def poll(self):
        """Accept, read, answer complete lines, write, and drop closed or idle connections."""
        while True:
            try:
                s, _ = self.sock.accept()
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            s.setblocking(False)
            self.conns.append(_Conn(s))
        now = time.monotonic()
        for c in list(self.conns):
            eof = self._read(c)
            if not c.closing:
                self._answer(c)
            if eof and not c.outbuf:
                c.closing = True
            self._write(c)
            if (c.closing and not c.outbuf) or now - c.seen > IDLE_S:
                self._drop(c)

    def _read(self, c):
        while not c.closing:
            try:
                data = c.sock.recv(65536)
            except (BlockingIOError, InterruptedError):
                return False
            except OSError:
                return True
            if not data:
                return True
            c.seen = time.monotonic()
            c.inbuf += data
            if len(c.inbuf) > 4 * MAX_LINE:
                break
        return False

    def _answer(self, c):
        while not c.closing:
            nl = c.inbuf.find(b"\n")
            if nl < 0:
                if len(c.inbuf) >= MAX_LINE:
                    self._too_large(c)
                return
            if nl + 1 > MAX_LINE:
                self._too_large(c)
                return
            line, c.inbuf = c.inbuf[:nl], c.inbuf[nl + 1:]
            try:
                out = encode(reply(line, self.handler))
            except Exception as e:     # noqa: BLE001 - one bad line must not stop poll() for the others
                out = encode(_error("failed", "%s: %s" % (type(e).__name__, e)))
            c.outbuf += out

    def _too_large(self, c):
        c.outbuf += encode(_error("too_large", "a line is at most %d bytes" % MAX_LINE))
        c.inbuf = b""
        c.closing = True

    def _write(self, c):
        while c.outbuf:
            try:
                sent = c.sock.send(c.outbuf)
            except (BlockingIOError, InterruptedError):
                return
            except OSError as e:
                if e.errno not in (errno.EPIPE, errno.ECONNRESET):
                    raise
                c.outbuf, c.closing = b"", True
                return
            c.outbuf = c.outbuf[sent:]
            c.seen = time.monotonic()

    def _drop(self, c):
        if self.on_drop is not None:
            self.on_drop(c.sock)
        try:
            c.sock.close()
        finally:
            self.conns.remove(c)

    def close(self):
        for c in list(self.conns):
            self._drop(c)
        self.sock.close()
