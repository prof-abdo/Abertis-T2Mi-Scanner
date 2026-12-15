"""One continuous DVB audio stream per lock, independent of ServiceApp."""
import math
import struct
import subprocess
import threading
import time


def chime():
    """Rising pair of 100 ms notes with a 50 ms gap, 48 kHz stereo."""
    tone = bytearray()
    for frequency in (640, 1080):
        if tone:
            tone.extend(bytes(9600))
        for i in range(4800):
            fade = min(1, i / 240, (4799 - i) / 240)
            sample = int(2300 * math.sin(2 * math.pi * frequency * i / 48000) * fade)
            tone.extend(struct.pack("<hh", sample, sample))
    return bytes(tone)


class DvbTone:
    def __init__(self, period):
        self.period = period
        self.stopped = threading.Event()
        self.process = subprocess.Popen([
            "gst-launch-1.0", "-q", "fdsrc", "fd=0", "!", "rawaudioparse",
            "format=pcm", "pcm-format=s16le", "sample-rate=48000",
            "num-channels=2", "!", "dvbaudiosink",
        ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        self.worker = threading.Thread(target=self.stream, daemon=True)
        try:
            self.worker.start()
        except Exception:
            self.stop()
            raise

    def blocks(self):
        # 50 ms of stereo PCM per block. Prime HDMI before the first pulse.
        quiet = bytes(9600)
        for _ in range(8):
            yield quiet
        tone = chime()
        pulse = [tone[i:i+9600] for i in range(0, len(tone), 9600)]
        while True:
            yield from pulse
            elapsed = len(pulse)
            while elapsed < round(self.period * 20):
                yield quiet
                elapsed += 1

    def stream(self):
        try:
            with self.process.stdin as pipe:
                deadline = time.monotonic()
                for block in self.blocks():
                    if self.stopped.is_set():
                        break
                    pipe.write(block)
                    pipe.flush()
                    deadline += .05
                    if self.stopped.wait(max(0, deadline - time.monotonic())):
                        break
        except (OSError, ValueError):
            pass

    def stop(self):
        self.stopped.set()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=.15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
