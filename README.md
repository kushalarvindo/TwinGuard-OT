# TwinGuard-OT

TwinGuard runs a water tank simulator on your laptop. A Python backend runs the tank, its controller and the detection model. A React dashboard displays their readings. If you have the team’s ESP32, the same dashboard can also show the physical tank over USB. Start with the simulator so you can check the software before connecting any hardware.

[Download the Word setup and demo guide](docs/TwinGuard-OT-Team-Guide.docx) · [Team-tested sketch](firmware/watertanksimulation/watertanksimulation.ino) · [Untested alternative](firmware/ideal_version/ideal_version.ino)

## Set up a Windows laptop

### Install the tools once

Use Git for Windows, 64-bit Python 3.13 with the Python launcher, and Node.js 24 with npm. Open PowerShell after installation. These commands should print version numbers.

```powershell
git --version
py -3.13 --version
node --version
npm.cmd --version
```

### Get the repository and install its dependencies

Open PowerShell in the folder where you keep college projects. Run these commands once. Keep this window open in the resulting TwinGuard-OT folder. This is the project root, where requirements.txt and the frontend folder sit side by side.

```powershell
git clone https://github.com/kushalarvindo/TwinGuard-OT.git
cd TwinGuard-OT
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt "pymodbus==3.15.0" "scikit-learn==1.8.0"
npm.cmd --prefix frontend ci
```

The pinned library versions above match the protocol library and machine learning library used in the tested environment. The virtual environment keeps them local to this checkout. npm installs the versions recorded in frontend/package-lock.json. If you already cloned the repo, open your checkout and run git pull --ff-only before installing updates.

## Start and stop the dashboard

### Terminal A runs the backend

From the project root, run the following command. Leave it running. The backend starts the simulator, virtual controller, local Modbus server, database and detector together.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Wait for “Application startup complete.” Open http://127.0.0.1:8000/api/system/status to see the subsystem states, or http://127.0.0.1:8000/docs for the API reference. The virtual Modbus server normally listens on 127.0.0.1:5020.

### Terminal B runs the dashboard

Open a second PowerShell window in the same project root. An easy way is to open the folder in File Explorer, type powershell in its address bar and press Enter.

```powershell
npm.cmd --prefix frontend run dev
```

Open the Local address printed by Vite, usually http://localhost:5173. Choose Tank overview. Look for “Receiving readings” and two percentages. The first is the simulator’s tank level. The second is the sensor reading sent to the simulated controller. Open Digital twin to see the model residual, the absolute gap between the predicted level and the sensor reading.

### Close and restart

Press Ctrl+C in Terminal B and then Terminal A. Shutting down the dashboard ends monitoring on the laptop. A separately powered ESP32 continues running its own controller. For the next session, repeat the two startup commands. After pulling dependency changes, repeat the install commands first.

## Connect the physical tank

### Identify the board and sketch

Use the team-tested sketch for the first USB demo. Both sketches are included in the repository under firmware, each in its own Arduino sketch folder. If the board already runs the tested sketch, connect it directly. For a board that needs flashing, open firmware/watertanksimulation/watertanksimulation.ino in Arduino IDE, install the esp32 board package by Espressif Systems, select the board profile that matches your board and its USB port, then upload. Disconnect the pump battery during firmware changes and the initial float check.

### Find the USB port

Use a USB data cable. From the project root run the command below before and after plugging in the board. Look for the newly appearing USB serial device. Bluetooth COM ports may already be listed.

```powershell
.\.venv\Scripts\python.exe -m serial.tools.list_ports -v
```

If you open Arduino Serial Monitor to identify the sketch, select 115200 baud. Close Serial Monitor before starting the receiver. Only one program should own the port.

### Start USB monitoring

Stop Terminal A with Ctrl+C if the backend is running. In that same window replace COM7 with the port you found, then start the backend again. Terminal B can stay open.

