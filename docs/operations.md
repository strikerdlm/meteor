# Running a station

## Configuration

Use an explicit YAML file or JSON mapping with the keys in [config.example.yaml](../configs/config.example.yaml). Relative paths start at the current working directory. Precedence runs from CLI flags to process environment to dotenv to the configuration file to built-in defaults. `--env path` selects a dotenv file. Existing environment variables win. Global CLI options precede the subcommand.

Every name below takes the prefix `METEOR_AUTO_`.

| Variables | Meaning |
| --- | --- |
| `STATION`, `LAT`, `LON`, `ALT_M` | Name, decimal degrees north and east, altitude in metres |
| `LOOKAHEAD_H`, `MIN_ELEV_DEG`, `HORIZON_DEG` | 1–168 hours, 0–90° peak filter and 0–45° horizon |
| `BAND` | `lrpt`, `hrpt` for MetOp AHRPT, or `all` |
| `FREQ_PRIMARY_HZ`, `FREQ_BACKUP_HZ` | METEOR LRPT tuning presets |
| `GAIN_DB`, `SAMPLERATE_SPS`, `BIAS_TEE` | RTL-SDR gain, sample rate and receiver bias setting |
| `SATDUMP_PATH`, `SATDUMP_CLI` | Executable and syntax family |
| `CACHE_DIR`, `OUTPUTS_DIR`, `LOGS_DIR`, `RECORDINGS_DIR` | Writable state, run outputs, service logs and input directory |
| `ELEMENTS` | Local elements file. Disables online GP retrieval |

Use an IANA name such as `America/Bogota` for `timezone`. The overview clock, countdown reference, reservation windows and logs use UTC. The table and detail view can display local time. The station name is a label. Changing coordinates does not geocode or move a physical receiver.

The browser may change observer and forecast inputs, select predefined decoder profiles and submit jobs. Edit executable paths, gain, sample rates, oscillator correction, bias, automatic gain control, timing margins and other receiver parameters in the operator configuration. Check equipment compatibility before enabling bias power. The configuration also accepts the legacy optional `satdump.http_bind` for SatDump metrics. Leave it unset unless needed.

## Local API

The console is a single-user local application. It binds to 127.0.0.1. There is no multi-user authentication. Keep it off public networks and use trusted input recordings. If the station runs on another machine, an SSH local forward can preserve the same loopback host and port. Serve one instance per station. Both workers and reservation history are keyed by the cache directory.

