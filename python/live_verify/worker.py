"""Asynchronous, reusable KLayout deck process for a single PDK."""

import json
import os

import pya

from . import deck


class DeckWorker:
    def __init__(self, parent):
        self.process = pya.QProcess(parent)
        self.process.started = self._started
        self.process.readyReadStandardOutput = self._read
        self.process.readyReadStandardError = self.process.readAllStandardError
        self.process.finished = self._failed
        self.process.errorOccurred = self._failed
        self.timer = pya.QTimer(parent)
        self.timer.singleShot = True
        self.timer.timeout = self._failed
        self.failed = False
        self.ready = False
        self.callback = None
        self.request = None
        self.report = None
        self.output = ""

    def submit(self, job, callback):
        self.callback = callback
        self.request = json.dumps(deck.worker_request(job)) + "\n"
        self.report = job["report"]
        self.timer.start(120000)
        if self.ready:
            self._started()
        else:
            self.process.start("klayout", ["-b", "-r", deck.WORKER_PATH])

    def _started(self):
        self.ready = True
        self.process.write(self.request)
        self.request = None

    def _read(self):
        chunk = self.process.readAllStandardOutput()
        self.output += chunk.decode("utf-8", errors="replace") if isinstance(chunk, bytes) else chunk
        while "\n" in self.output:
            line, self.output = self.output.split("\n", 1)
            if not line.startswith("LV_RESULT ") or self.callback is None:
                continue
            if line.split()[1:2] == ["0"] and os.path.isfile(self.report):
                self.timer.stop()
                callback, self.callback = self.callback, None
                callback(True)
            else:
                self._failed()

    def _failed(self, *_):
        if self.failed:
            return
        self.failed = True
        self.timer.stop()
        self.process.kill()
        callback, self.callback = self.callback, None
        if callback:
            callback(False)
