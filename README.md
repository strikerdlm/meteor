# Meteor

Plan a weather satellite pass, reserve a receiver and inspect the resulting images from one local console. Meteor runs a Python service with FastAPI, Skyfield and SQLite. The interface uses TypeScript, React and Three.js. Prediction works without radio hardware.

## Start the console

Install Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and Node.js 22.13+ or 24 LTS. Run these commands from the repository root on Windows, macOS or Linux.

```sh
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run meteor-auto --config configs/config.example.yaml serve
```

Open [the station](http://127.0.0.1:8000) or [the API reference](http://127.0.0.1:8000/docs). A wheel built **after** the frontend build includes the console. Install that wheel with pip and run `meteor-auto serve` without Node.js.

The example station is Bogotá at 4.711° N, 74.0721° W and 2,640 m. Copy [the example](configs/config.example.yaml) to `configs/config.yaml`, adjust the receiver and paths, then supply `--config configs/config.yaml`. With no file argument the CLI uses built-in defaults plus environment overrides.

### Your first pass

1. Open the station name to set coordinates and a display time zone. Use **Filters** to choose the receiving band, minimum peak elevation and horizon mask. These preferences stay in the browser. The headless scheduler reads its own configuration.
2. Select a pass. Drag the globe or use the arrow keys. In **Pass details**, move through the contact to read azimuth, elevation, slant range, altitude and predicted Doppler. Export the samples to CSV for analysis. The globe previews the selected pass with illustrative light and cloud cover.
3. Open **Schedule capture** to preview the command, timing margins, receiver and frequency. Previewing never starts the radio. Confirm only when the receiver is configured. Keep Meteor running. Cancel queued jobs under **Schedule**.
4. Open **Recordings** to inspect recent jobs, download products and check the SatDump log. To reprocess a file, put a copy in `recordings/` and choose **Decode file**. The CLI also accepts an explicit local path.

## Receiver profiles

| Spacecraft | Mode | Starting configuration |
| --- | --- | --- |
| METEOR-M 2-3 and 2-4 | LRPT | RTL-SDR at 1.024 MS/s, 137.900 MHz, 72 ksym/s |
| MetOp-B and MetOp-C | AHRPT | Airspy at 6 MS/s, 1701.300 MHz, L-band antenna |
| Archived NOAA-15, 18 and 19 | APT | Recorded mono audio WAV and the correct spacecraft number |

Check the actual transmission mode and your receiver's supported rates. METEOR also offers 137.100 MHz and the 80 ksym/s decoder as independent choices. Pass visibility cannot establish that a transmitter is on. Live tuning is fixed. The Doppler readout is a prediction. NOAA retired the [POES constellation](https://www.nesdis.noaa.gov/news/legacy-orbit-noaa-decommissions-the-poes-satellite-constellation) in 2025.

Install [SatDump](https://github.com/SatDump/SatDump/releases) separately for capture or decoding. Set `satdump.path` if it is outside PATH. Use `cli: v1` for the published 1.2.2 syntax. Use `cli: v2` for builds exposing `satdump legacy live` and `satdump pipeline`. Check your build before unattended operation. Bias power defaults to off.

## Command line

```sh
uv run meteor-auto --band all list-passes --hours 48
uv run meteor-auto --min-elev 30 list-passes --json
uv run meteor-auto --config configs/config.yaml run --dry-run
uv run meteor-auto inspect recordings/meteor.cadu
uv run meteor-auto decode recordings/meteor.cadu
uv run meteor-auto decode recordings/pass.cs16 --samplerate 1024000
uv run meteor-auto decode recordings/archive.wav --pipeline noaa_apt --noaa 18
```

**Unattended capture** starts with `uv run meteor-auto --config configs/config.yaml run`. This continuously reserves eligible passes. Use `serve` to operate the local console and execute reserved jobs. Run one station per receiver with a single configuration and cache directory. See the [systemd example](systemd/meteor-auto.service).

## Upgrading from 0.1

The Streamlit application and dependency have been removed. Back up any private `scripts/configs/config.yaml`, caches and logs before upgrading an old checkout. Move station settings into the ignored `configs/config.yaml`. Run the console commands above. The old YAML keys and environment overrides remain supported. Unknown keys, invalid values and missing explicit files now raise errors.

The minimum Python version is 3.11. The internal Python modules changed. Use the CLI or HTTP API for integrations. The service now reads validated CelesTrak GP JSON by default. To use a recent local JSON or checksummed TLE file offline, set `paths.elements`. A fresh checkout contains no operational orbits or simulated passes.

- [Operation, configuration and recovery](docs/operations.md)
- [Forecasting, decoder behavior and research sources](docs/methods.md)
- [Development, tests and packaging](CONTRIBUTING.md)
- [Asset sources and credits](docs/assets.md)
