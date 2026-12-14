"""Run the packaged release installer asynchronously on the Enigma2 main loop."""
import os
import tempfile

from . import config, e2

DAILY = 24 * 3600
RETRY = 15 * 60
current = None


def _start_later(timer, seconds):
    start = getattr(timer, "startLongTimer", None)
    if start is not None:
        start(seconds)
    else:
        timer.start(int(seconds * 1000), False)


def enabled():
    return not os.path.exists(os.path.join(config.BASE_DIR, "updates.disabled"))


def toggle():
    marker = os.path.join(config.BASE_DIR, "updates.disabled")
    if enabled():
        with open(marker, "w"):
            pass
    else:
        os.unlink(marker)
        if current and not current.stage:
            _start_later(current.timer, 60)


def session_start(reason, session=None, **kwargs):
    global current
    if current:
        current.stop()
        current = None
    if reason == 0 and session is not None:
        from Components.Console import Console
        from enigma import eTimer
        current = Updater(session, eTimer(), Console())
        _start_later(current.timer, 60)


class Updater:
    def __init__(self, session, timer, console):
        self.session = session
        self.timer = timer
        self.console = console
        self.stage = None
        self.opened = False
        self.installing = False
        self.manual = None
        self.timer.callback.append(self.check)

    def stop(self):
        self.timer.stop()
        self.session = None
        self.manual = None

    def busy(self):
        return (not self.session or (self.manual is None and (self.opened or not enabled()))
                or os.path.exists(config.SCAN_LOCK)
                or e2.is_recording(self.session.nav))

    def finish(self, delay, result):
        if self.stage:
            self.stage.cleanup()
            self.stage = None
        self.installing = False
        if self.session and enabled():
            _start_later(self.timer, delay)
        callback, self.manual = self.manual, None
        if callback:
            callback(result)

    def check(self, callback=None):
        if self.stage:
            if callback:
                callback("busy")
            return
        self.manual = callback
        try:
            if self.busy():
                self.finish(RETRY, "busy")
                return
            self.stage = tempfile.TemporaryDirectory(prefix="abertis-update-")
            self.console.ePopen(("/bin/sh", "sh", "/usr/lib/abertisscanner/installer.sh",
                                 "--stage", self.stage.name), self.downloaded)
        except Exception as exc:
            print("[Abertis] Update check:", exc)
            self.finish(RETRY, "error")

    def downloaded(self, output, code, extra):
        print("[Abertis] Update check:", output.strip())
        try:
            path = os.path.join(self.stage.name, "scanner.ipk")
            if self.busy():
                self.finish(RETRY, "busy")
            elif code:
                self.finish(RETRY, "error")
            elif not os.path.isfile(path):
                self.finish(DAILY, "latest")
            else:
                self.installing = True
                self.console.ePopen(("/usr/bin/opkg", "opkg", "install", path), self.installed)
        except Exception as exc:
            print("[Abertis] Update deferred:", exc)
            self.finish(RETRY, "error")

    def installed(self, output, code, extra):
        print("[Abertis] Update install:", output.strip())
        notify = not code and self.session and self.manual is None
        self.finish(RETRY if code else DAILY, "error" if code else "installed")
        if notify:
            from .language import tr
            from Screens.MessageBox import MessageBox
            from Tools.Notifications import AddNotification
            AddNotification(MessageBox, "Abertis / T2Mi Scanner\n" + tr("Update installed. Restart the GUI."),
                            type=MessageBox.TYPE_INFO, timeout=12)
