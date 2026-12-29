import { Inspection } from "./Inspection";
import { useState, useEffect } from "react";
import { ChevronRight, FileAudio, RefreshCw } from "lucide-react";
import {
  api,
  date,
  message,
  mhz,
  pending,
  type Job,
  type Product,
  type Recording,
} from "./api";

const size = (bytes: number) =>
  bytes > 1e6
    ? (bytes / 1e6).toFixed(1) + " MB"
    : Math.ceil(bytes / 1000) + " KB";
export function History({
  tab,
  jobs,
  refresh,
  open,
  decode,
}: {
  tab: string;
  jobs: Job[];
  refresh: () => void;
  open: (j: Job) => void;
  decode: () => void;
}) {
  const archive = tab === "Recordings";
  const list = jobs.filter((j) =>
    archive
      ? (!pending(j) || j.kind === "decode") && j.status !== "cancelled"
      : pending(j),
  );
  return (
    <section className="history">
      <div className="row">
        <h1>{tab}</h1>
        <div className="tools">
          <button aria-label="Refresh" onClick={refresh}>
            <RefreshCw />
          </button>
          {archive && (
            <button className="primary" onClick={decode}>
              <FileAudio />
              Decode file
            </button>
          )}
        </div>
      </div>
      <p>
        {archive
          ? "Offline decodes and recent pass results. Select a run to inspect its products and logs."
          : "Queued and running jobs · UTC. Keep the station running to receive scheduled passes."}
      </p>
      {list.length === 0 && (
        <h3>
          {archive ? "No recordings processed yet." : "No jobs scheduled."}
        </h3>
      )}
      {list.map((job) => (
        <button key={job.id} className="job" onClick={() => open(job)}>
          <span>
            {job.work.satellite}
            <small>{job.work.pipeline}</small>
          </span>
          <span>
            {date(job.work.start, "UTC", true)} UTC
            <small>{job.work.qth?.name}</small>
          </span>
          <span
            className={["running", "decoded"].includes(job.status) ? "ok" : ""}
          >
            {job.status}
          </span>
          <ChevronRight />
        </button>
      ))}
    </section>
  );
}

export function Result({ job, done }: { job: Job; done: () => void }) {
  const [products, setProducts] = useState<Product[]>([]);
  const [error, setError] = useState("");
  const [cancel, setCancel] = useState(false);
  const prefix = "jobs/" + job.id;
  const url = (name: string) =>
    "/api/" + prefix + "/file?name=" + encodeURIComponent(name);
  useEffect(() => {
    let active = true;
    if (job.status !== "queued")
      api<Product[]>(prefix + "/files")
        .then((files) => {
          if (active) setProducts(files);
        })
        .catch((e) => {
          if (active) setError(message(e));
        });
    return () => {
      active = false;
    };
  }, [prefix, job.status]);
  async function remove() {
    try {
      await api(prefix, undefined, "DELETE");
      done();
    } catch (e) {
      setError(message(e));
    }
  }
  return (
    <>
      <p>
        {job.work.pipeline} · {job.status}
      </p>
      <h3>
        {date(job.work.start, "UTC", true)} UTC{" "}
        {job.kind === "capture" ? "→ " + date(job.work.end) : ""}
      </h3>
      {job.work.frequency && (
        <p>
          {job.work.qth?.name} · {mhz(job.work.frequency)}
        </p>
      )}
      <p>{job.message}</p>
      {error && <p role="alert">{error}</p>}
      {job.status === "queued" && (
        <button onClick={cancel ? remove : () => setCancel(true)}>
          {cancel ? "Confirm cancellation" : "Cancel job"}
        </button>
      )}
      {!pending(job) && !["cancelled", "missed"].includes(job.status) && (
        <Inspection key={job.id} id={job.id} />
      )}
      {products.length > 0 && <h3>Original products</h3>}
      <div className="products">
        {products.map((file) => (
          <a
            key={file.name}
            href={url(file.name)}
            target="_blank"
            rel="noreferrer"
          >
            <span>
              {file.name}
              <small>{size(file.bytes)}</small>
            </span>
          </a>
        ))}
      </div>
    </>
  );
}

export function DecodeForm({
  done,
  ready,
}: {
  done: () => void;
  ready: boolean;
}) {
  const [files, setFiles] = useState<Recording[]>([]);
  const [selected, select] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const current = files.find((f) => f.id === selected);
  function refresh() {
    setError("");
    api<Recording[]>("recordings")
      .then((items) => {
        setFiles(items);
        select(items[0]?.id ?? "");
      })
      .catch((e) => setError(message(e)));
  }
  useEffect(refresh, []);
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        setBusy(true);
        try {
          await api("decodes", {
            recording: selected,
            pipeline: form.get("pipeline"),
            samplerate: Number(form.get("rate") || 1024000),
            noaa: Number(form.get("noaa")) || null,
            start_timestamp: Number(form.get("timestamp")) || null,
          });
          done();
        } catch (e) {
          setError(message(e));
          setBusy(false);
        }
      }}
    >
      <p>
        Place a CADU, soft-symbol, raw IQ or NOAA audio file in the station’s
        recordings folder and refresh.
      </p>
      <div className="row">
        <select
          aria-label="Recording"
          value={selected}
          onChange={(e) => select(e.target.value)}
        >
          {!files.length && <option value="">No files found</option>}
          {files.map((file) => (
            <option key={file.id} value={file.id}>
              {file.name} · {size(file.bytes)}
            </option>
          ))}
        </select>
        <button type="button" aria-label="Refresh files" onClick={refresh}>
          <RefreshCw />
        </button>
      </div>
      {current && (
        <div key={current.id}>
          {current.level === "audio_wav" ? (
            <>
              <input type="hidden" name="pipeline" value="noaa_apt" />
              <label>
                NOAA APT satellite
                <select name="noaa" required defaultValue="">
                  <option value="" disabled>
                    Select spacecraft
                  </option>
                  {[15, 18, 19].map((n) => (
                    <option key={n} value={n}>
                      NOAA-{n}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Recording start (optional Unix seconds)
                <input
                  type="number"
                  name="timestamp"
                  min="1"
                  max="4102444800"
                />
              </label>
              <p>
                Map projections require accurate recording time and historical
                orbital data.
              </p>
            </>
          ) : (
            <label>
              Decoder
              <select name="pipeline">
                <option value="meteor_m2-x_lrpt">METEOR LRPT · 72k</option>
                <option value="meteor_m2-x_lrpt_80k">METEOR LRPT · 80k</option>
                <option value="meteor_hrpt">METEOR HRPT</option>
                <option value="metop_ahrpt">MetOp AHRPT</option>
              </select>
            </label>
          )}
          {current.level === "baseband" && (
            <label>
              IQ sample rate (Hz)
              <input
                type="number"
                name="rate"
                required
                min="100000"
                max="20000000"
                defaultValue="1024000"
              />
            </label>
          )}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {!ready && <p>SatDump unavailable. Check the station configuration.</p>}
      <button className="primary" disabled={busy || !ready || !current}>
        Start decode
      </button>
    </form>
  );
}

export function Logs() {
  const [logs, set] = useState("");
  function refresh() {
    api<{ text: string }>("logs")
      .then((r) => set(r.text || "Log is empty."))
      .catch((e) => set(message(e)));
  }
  useEffect(refresh, []);
  return (
    <>
      <button onClick={refresh}>
        <RefreshCw />
        Refresh logs
      </button>
      <pre>{logs}</pre>
    </>
  );
}
