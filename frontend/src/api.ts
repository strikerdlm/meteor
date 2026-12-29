export interface Qth {
  name: string;
  lat: number;
  lon: number;
  alt: number;
}
export interface Plan {
  qth: Qth;
  lookahead: number;
  min_elev: number;
  horizon: number;
  band: "lrpt" | "hrpt" | "all";
}
export interface Station {
  plan: Plan;
  timezone: string;
  ready: boolean;
  time: string;
  version: string;
  radio: {
    cli: string;
    gain: number;
    bias: boolean;
    samplerate: number;
    agc: boolean;
    ppm: number;
    pre_seconds: number;
    post_seconds: number;
    airspy_rate: number;
    airspy_gain: number;
  };
  frequencies: { primary: number; backup: number };
  pipelines: { primary: string; fallback: string };
}
export interface Sample {
  time: string;
  lat: number;
  lon: number;
  height: number;
  elevation: number;
  azimuth: number;
  range_km: number;
  doppler_hz: number;
}
export interface Pass {
  id: string;
  satellite: string;
  norad: number;
  mode: "LRPT" | "AHRPT";
  frequency: number;
  epoch: string;
  aos: string;
  tca: string;
  los: string;
  elevation: number;
  samples: Sample[];
  track: [number, number, number][];
}
export interface Forecast {
  id: string;
  time: string;
  source: string;
  warnings: string[];
  passes: Pass[];
}
export interface Work {
  satellite: string;
  pipeline: string;
  start: string;
  end: string;
  pass_id: string | null;
  frequency: number | null;
  qth: Qth | null;
  sample_rate: number;
  los: string | null;
  aos: string | null;
  norad: number | null;
}
export interface Job {
  id: string;
  kind: "capture" | "decode";
  status: string;
  message: string;
  work: Work;
}
export interface Recording {
  id: string;
  name: string;
  level: string;
  bytes: number;
}
export interface Product {
  name: string;
  image: boolean;
  bytes: number;
}
export interface Preview {
  work: Work;
  command: string[];
  ready: boolean;
}
export const message = (error: unknown) =>
  error instanceof Error ? error.message : "Station unavailable";
export async function api<T>(
  path: string,
  body?: unknown,
  method = body === undefined ? "GET" : "POST",
  signal?: AbortSignal,
): Promise<T> {
  const result = await fetch("/api/" + path, {
    method,
    headers: { "X-Meteor": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: signal
      ? AbortSignal.any([signal, AbortSignal.timeout(35000)])
      : AbortSignal.timeout(35000),
  });
  if (!result.ok) {
    const problem = await result.json().catch(() => null);
    throw new Error(
      Array.isArray(problem?.detail)
        ? problem.detail.map((item: { msg: string }) => item.msg).join(", ")
        : problem?.detail || "Station request failed",
    );
  }
  return result.json();
}
export function date(utc: string, zone = "UTC", withDate = false) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
    ...(withDate ? { day: "2-digit", month: "short" } : {}),
  }).format(new Date(utc));
}
export function duration(p: Pass) {
  const seconds = Math.round((Date.parse(p.los) - Date.parse(p.aos)) / 1000);
  return (
    Math.floor(seconds / 60) +
    "m " +
    String(seconds % 60).padStart(2, "0") +
    "s"
  );
}
export const mhz = (frequency: number) => (frequency / 1e6).toFixed(3) + " MHz";
export const pending = (job: Job) => ["running", "queued"].includes(job.status);
export function reservation(jobs: Job[], p: Pass) {
  return jobs.find(
    (job) =>
      pending(job) &&
      job.work.norad === p.norad &&
      job.work.aos &&
      job.work.los &&
      Date.parse(job.work.aos) < Date.parse(p.los) &&
      Date.parse(job.work.los) > Date.parse(p.aos),
  );
}
