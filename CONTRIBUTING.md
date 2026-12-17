# Development

Use Python 3.11+, uv and Node 24 LTS. Install from the committed lockfiles. Keep credentials, YAML overrides, logs, orbits, IQ recordings, SQLite files and decoded data outside version control.

```sh
uv sync --locked
npm --prefix frontend ci
uv run ruff check meteor_auto tests scripts
uv run ruff format --check meteor_auto tests scripts
uv run pytest -q
npm --prefix frontend run check
npm --prefix frontend run build
```

For development, run `uv run meteor-auto serve` from the repository root and `npm --prefix frontend run dev` separately. Vite proxies API requests to 127.0.0.1 on port 8000. Keep the local browser origin and Host header aligned.

Run the browser suite from `frontend/`.

```sh
npx playwright install chromium
npm test
```

The Playwright fixture boots a real FastAPI server on port 8897 with a fixed clock, a fresh temporary queue and a simulated SatDump boundary. Set `METEOR_TEST_BROWSER=chrome` to use an installed Chrome. The tests cover the globe, pass samples, CSV export, receiver preview, reservations, cancellation, archive queue, mobile layout and filter persistence. The Python suite covers fixed-epoch propagation, malformed data, retries, file boundaries, queue concurrency, command generation and subprocess handling.

Build the frontend before `uv build --wheel`. The wheel includes `meteor_auto/static` when that directory is present. An installation built without static files still supports the headless commands and API. To update dependencies, regenerate the corresponding lockfile and rerun both suites. CI checks Linux and Windows Python builds and a Linux browser and wheel build. Workflow permissions are read-only and external actions are pinned by commit.

## Validation boundaries

A dry run verifies planned arguments. A recording decode tests the installed decoder. A hardware test also requires an appropriate antenna, a supported SDR and a real contact. Report these separately in reviews. For a live test, record the orbit epoch, receiver profile, software version, start and end times, SatDump exit status, frame diagnostics and representative product dimensions. Share only data approved for publication.