All mutations and forecast requests require the header `X-Meteor: 1` and JSON bodies where applicable. Use the same browser origin as the station. Run the API from a supported browser or a local client. The schema is available at [openapi.json](http://127.0.0.1:8000/openapi.json).

| Request | Result |
| --- | --- |
| GET `/api/station` | Defaults, server time, receiver profile and executable availability |
| POST `/api/forecast` | Passes, warnings and a short-lived forecast ID. Supply the plan returned by the station |
| POST `/api/preview` | Dry-run command for a forecast ID, pass ID and profile |
| POST `/api/captures` | Reserve the same selection |
| GET `/api/jobs` | Pending jobs and the last 100 other entries by planned start |
| DELETE `/api/jobs/{id}` | Cancel a queued job |
| GET `/api/recordings` | Supported nonempty files directly in the inbox |
| POST `/api/decodes` | Queue an inbox ID, pipeline and format-dependent settings |
| GET `/api/jobs/{id}/files` | Product list |
| GET `/api/jobs/{id}/file?name=...` | Open a listed image or download a file |
| GET `/api/logs` | Last 20,000 bytes of the station log |

A minimal Python dry run against a running station uses the following calls.

```python
import httpx

with httpx.Client(base_url="http://127.0.0.1:8000/api/", headers={"X-Meteor": "1"}, timeout=35) as api:
    plan = api.get("station").raise_for_status().json()["plan"]
    result = api.post("forecast", json=plan).raise_for_status().json()
    for event in result["passes"][:1]:
        target = {"forecast": result["id"], "pass_id": event["id"], "profile": "primary"}
        print(api.post("preview", json=target).raise_for_status().json())
```

Forecast selections expire after ten minutes or eviction from the 32 most recent requests. Refresh the forecast if a selection expires. Only server-computed windows and known receiver profiles can be scheduled. Profiles are `primary`, `backup` for the second frequency, `fallback` for the alternate decoder, and `alternate` for both. AHRPT only supports its primary profile.

## Reservations and recovery

- SQLite serializes the reservation check and write. Overlap includes pre-roll and post-roll, by default 120 and 60 seconds. The receiver worker and offline worker each hold a separate operating-system lock. Avoid pointing independent caches at the same radio.
- A queued pass survives a normal restart. After AOS, a late start uses only time remaining to LOS plus the post-roll. A job still queued at LOS becomes missed. A worker that inherits a running entry marks it interrupted. Check for orphaned SatDump processes after a forced termination or power failure.
- The headless `run` loop checks every five minutes for passes starting within 45 minutes. It considers higher peaks first in each batch and preserves prior reservations. Two failed attempts for a METEOR target trigger an alternate profile on the next automatic opportunity. A manual reservation always uses the selected profile.
- A manual reservation stores its original geometry times and profile. Cancel and rebook if a new forecast changes a long-range prediction. Changes to configuration can affect queued work when the service restarts.
- Use `paths.recordings` for CADU, soft symbols (`.s`, `.soft`), raw IQ (`.cs16`, `.cf32`, `.cs8`, `.cu8`) or NOAA APT audio WAV. For raw IQ, provide the actual sample rate. For NOAA, select 15, 18 or 19 and, when known, provide the start time as Unix seconds. Projection also depends on historical elements in SatDump.
- A station job writes into its own UTC-stamped folder with a random suffix. Inspect `satdump.log`, `request.json`, completed process summaries in `result.json` and nested products. For direct CLI file decoding, inspect the printed output path. Service logs rotate. Keep enough disk space for recordings and products. The station does not delete old captures.

## Linux service

The [example unit](../systemd/meteor-auto.service) runs automatic reception, which will access the configured radio. Provision the meteor account with device access, install the package at the specified path, configure SatDump and edit the absolute paths first. Test as the service user with `run --dry-run`. Then install the unit in `/etc/systemd/system/`, run `systemctl daemon-reload`, and enable it with `systemctl enable --now meteor-auto`. Check `journalctl -u meteor-auto`. For a manual station replace the final `run` with `serve` and install a wheel containing the console.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No orbital data | Clock, outbound HTTPS, recent GP data and the configured local file. A failed online fetch enters a two-hour cooldown. |
| No passes | Increase lookahead or lower the minimum peak and horizon. Check west longitudes have a negative sign. |
| Preview only | Confirm `satdump.path` resolves in the service environment. An executable check cannot verify attached hardware. |
| Frames but no images | Inspect logs, frequency, symbol rate and VCDU diagnostics. Try reprocessing the saved CADU with the correct decoder. |
| Blank globe | Enable WebGL 2. Timing, scheduling and the pass table remain available without it. |
| JSON landing page | Build the frontend before building the wheel or restart the source server after `npm --prefix frontend run build`. |

## Inspect a decode

Open a finished job in **Recordings**. The console shows up to eight products per page, the final 12 SatDump lines (bounded to 4 KiB), original dimensions and any available frame counters by virtual channel. A frames-only run has no image diagnosis. Counter changes cannot establish bit error rate or identify a faulty component.

Use **Zoom** to inspect the outlined region and open the original product for a full-resolution check. Local triage uses the grayscale preview. A standard deviation below 3 on a 0–255 scale flags a nearly uniform image or third. At least 80% of pixels at 0–2 or 253–255 triggers a clipping check, and three row-mean jumps above 40 in one third trigger a band check. Natural scenes can meet these thresholds. Keep the decoder result separate from your assessment. The local preview reads the first frame of PNG, JPEG, TIFF or WebP files up to 64 MiB and 32 megapixels. Larger or unreadable files remain available for download.

For another decode, keep the original folder and choose **Decode file**. New runs record SHA-256 fingerprints of the input recording or a captured stream in their own output directory. **Same recording** only lists completed comparisons with a shared fingerprint among the last 100 finished jobs. Old results without fingerprints still display locally. Keep originals and fingerprints together. A matching timestamp or filename is insufficient.

Record an **Operator review** for each relevant image. **Export review** saves the current run's decisions, reviewed file names, preview hashes, flags, optional findings and frame evidence locally. It omits pixels and log text. Treat the file names as private. Export before closing the dialog or switching to a different comparison. No verdict changes the queue or starts a decoder.

### Optional image review

Set `OPENAI_API_KEY` in the station server environment only. Keep the console on loopback. Choose **Prepare vision review** for one thumbnail. A fresh RGB PNG contains no EXIF, file name, station metadata or decoder text. Inspect visible pixels for burned-in labels and identifiable locations. Select tiles to conceal them. Verify the exact image, check the authorization box, then choose **Send thumbnail**. Editing the mask clears approval. The server recomputes the preview hash and rejects changed pixels. Only the approved thumbnail and fixed instructions go to the OpenAI Responses API with storage disabled. Each submission may incur charges. The application validates the closed defect and region vocabulary, maps the result to the local file and ignores refusals and incomplete responses. Local checks, downloads and comparisons work without credentials or network access.
