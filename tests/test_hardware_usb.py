import csv
import time

import pytest

from backend.services.hardware import HardwareMonitor, SEPARATOR, parse_block
from twinguard.detection.process_residual import DigitalTwinShadowModel


NORMAL = ["Distance: 25.0 cm", "Water Level: 20%", "Float Switch: normal",
          "Pump: ON", "Status: OK"]
FAULT = ["Ultrasonic: SENSOR ERROR", "Float Switch: TRIGGERED", "Pump: OFF",
         "Status: FLOAT SAFETY: tank too full"]


def test_parser_requires_one_complete_firmware_block():
    assert parse_block(NORMAL)["level_pct"] == 20
    assert parse_block(FAULT)["level_pct"] is None
    assert parse_block(FAULT)["float_triggered"]
    assert parse_block(NORMAL[1:]) is None
    assert parse_block([*NORMAL[:1], "Water Level: 105%", *NORMAL[2:]]) is None


def test_serial_framing_survives_partial_reads(tmp_path):
    monitor = HardwareMonitor(tmp_path, 10)
    chunks = iter(("\r\n".join([SEPARATOR, *NORMAL, SEPARATOR, "", SEPARATOR, *FAULT,
                                SEPARATOR, ""])).encode("ascii"))

    class Port:
        in_waiting = 1

        def read(self, size):
            value = next(chunks, None)
            if value is None:
                monitor.stop_event.set()
                return b""
            return bytes([value])

    monitor.read_port(Port(), "hardware-test")
    assert monitor.snapshot()["latest"]["pump_on"] is False
    with (tmp_path / "hardware-test.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [r["level_pct"] for r in rows] == ["20", ""]
    assert rows[-1]["status"] == "FLOAT SAFETY: tank too full"


def test_prediction_uses_previous_pump_and_resets_after_fault_or_gap(tmp_path):
    monitor = HardwareMonitor(tmp_path, 10)
    monitor.model = DigitalTwinShadowModel(pump_inflow_rate=3, gravity_outflow_rate=0,
                                            leak_outflow_rate=1, residual_threshold=10)
    now = time.monotonic()
    on = parse_block(NORMAL)
    monitor.record(on, now, "test")
    monitor.record(dict(on, level_pct=50, pump_on=False), now + 1.5, "test")
    assert monitor.latest["predicted_pct"] == pytest.approx(23)
    assert monitor.latest["residual_pp"] == pytest.approx(27)
    assert monitor.latest["residual_alert"]
    monitor.record(on, now + 2.5, "test")
    assert monitor.latest["predicted_pct"] == pytest.approx(22)
    monitor.record(parse_block(FAULT), now + 3, "test")
    monitor.record(on, now + 4, "test")
    assert monitor.latest["residual_pp"] is None
    monitor.record(on, now + 12, "test")
    assert monitor.latest["predicted_pct"] is None
