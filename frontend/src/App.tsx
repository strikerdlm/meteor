import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { CalendarPlus, ChevronDown, RadioTower, Settings } from "lucide-react";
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
  type Station,
} from "./api";
import {
  Confirm,
  Detail,
  Dialog,
  Metric,
  PassTable,
  Preferences,
  Receiver,
} from "./Controls";
import { DecodeForm, History, Logs, Result } from "./Archive";

const Globe = lazy(() => import("./Globe"));
const tabs = ["Overview", "Schedule", "Recordings"] as const;
type Tab = (typeof tabs)[number];
type Modal =
  | "Station"
  | "Filters"
  | "Receiver"
  | "Pass"
  | "Schedule capture"
  | "Job"
  | "Decode file"
  | "Station logs";

function Countdown({ now, pass }: { now: number; pass: Pass }) {
  const seconds = Math.max(0, Math.ceil((Date.parse(pass.aos) - now) / 1000));
  const value = [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    seconds % 60,
  ]
    .map((v) => String(v).padStart(2, "0"))
    .join(":");
  return <div className="countdown">{seconds ? "T− " + value : "In view"}</div>;
}

export default function App() {
  const [station, setStation] = useState<Station>();
  const [plan, setPlan] = useState<Plan>();
  const [zone, setZone] = useState("UTC");
  const [data, setData] = useState<Forecast | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [tab, setTab] = useState<Tab>("Overview");
  const [modal, show] = useState<Modal | null>(null);
  const [selected, setSelected] = useState("");
  const [sample, seek] = useState<number>();
  const [jobId, setJobId] = useState("");
  const [now, tick] = useState(Date.now);
  const [error, setError] = useState("");
  const [jobError, setJobError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [init, reset] = useState(0);
  const [offset, setOffset] = useState(0);
  const close = () => show(null);
  const navigate = (newTab: Tab) => {
    close();
    setTab(newTab);
    window.scrollTo(0, 0);
  };
  const updateJobs = useCallback(
    () =>
      api<Job[]>("jobs")
        .then((rows) => {
          setJobs(rows);
          setJobError("");
        })
        .catch((e) => setJobError(message(e))),
    [],
  );
  useEffect(() => {
    api<Station>("station")
      .then((s) => {
        setStation(s);
        setOffset(Date.parse(s.time) - Date.now());
        setError("");
        let previous;
        try {
          previous = JSON.parse(localStorage.getItem("meteor:v1") ?? "null");
          if (previous) date(s.time, previous.zone);
        } catch {
          previous = null;
        }
        setPlan(previous?.plan ?? s.plan);
        setZone(previous?.zone ?? s.timezone);
      })
      .catch((e) => setError(message(e)));
  }, [init]);
  useEffect(() => {
    const id = setInterval(() => tick(Date.now() + offset), 1000);
    return () => clearInterval(id);
  }, [offset]);
  useEffect(() => {
    updateJobs();
    const id = setInterval(updateJobs, 5000);
    return () => clearInterval(id);
  }, [updateJobs]);
  useEffect(() => {
    if (!plan) return;
    let active = true;
    const load = () => {
      api<Forecast>("forecast", plan)
        .then((f) => {
          if (active) {
            setError("");
            setData(f);
          }
        })
        .catch((e) => {
          if (active) {
            setError(message(e));
            setData(null);
          }
        });
    };
    load();
    const id = setInterval(load, 240000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [plan, refresh]);
  function save(p: Plan, z: string) {
    setData(null);
    setError("");
    setSelected("");
    seek(undefined);
    setPlan({ ...p });
    setZone(z);
    try {
      localStorage.setItem("meteor:v1", JSON.stringify({ plan: p, zone: z }));
    } catch {
      setError("Browser preferences could not be saved.");
    }
    navigate("Overview");
  }
  const visible = data?.passes.filter((p) => Date.parse(p.los) > now) ?? [];
  // Never substitute a new target underneath an open confirmation dialog.
  const reviewing = modal === "Pass" || modal === "Schedule capture";
  const current =
    visible.find((p) => p.id === selected) ??
    (reviewing ? undefined : visible[0]);
  const reserved = current ? reservation(jobs, current) : undefined;
  const job = jobs.find((j) => j.id === jobId);
  function schedule() {
    if (reserved) navigate("Schedule");
    else if (current) {
      setSelected(current.id);
      show("Schedule capture");
    }
  }
  function open(p: Pass) {
    setSelected(p.id);
    seek(12);
    show("Pass");
  }
  const name = plan?.qth.name ?? "Station";
  const failure = error || jobError;
  const title =
    modal === "Pass"
      ? current?.satellite
      : modal === "Job"
        ? job?.work.satellite
        : modal;
  return (
    <>
      <header>
        <button className="brand" onClick={() => navigate("Overview")}>
          <img alt="" src="/comet.webp" />
          Meteor
        </button>
        <nav>
          {tabs.map((t) => (
            <button
              key={t}
              aria-current={tab === t ? "page" : undefined}
              onClick={() => navigate(t)}
            >
              {t}
            </button>
          ))}
        </nav>
        <div className="station">
          <button aria-label="Station settings" onClick={() => show("Station")}>
            <RadioTower strokeWidth={1.5} />
            <span>{name}</span>
            <ChevronDown />
          </button>
          <time>UTC {new Date(now).toISOString().slice(11, 19)}</time>
          <button
            className="icon"
            aria-label="Receiver settings"
            onClick={() => show("Receiver")}
          >
            <Settings />
          </button>
        </div>
      </header>
      <main>
        {failure && (
          <div role="alert" className="warning">
            {failure}{" "}
            <button
              onClick={() => {
                if (!station) reset((i) => i + 1);
                else setRefresh((i) => i + 1);
                updateJobs();
              }}
            >
              Retry
            </button>
          </div>
        )}
        {tab === "Overview" ? (
          <>
            {data?.warnings.map((w) => (
              <div className="warning" key={w}>
                {w}
              </div>
            ))}
            <section className="hero">
              {plan && (
                <Suspense fallback={null}>
                  <Globe qth={plan.qth} pass={current} sample={sample} />
                </Suspense>
              )}
              <div className="overview">
                {current ? (
                  <>
                    <div className="eyeline">
                      <i />
                      {Date.parse(current.aos) <= now
                        ? "Current pass"
                        : current !== visible[0]
                          ? "Selected pass"
                          : "Next pass"}
                    </div>
                    <h1>{current.satellite}</h1>
                    <Countdown now={now} pass={current} />
                    <dl className="metrics">
                      <Metric name="AOS (UTC)">{date(current.aos)}</Metric>
                      <Metric name="Duration">{duration(current)}</Metric>
                      <Metric name="Max elevation">
                        {current.elevation.toFixed(1)}°
                      </Metric>
                      <Metric name="Downlink">
                        {mhz(reserved?.work.frequency ?? current.frequency)}
                      </Metric>
                    </dl>
                    <div className="actions">
                      <button className="primary" onClick={schedule}>
                        <CalendarPlus />
                        {reserved ? "View schedule" : "Schedule capture"}
                      </button>
                      <button onClick={() => open(current)}>
                        Pass details
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <h1>
                      {error
                        ? "Forecast unavailable"
                        : data
                          ? "No passes"
                          : "Finding passes…"}
                    </h1>
                    {plan && (
                      <p>
                        {name} · Next {plan.lookahead} h
                      </p>
                    )}
                    {plan && (error || data) && (
                      <button onClick={() => show("Filters")}>
                        Adjust filters
                      </button>
                    )}
                  </>
                )}
              </div>
            </section>
            {plan && (
              <PassTable
                data={data ? { ...data, passes: visible } : null}
                plan={plan}
                jobs={jobs}
                zone={zone}
                open={open}
                filters={() => show("Filters")}
                hours={(lookahead) => save({ ...plan, lookahead }, zone)}
              />
            )}
          </>
        ) : (
          <History
            tab={tab}
            jobs={jobs}
            open={(j) => {
              setJobId(j.id);
              show("Job");
            }}
            refresh={updateJobs}
            decode={() => show("Decode file")}
          />
        )}
      </main>
      {station && plan && modal && (
        <Dialog title={title ?? "Unavailable"} close={close}>
          {reviewing && !current && (
            <p role="alert">
              This pass is no longer available. Select a new pass.
            </p>
          )}
          {(modal === "Filters" || modal === "Station") && (
            <Preferences
              filter={modal === "Filters"}
              plan={plan}
              station={station}
              save={save}
              zone={zone}
            />
          )}
          {modal === "Receiver" && (
            <Receiver station={station} showLogs={() => show("Station logs")} />
          )}
          {modal === "Pass" && current && data && (
            <Detail
              p={current}
              zone={zone}
              source={data.source}
              job={reserved}
              schedule={schedule}
              selected={sample ?? 12}
              seek={seek}
            />
          )}
          {modal === "Schedule capture" && current && data && (
            <Confirm
              key={current.id}
              p={current}
              forecast={data.id}
              done={() => {
                updateJobs();
                navigate("Schedule");
              }}
            />
          )}
          {modal === "Job" && job && (
            <Result
              job={job}
              done={() => {
                updateJobs();
                close();
              }}
            />
          )}
          {modal === "Decode file" && (
            <DecodeForm
              ready={station.ready}
              done={() => {
                updateJobs();
                close();
              }}
            />
          )}
          {modal === "Station logs" && <Logs />}
        </Dialog>
      )}
    </>
  );
}
