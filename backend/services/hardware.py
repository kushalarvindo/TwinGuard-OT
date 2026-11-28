"""Read-only USB telemetry from watertanksimulation.ino."""
import csv
import math
import os
import re
import threading
import time
from pathlib import Path
from uuid import uuid4

from twinguard.detection.process_residual import DigitalTwinShadowModel

BLOCK = re.compile(
    r"(?:Distance: ([0-9]+[.][0-9]+) cm\nWater Level: ([0-9]{1,3})%|Ultrasonic: SENSOR ERROR)\n"
    r"Float Switch: (TRIGGERED|normal)\nPump: (ON|OFF)\nStatus: ([^\n]{1,100})"
)
SEPARATOR = "--------------------------"
STALE_SECONDS = 4


def parse_block(lines):
    match = BLOCK.fullmatch("\n".join(lines))
    if match is None:
        return None
    distance, level, switch, pump, status = match.groups()
    if level is not None and int(level) > 100:
        return None
    return dict(distance_cm=float(distance) if distance else None,
                level_pct=int(level) if level else None, float_triggered=switch == "TRIGGERED",
                pump_on=pump == "ON", status=status)


class HardwareMonitor:
    def __init__(self, results: Path, threshold: float):
        self.port = os.getenv("TWINGUARD_SERIAL_PORT", "").strip()
        self.results = results
        self.threshold = threshold
        self.model = None
        self.previous = None
        self.stop_event = threading.Event()
        self.worker = None
        self.lock = threading.Lock()
        self.state = "disabled" if not self.port else "waiting"
        self.message = ""
        self.latest = None
        self.last_seen = None
        self.log_id = None

    def start(self):
        if not self.port:
            return
        try:
            import serial
            fill = os.getenv("TWINGUARD_FILL_RATE", "").strip()
            if fill:
                net_fill = float(fill)
                drain = float(os.getenv("TWINGUARD_DRAIN_RATE", "0"))
                if not math.isfinite(net_fill + drain) or net_fill <= 0 or drain < 0:
                    raise ValueError("Use a positive net fill rate and a nonnegative drain rate.")
                self.model = DigitalTwinShadowModel(pump_inflow_rate=net_fill + drain,
                    gravity_outflow_rate=0, leak_outflow_rate=drain, residual_threshold=self.threshold)
        except (ImportError, ValueError) as exc:
            self.state, self.message = "error", str(exc)
            return
        self.worker = threading.Thread(target=self.run, args=(serial.Serial,), daemon=True)
        self.worker.start()

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join()

    def snapshot(self):
        with self.lock:
            state = self.state
            if state == "live" and time.monotonic() - self.last_seen > STALE_SECONDS:
                state = "stale"
            return dict(state=state, port=self.port, message=self.message, latest=self.latest,
                        calibrated=self.model is not None, threshold=self.threshold, log_id=self.log_id)

    def run(self, open_port):
        log_id = "hardware-" + uuid4().hex
        while not self.stop_event.is_set():
            try:
                with open_port(self.port, 115200, timeout=0.3) as port:
                    self.previous = None
                    with self.lock:
                        self.state, self.message = "waiting", ""
                    self.read_port(port, log_id)
            except OSError as exc:
                with self.lock:
                    self.state, self.message = "error", str(exc)
                self.stop_event.wait(2)

    def read_port(self, port, log_id):
        buffer = b""
        lines = None
        while not self.stop_event.is_set():
            buffer += port.read(min(1024, port.in_waiting or 1))
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                line = raw.rstrip(b"\r").decode("ascii", errors="replace")
                if line == SEPARATOR:
                    reading = parse_block(lines or [])
                    if reading is not None:
                        self.record(reading, time.monotonic(), log_id)
                    lines = []
                elif line == "WATER LEVEL CONTROLLER STARTED":
                    lines = None
                    self.previous = None
                elif lines is not None:
                    if len(lines) >= 5 or len(line) > 128:
                        lines = None
                    else:
                        lines.append(line)
            if len(buffer) > 256:
                buffer = b""
                lines = None

    def record(self, reading, now, log_id):
        level = reading["level_pct"]
        predicted = residual = None
        alert = None
        if self.model and level is not None:
            if self.previous and now - self.previous[0] <= STALE_SECONDS:
                last_time, last_pump = self.previous
                predicted, residual, alert = self.model.step(int(last_pump), 0, now - last_time, level)
            else:
                self.model.reset(level)
            self.previous = (now, reading["pump_on"])
        else:
            self.previous = None
        sample = dict(timestamp=time.time(), **reading, predicted_pct=predicted,
                      residual_pp=residual, residual_alert=alert)
        path = self.results / (log_id + ".csv")
        with path.open("a", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fieldnames=sample.keys())
            if stream.tell() == 0:
                writer.writeheader()
            writer.writerow(sample)
        with self.lock:
            self.latest, self.last_seen, self.log_id = sample, now, log_id
            self.state, self.message = "live", ""