```powershell
$env:TWINGUARD_SERIAL_PORT = "COM7"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Select Physical tank (USB). Wait for “Receiving USB readings.” Check the sensor distance, water level, relay command and firmware status. With the pump battery disconnected, lift the float. For the tested mounting and polarity, expect Triggered and an Off command. Verify the transition on your rig before powering the pump. Keep the sensor, board and laptop dry. Both sketches use GPIO 16 for trigger, 18 for echo through the voltage divider, 27 for the float and 26 for the relay.

## If the ideal sketch is installed

### Identify it by its serial output

The tested sketch prints Float Switch: normal or Float Switch: TRIGGERED. The alternative sketch in firmware/ideal_version prints Float Switch: normal (bottom) or Float Switch: FULL (top). It can also print an extra MISMATCH line. The alternative is supplied as an untested reference; its filename in the repo follows the Arduino folder naming convention.

### What happens when you open the dashboard

Both sketches run locally and print at 115200 baud. The current USB reader accepts complete blocks in the tested format. It discards the ideal sketch’s different float labels, even on a normal cycle. On a fresh backend session the port can open successfully while the physical page keeps waiting, values stay blank and no hardware CSV is created. If there were earlier valid samples, a last reading or prior log can remain visible. The simulator can continue showing activity independently.

### Why the choice matters for the pump

Both versions start filling at or below 30%. The tested version stops at 80% and treats LOW on the float pin as full. The alternative raises the ultrasonic cutoff to 98% and treats HIGH as full. At 85% with the float interpreted as normal, a running pump stops under the tested sketch and keeps running under the alternative. Both sketches stop after five consecutive invalid measurement cycles and enforce a five-minute maximum run followed by a one-minute cooldown after a timeout.

### Return to the supported demo

With the pump battery disconnected, use Serial Monitor to identify the running sketch and check the float at both positions. If the team wants the supported USB demo, upload the tested sketch, repeat the float check, close Serial Monitor and reopen Physical tank (USB). Keeping the ideal firmware would require a reader update for its labels and optional mismatch line, followed by a bench check of its reversed float interpretation and higher cutoff. Changing the COM port or baud rate cannot fix that format difference.

## Calibrate and collect evidence

### Measure the tank before enabling prediction

Confirm that the firmware’s empty and full distances match the ultrasonic sensor mounting. Both delivered sketches use 30 cm for empty and 5 cm for full. A mounting change affects every displayed percentage. Once the team has verified local control, time a normal rise with the pump on and a fall with the pump off. Divide each change in percentage points by its duration in seconds.

For example, a rise from 30% to 50% over 20 seconds gives a net fill rate of 1.0 percentage point per second. A tank that holds its level with the pump off has a drain rate of zero. Substitute your measured values below in Terminal A. Keep the USB port variable set, stop the backend and restart it.

```powershell
$env:TWINGUARD_FILL_RATE = "1.0"
$env:TWINGUARD_DRAIN_RATE = "0"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

### Read and export the result

The first valid reading initializes the hardware model. The next valid reading gives a prediction based on elapsed time and the previous pump command. A sensor fault or a gap longer than four seconds restarts initialization. The hardware page flags a residual greater than the configured threshold, normally 10 percentage points. A reading of 64% against a prediction of 52% gives a 12-point residual. Check calibration and sensor behavior when interpreting a discrepancy.

Select Download hardware readings (CSV) on the physical page. The backend writes data/results/hardware-<session-id>.csv after the first accepted sample. It records timestamps, distance, level, float state, pump command, controller status, prediction, residual and residual flag. A sensor error leaves distance and level blank. The pump field is the relay command; observing actual water flow is a separate bench check.

### Walk through a review

Show Tank overview and Digital twin for simulated process behavior, Sensor readings for time traces, Alerts for grouped simulator incidents, and Modbus monitor for the virtual register map. Use Process analytics, Evaluation and Datasets & export for recorded results, and System health for subsystem states. The lab and experiment screens belong to the simulation. Switch explicitly to Physical tank (USB) for the real board, demonstrate the float response, then save that session’s CSV. The USB link carries readings from the board; the physical sketches have no Wi-Fi or Modbus implementation.

## Troubleshoot and verify

### The browser opens but readings do not arrive

Check Terminal A for startup errors and visit http://127.0.0.1:8000/api/system/status. Vite forwards API and WebSocket traffic to port 8000. If a previous copy owns port 8000 or 5020, stop that project process before restarting Terminal A. If Vite selects a different browser port, use the URL it prints.

### The USB page shows waiting or an error

Visit http://127.0.0.1:8000/api/hardware. Disabled means the backend started without a port. Set the port in Terminal A and restart it. For access denied, close Arduino Serial Monitor and other serial tools. For a missing device, check the data cable, USB port and board driver, then list ports again. For a port that opens but produces no complete reading, compare the float line with the two formats in this guide. Stale means the last complete sample is over four seconds old.

### The measured level is blank or prediction is missing

“Sensor unavailable” means the board reported an ultrasonic error. Inspect the sensor mounting, target, wiring and echo divider. A valid distance and level with an empty prediction usually means calibration is unset, or the model is waiting for its second valid sample. To return to simulation-only startup, close Terminal A and open a fresh PowerShell window without the USB environment settings.

### Check your checkout

Run the production frontend build and the USB regression tests from the project root. The USB tests use sample frames, so a teammate can check the parser and prediction logic before the rig arrives.

```powershell
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m pytest -q tests/test_hardware_usb.py
```

For the wider simulator and detector checks, also run the files below. Recorded data in data/results and the local SQLite database at data/twinguard.db survive a normal shutdown. Save your own hardware CSV with the firmware version and calibration values when sharing demo results.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_tank.py tests/test_plc.py tests/test_detection.py tests/test_anomaly_episodes.py tests/test_modbus.py
```


## Project references

[Architecture](docs/architecture.md) · [Detection](docs/detection.md) · [Virtual register map](docs/modbus_map.md) · [Configuration](config/config.yaml)
