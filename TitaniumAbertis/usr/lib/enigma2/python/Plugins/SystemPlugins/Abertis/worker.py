# -*- coding: utf-8 -*-
"""Background worker with a status string the UI can poll."""

import threading


class Worker(object):
    def __init__(self, operation, on_status=None):
        self.operation = operation
        self.on_status = on_status
        self.status = "idle"
        self.result = None
        self.error = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()
        return self._thread

    def run(self):
        self.status = "running"
        self._notify()
        try:
            self.result = self.operation()
            self.status = "done"
        except Exception as exc:
            self.error = str(exc)
            self.status = "error"
        self._notify()

    def _notify(self):
        if self.on_status is None:
            return
        try:
            self.on_status(self.status)
        except Exception:
            pass
