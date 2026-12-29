import { useEffect, useState } from "react";
import { api, date, message } from "./api";

type Flag = { defect: string; region: string };
type Thumbnail = {
  name: string;
  src: string;
  preview_sha256: string;
  flags: Flag[];
  width: number;
  height: number;
};
type Frame = {
  name: string;
  aligned: number;
  bad_sync: number;
  trailing_bytes: number;
  channels: {
    spacecraft: number;
    vcid: number;
    frames: number;
    duplicates: number;
    discontinuities: number;
  }[];
};
type Peer = { id: string; start: string; pipeline: string; status: string };
type Sheet = {
  id: string;
  status: string;
  pipeline: string;
  images: (Thumbnail | { name: string; error: string })[];
  peers: Peer[];
  vision_available: boolean;
  frames: Frame[];
  log: string;
  warnings: string[];
  total: number;
  page: number;
  more: boolean;
};
type Note = {
  verdict?: string;
  vision?: Flag[];
  reviewedPreview?: string;
  mask?: number[];
};
type Entry = Note & { file: string; sha256: string; local: Flag[] };

function flags(list: Flag[]) {
  return list.map((item) => item.defect + " · " + item.region).join(", ");
}
function ImageReview({
  file,
  prefix,
  online,
  entry,
  save,
}: {
  file: Thumbnail;
  prefix: string;
  online: boolean;
  entry?: Entry;
  save: (n: Note) => void;
}) {
  const [mask, setMask] = useState<number[]>([]);
  const [prepare, setPrepare] = useState(false);
  const [approved, confirm] = useState(false);
  const [shown, show] = useState(file);
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  const [zoom, enlarge] = useState(false);
  const regions = new Set(
    [...file.flags, ...(entry?.vision ?? [])].map((f) => f.region),
  );
  async function redact(tile: number) {
    if (busy) return;
    const next = mask.includes(tile)
      ? mask.filter((n) => n !== tile)
      : [...mask, tile];
    confirm(false);
    setBusy(true);
    fail("");
    try {
      const image = await api<Thumbnail>(prefix + "/thumbnail", {
        name: file.name,
        mask: next,
      });
      show(image);
      setMask(next);
    } catch (e) {
      fail(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function send() {
    if (busy || !approved) return;
    confirm(false);
    setBusy(true);
    fail("");
    try {
      const result = await api<{ name: string; findings: Flag[] }>(
        prefix + "/vision",
        {
          name: file.name,
          mask,
          approved: true,
          preview_sha256: shown.preview_sha256,
        },
      );
      if (result.name !== file.name) throw new Error("Unexpected image");
      save({
        vision: result.findings,
        reviewedPreview: shown.preview_sha256,
        mask,
      });
      setPrepare(false);
    } catch (e) {
      fail(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="plate">
      <h4>{file.name}</h4>
      <div className={zoom ? "viewport magnified" : "viewport"}>
        <div className="pixels">
          <img alt={file.name} src={prepare ? shown.src : file.src} />
          {prepare ? (
            <div className="tiles">
              {Array.from({ length: 16 }, (_, tile) => (
                <button
                  type="button"
                  key={tile}
                  disabled={busy}
                  aria-label={"Hide tile " + (tile + 1)}
                  aria-pressed={mask.includes(tile)}
                  onClick={() => redact(tile)}
                />
              ))}
            </div>
          ) : (
            [...regions].map((region) => (
              <span
                key={region}
                className={"mark " + region.replace(" ", "-")}
              />
            ))
          )}
        </div>
      </div>
      <div className="row">
        <small>
          {file.width} × {file.height} px
        </small>
        <button aria-pressed={zoom} onClick={() => enlarge(!zoom)}>
          {zoom ? "Fit" : "Zoom"}
        </button>
      </div>
      <p className={file.flags.length ? "flagged" : ""}>
        Local · {flags(file.flags) || "No threshold crossed"}
      </p>
      {entry?.vision && (
        <p>
          Vision · {flags(entry.vision) || "No defects reported"}
          {entry.mask?.length ? " (masked preview)" : ""}
        </p>
      )}
      <label>
        Operator review
        <select
          value={entry?.verdict ?? ""}
          onChange={(e) => save({ verdict: e.target.value })}
        >
          <option value="">Pending</option>
          <option>Usable</option>
          <option>Inspect original</option>
          <option>Consider another decode</option>
        </select>
      </label>
      {online && !prepare && (
        <button
          onClick={() => {
            setPrepare(true);
            confirm(false);
            fail("");
          }}
        >
          Prepare vision review
        </button>
      )}
      {prepare && (
        <div className="consent">
          <p>
            Select tiles to hide labels or station identifiers. Only this
            preview goes to OpenAI. File names and logs stay local.
          </p>
          <label>
            <input
              type="checkbox"
              checked={approved}
              disabled={busy}
              onChange={(e) => confirm(e.target.checked)}
            />{" "}
            I checked these pixels for identifiers and approve sharing.
          </label>
          <div className="actions">
            <button disabled={!approved || busy} onClick={send}>
              Send thumbnail
            </button>
            <button
              disabled={busy}
              onClick={() => {
                setPrepare(false);
                confirm(false);
                fail("");
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

function Run({
  id,
  against,
  compare,
  select,
}: {
  id: string;
  against?: string;
  compare?: string;
  select?: (id: string) => void;
}) {
  const prefix = "jobs/" + id;
  const [data, update] = useState<Sheet>();
  const [error, fail] = useState("");
  const [page, change] = useState(0);
  const [notes, record] = useState<Record<string, Entry>>({});
  useEffect(() => {
    let keep = true;
    api<Sheet>(
      prefix +
        "/inspection?page=" +
        page +
        (against ? "&against=" + encodeURIComponent(against) : ""),
    )
      .then((result) => {
        if (keep) update(result);
      })
      .catch((err) => {
        if (keep) fail(message(err));
      });
    return () => {
      keep = false;
    };
  }, [prefix, page, against]);
  if (error) return <p role="alert">{error}</p>;
  if (!data || data.page !== page)
    return <p role="status">Reading local products…</p>;
  function download() {
    if (!data) return;
    const report = {
      schema: "meteor.review.v1",
      run: id,
      pipeline: data.pipeline,
      status: data.status,
      frames: data.frames,
      reviewed: Object.values(notes),
    };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = id + "-review.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="run">
      <h3>
        {against ? "Comparison" : "Selected run"} · {data.status}
      </h3>
      <small>
        {id} · {data.pipeline}
      </small>
      {select && data.peers.length > 0 && (
        <label>
          Same recording
          <select value={compare} onChange={(e) => select(e.target.value)}>
            <option value="">Only this run</option>
            {data.peers.map((peer) => (
              <option value={peer.id} key={peer.id}>
                {peer.pipeline} · {peer.status} ·{" "}
                {date(peer.start, "UTC", true)} UTC · {peer.id.slice(-6)}
              </option>
            ))}
          </select>
        </label>
      )}
      <h4>Decoder evidence</h4>
      {data.frames.map((frame) => (
        <div key={frame.name}>
          <p>
            {frame.name} · {frame.aligned} aligned · {frame.bad_sync} sync
            errors · {frame.trailing_bytes} trailing bytes
          </p>
          {frame.channels.map((c, n) => (
            <small key={n}>
              SC {c.spacecraft} / VC {c.vcid} · {c.frames} frames ·{" "}
              {c.discontinuities} discontinuities · {c.duplicates} duplicates
            </small>
          ))}
        </div>
      ))}
      {!!data.frames.length && (
        <p>
          Counter changes alone cannot establish bit error rate or hardware
          cause.
        </p>
      )}
      {data.log && (
        <details>
          <summary>Last SatDump lines</summary>
          <pre>{data.log}</pre>
        </details>
      )}
      {!data.log && !data.frames.length && (
        <p>No log or frame counters available.</p>
      )}
      {data.warnings.map((v) => (
        <p key={v}>{v}</p>
      ))}
      <h4>Image review · {data.total}</h4>
      {data.total === 0 ? (
        <p>No imagery to assess.</p>
      ) : (
        <>
          <p>
            Flagged previews appear first on this page. Check the original
            before deciding.
          </p>
          {!data.vision_available && (
            <small>
              Offline checks active. Optional vision is unconfigured.
            </small>
          )}
          <div className="sheet">
            {data.images.map((file) => {
              if ("error" in file)
                return (
                  <p key={file.name}>
                    {file.name} · {file.error}
                  </p>
                );
              const key = file.name + ":" + file.preview_sha256;
              return (
                <ImageReview
                  key={key}
                  file={file}
                  prefix={prefix}
                  online={data.vision_available}
                  entry={notes[key]}
                  save={(values) =>
                    record((all) => ({
                      ...all,
                      [key]: {
                        ...all[key],
                        ...values,
                        file: file.name,
                        sha256: file.preview_sha256,
                        local: file.flags,
                      },
                    }))
                  }
                />
              );
            })}
          </div>
          {(page > 0 || data.more) && (
            <div className="actions">
              <button disabled={!page} onClick={() => change(page - 1)}>
                Previous
              </button>
              <span>Page {page + 1}</span>
              <button disabled={!data.more} onClick={() => change(page + 1)}>
                Next
              </button>
            </div>
          )}
        </>
      )}
      <button onClick={download}>Export review · JSON</button>
      <small>
        Save your decisions before closing or switching comparisons.
        Reprocessing is a separate action under Decode file.
      </small>
    </div>
  );
}

export function Inspection({ id }: { id: string }) {
  const [compare, select] = useState("");
  return (
    <section className={"inspection" + (compare ? " paired" : "")}>
      <Run id={id} compare={compare} select={select} />
      {compare && <Run key={compare} id={compare} against={id} />}
    </section>
  );
}
