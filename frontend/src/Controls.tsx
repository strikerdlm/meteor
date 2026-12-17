import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  CalendarPlus,
  Check,
  ChevronDown,
  ChevronRight,
  RadioTower,
  Settings2,
  X,
} from "lucide-react";
import {
  api,
  date,
  duration,
  message,
  mhz,
  reservation,
  type Forecast,
  type Job,
  type Pass,
  type Plan,
  type Preview,
  type Station,
} from "./api";

export function Dialog({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog
      aria-label={title}
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <article>
        <div className="row">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </article>
    </dialog>
  );
}

export function Metric({
  name,
  children,
}: {
  name: string;
  children: ReactNode;
}) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function Preferences({
  plan,
  station,
  filter,
  zone,
  save,
}: {
  plan: Plan;
  station: Station;
  filter: boolean;
  zone: string;
  save: (p: Plan, z: string) => void;
}) {
  const [draft, set] = useState(plan);
  const [tz, setTz] = useState(zone);
  const [error, setError] = useState("");
  const [factor, setFactor] = useState("0.95");
  const update = (key: keyof Plan["qth"], value: string | number) =>
    set({ ...draft, qth: { ...draft.qth, [key]: value } });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    try {
      date(station.time, tz);
    } catch {
      setError("Enter an IANA time zone, such as America/Bogota.");
      return;
    }
    save(draft, tz);
  };
  return (
    <form onSubmit={submit}>
      {!filter && (
        <>
          <label>
            Station name
            <input
              required
              maxLength={40}
              value={draft.qth.name}
              onChange={(e) => update("name", e.target.value)}
            />
          </label>
          <div className="fields">
            {(["lat", "lon", "alt"] as const).map((k, i) => (
              <label key={k}>
                {["Latitude (°)", "Longitude (°)", "Altitude (m)"][i]}
                <input
                  type="number"
                  required
                  step="any"
                  min={[-90, -180, -500][i]}
                  max={[90, 180, 10000][i]}
                  defaultValue={draft.qth[k]}
                  onChange={(e) => update(k, e.target.valueAsNumber)}
                />
              </label>
            ))}
            <label>
              Table time zone
              <input
                required
                value={tz}
                list="zones"
                onChange={(e) => setTz(e.target.value)}
              />
              <datalist id="zones">
                {Array.from(
                  new Set([
                    "UTC",
                    "America/Bogota",
                    Intl.DateTimeFormat().resolvedOptions().timeZone,
                  ]),
                ).map((z) => (
                  <option key={z}>{z}</option>
                ))}
              </datalist>
            </label>
          </div>
          <p>
            These settings apply to this browser. Previously scheduled captures
            keep their original times.
          </p>
        </>
      )}
      {filter && (
        <>
          <label>
            Antenna and targets
            <select
              value={draft.band}
              onChange={(e) =>
                set({ ...draft, band: e.target.value as Plan["band"] })
              }
            >
              <option value="lrpt">VHF · METEOR LRPT</option>
              <option value="hrpt">L-band · MetOp AHRPT</option>
              <option value="all">Both bands</option>
            </select>
          </label>
          <div className="fields">
            <label>
              Minimum peak (°)
              <input
                type="number"
                step="any"
                required
                min="0"
                max="90"
                defaultValue={draft.min_elev}
                onChange={(e) =>
                  set({ ...draft, min_elev: e.target.valueAsNumber })
                }
              />
            </label>
            <label>
              Horizon mask (°)
              <input
                type="number"
                step="any"
                required
                min="0"
                max="45"
                defaultValue={draft.horizon}
                onChange={(e) =>
                  set({ ...draft, horizon: e.target.valueAsNumber })
                }
              />
            </label>
          </div>
          <p>
            Only passes reaching the minimum peak are listed. The horizon mask
            sets the start and end of usable contact.
          </p>
          {draft.band !== "hrpt" && (
            <details>
              <summary>V-dipole calculator</summary>
              <label>
                Velocity factor
                <input
                  type="number"
                  min=".1"
                  max="1"
                  step=".01"
                  value={factor}
                  onChange={(e) => setFactor(e.target.value)}
                />
              </label>
              <p>
                Each quarter-wave leg at {mhz(station.frequencies.primary)}{" "}
                measures{" "}
                {(
                  (299792458 * Number(factor) * 25) /
                  station.frequencies.primary
                ).toFixed(1)}{" "}
                cm.
              </p>
            </details>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="actions">
        <button className="primary">
          {filter ? "Apply filters" : "Save station"}
        </button>
        <button
          type="button"
          onClick={() => save(station.plan, station.timezone)}
        >
          Reset defaults
        </button>
      </div>
    </form>
  );
}

export function PassTable({
  data,
  plan,
  jobs,
  zone,
  open,
  filters,
  hours,
}: {
  data: Forecast | null;
  plan: Plan;
  jobs: Job[];
  zone: string;
  open: (p: Pass) => void;
  filters: () => void;
  hours: (n: number) => void;
}) {
  return (
    <section className="passes">
      <div className="row listing">
        <h2>Upcoming passes</h2>
        <div className="tools">
          <div className="select">
            <select
              aria-label="Lookahead"
              value={plan.lookahead}
              onChange={(e) => hours(+e.target.value)}
            >
              {Array.from(new Set([6, 12, 24, 48, 72, 168, plan.lookahead]))
                .sort((a, b) => a - b)
                .map((n) => (
                  <option value={n} key={n}>
                    Next {n} h
                  </option>
                ))}
            </select>
            <ChevronDown />
          </div>
          <button onClick={filters}>
            <Settings2 />
            Filters
          </button>
        </div>
      </div>
      <div className="pass-grid headings">
        <span>Satellite</span>
        <span>AOS ({zone === "UTC" ? zone : "local"})</span>
        <span>Duration</span>
        <span>Max elevation</span>
        <span>Downlink</span>
        <span>Status</span>
      </div>
      {data?.passes.map((p) => {
        const job = reservation(jobs, p);
        const height = 8 + p.elevation * 0.25;
        return (
          <button
            key={p.id}
            className="pass-grid pass-row"
            onClick={() => open(p)}
          >
            <span className="satname">
              <svg
                aria-hidden="true"
                viewBox="0 0 44 30"
                fill="none"
                stroke="currentColor"
              >
                <path d="M1 10h13v8H1zM30 10h13v8H30zM5 10v8m5-8v8m24-8v8m5-8v8M1 14h17m8 0h17M18 7h8v13h-8zM20 7V3h4v4m-6 15q4 6 8 0M22 24v4" />
              </svg>
              {p.satellite}
            </span>
            <span title={date(p.aos, zone, true)}>
              {date(p.aos, zone)}
              {plan.lookahead > 24 && (
                <small>{date(p.aos, zone, true).split(",")[0]}</small>
              )}
            </span>
            <span>{duration(p)}</span>
            <span className="angle">
              <svg viewBox="0 0 88 36" aria-hidden="true">
                <path d={"M2 33 Q44 " + (33 - 2 * height) + " 86 33"} />
                <circle cx="44" cy={33 - height} r="4.3" />
              </svg>
              {p.elevation.toFixed(1)}°
            </span>
            <span>{mhz(job?.work.frequency ?? p.frequency)}</span>
            <span className={job ? "ok" : ""}>
              {job
                ? job.status === "running"
                  ? "Capturing"
                  : "Scheduled"
                : "Available"}
            </span>
            <ChevronRight />
          </button>
        );
      })}
      {data?.passes.length === 0 && (
        <p>
          No matching passes. Increase the lookahead or lower the minimum peak.
        </p>
      )}
      {data && (
        <footer>
          {data.source} · {data.passes.length} passes · {zone} ·{" "}
          {date(data.time, zone, true)}
        </footer>
      )}
    </section>
  );
}

export function Detail({
  p,
  zone,
  source,
  job,
  schedule,
  selected,
  seek,
}: {
  p: Pass;
  zone: string;
  source: string;
  job?: Job;
  schedule: () => void;
  selected: number;
  seek: (n: number) => void;
}) {
  const s = p.samples[selected];
  const frequency = job?.work.frequency ?? p.frequency;
  const doppler = Math.round((s.doppler_hz * frequency) / p.frequency);
  const quality =
    p.elevation >= 60
      ? "Excellent"
      : p.elevation >= 40
        ? "Good"
        : p.elevation >= 25
          ? "Fair"
          : "Low";
  function exportTrack() {
    const rows = p.samples.map((point) =>
      [
        point.time,
        point.lat,
        point.lon,
        point.height,
        point.azimuth,
        point.elevation,
        point.range_km,
        frequency,
        Math.round((point.doppler_hz * frequency) / p.frequency),
      ].join(","),
    );
    const csv = [
      "utc,latitude_deg,longitude_deg,altitude_km,azimuth_deg,elevation_deg,range_km,nominal_hz,doppler_hz",
      ...rows,
    ].join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const download = document.createElement("a");
    download.href = url;
    download.download = p.id + ".csv";
    download.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <>
      <p>
        {p.mode} · NORAD {p.norad} · {mhz(frequency)} · {quality} geometry
      </p>
      <dl className="metrics compact">
        <Metric name="Acquisition">{date(p.aos, zone, true)}</Metric>
        <Metric name="Loss of signal">{date(p.los, zone, true)}</Metric>
        <Metric name="Peak elevation">
          {p.elevation.toFixed(1)}° at {date(p.tca, zone)}
        </Metric>
        <Metric name="Duration">{duration(p)}</Metric>
      </dl>
      <h3>Pass preview</h3>
      <div className="chart">
        <svg
          viewBox="0 0 400 100"
          preserveAspectRatio="none"
          aria-label="Predicted elevation over the pass"
        >
          {[0, 30, 60, 90].map((v) => (
            <path key={v} stroke="#303841" d={"M0 " + (95 - v) + " h400"} />
          ))}
          <polyline
            fill="none"
            stroke="var(--orange)"
            strokeWidth="2"
            points={p.samples
              .map((point, i) =>
                [(i * 400) / (p.samples.length - 1), 95 - point.elevation].join(
                  ",",
                ),
              )
              .join(" ")}
          />
          <circle
            cx={(selected * 400) / (p.samples.length - 1)}
            cy={95 - s.elevation}
            r={4}
            fill="white"
          />
        </svg>
        <input
          aria-label="Preview time"
          type="range"
          min="0"
          max={p.samples.length - 1}
          value={selected}
          onChange={(e) => seek(+e.target.value)}
        />
      </div>
      <strong>
        {date(s.time, zone)} · {zone}
      </strong>
      <dl className="metrics compact">
        <Metric name="Azimuth / elevation">
          {s.azimuth.toFixed(1)}° / {s.elevation.toFixed(1)}°
        </Metric>
        <Metric name="Slant range">{s.range_km.toFixed(1)} km</Metric>
        <Metric name="Predicted Doppler">
          {doppler > 0 ? "+" : ""}
          {doppler} Hz
        </Metric>
        <Metric name="Altitude">{s.height.toFixed(1)} km</Metric>
      </dl>
      <p>
        {source} · Orbit epoch {date(p.epoch, "UTC", true)} UTC. The globe shows
        a pass preview with illustrative lighting. Doppler is an estimate for a
        fixed tuner.
      </p>
      <div className="actions">
        <button className="primary" onClick={schedule}>
          <CalendarPlus />
          {job ? "View schedule" : "Schedule capture"}
        </button>
        <button onClick={exportTrack}>Export CSV</button>
      </div>
    </>
  );
}

export function Confirm({
  p,
  forecast,
  done,
}: {
  p: Pass;
  forecast: string;
  done: () => void;
}) {
  const [profile, setProfile] = useState("primary");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    setError("");
    setPreview(null);
    api<Preview>("preview", { forecast, pass_id: p.id, profile })
      .then((result) => {
        if (active) setPreview(result);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, [forecast, p.id, profile]);
  async function submit() {
    setBusy(true);
    try {
      await api("captures", { forecast, pass_id: p.id, profile });
      done();
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }
  return (
    <>
      <h3>{p.satellite}</h3>
      {p.mode === "LRPT" && (
        <label>
          Receiver profile
          <select value={profile} onChange={(e) => setProfile(e.target.value)}>
            <option value="primary">Primary frequency and decoder</option>
            <option value="backup">Backup frequency</option>
            <option value="fallback">Alternate decoder</option>
            <option value="alternate">
              Backup frequency and alternate decoder
            </option>
          </select>
        </label>
      )}
      {preview && (
        <>
          <dl className="metrics compact">
            <Metric name="Start UTC">
              {date(preview.work.start, "UTC", true)}
            </Metric>
            <Metric name="End UTC">
              {date(preview.work.end, "UTC", true)}
            </Metric>
            <Metric name="Frequency">{mhz(preview.work.frequency!)}</Metric>
            <Metric name="Source">
              {p.mode === "LRPT" ? "RTL-SDR" : "Airspy"}
            </Metric>
          </dl>
          <details>
            <summary>Dry run · SatDump command</summary>
            <pre>{preview.command.join(" ")}</pre>
          </details>
          <p>
            {preview.ready
              ? "Includes recording margins. Keep the station running through the pass."
              : "SatDump was not found. Set satdump.path in the station configuration, then restart. You can still inspect the dry run."}
          </p>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      <button
        className="primary"
        disabled={busy || !preview?.ready}
        onClick={submit}
      >
        <Check />
        Confirm capture
      </button>
    </>
  );
}

export function Receiver({
  station,
  showLogs,
}: {
  station: Station;
  showLogs: () => void;
}) {
  const { radio } = station;
  return (
    <>
      <h3>
        <RadioTower /> SatDump {radio.cli} ·{" "}
        {station.ready ? "Executable found" : "Unavailable"}
      </h3>
      <dl className="metrics compact">
        <Metric name="RTL-SDR">{radio.samplerate / 1e6} MS/s</Metric>
        <Metric name="Gain">
          {radio.agc ? "Automatic" : radio.gain + " dB"}
        </Metric>
        <Metric name="Bias tee">{radio.bias ? "Enabled" : "Off"}</Metric>
        <Metric name="Correction">{radio.ppm} ppm</Metric>
        <Metric name="Airspy">{radio.airspy_rate / 1e6} MS/s</Metric>
        <Metric name="Airspy gain">{radio.airspy_gain}</Metric>
        <Metric name="Pre-roll">{radio.pre_seconds} s</Metric>
        <Metric name="Post-roll">{radio.post_seconds} s</Metric>
      </dl>
      <p>
        Receiver settings come from the station configuration. Restart the
        server after changing them. Device reception is checked during capture.
      </p>
      <button onClick={showLogs}>Station logs</button>
    </>
  );
}
