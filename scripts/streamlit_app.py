"""
Streamlit UI for meteor-auto

This app provides a local dashboard to:
- View and edit config (YAML)
- Predict passes for the next N hours
- Perform a dry-run schedule to verify jobs that would be scheduled
- View recent logs

It does NOT replace the headless scheduler. Keep running
`meteor-auto run` (e.g., via systemd/NSSM) for reliability.
"""

from __future__ import annotations

from collections import Counter
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from meteor_auto.config import Config, load_config
from meteor_auto.predict import ObserverQTH, PassEvent, find_passes
from meteor_auto.tle import (
    fetch_tles,
    parse_tles,
    select_targets,
)
from meteor_auto.scheduler import PassScheduler
from meteor_auto.utils import ensure_dir, setup_logging, load_dotenv_if_present


logger = logging.getLogger(__name__)


# ---------- Helpers ----------

def get_default_config_path() -> Path:
    candidates = [
        Path("configs/config.yaml"),
        Path("configs/config.example.yaml"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def config_to_mapping(cfg: Config) -> Dict[str, Any]:
    return {
        "qth": {
            "lat": cfg.qth.latitude_deg,
            "lon": cfg.qth.longitude_deg,
            "alt": cfg.qth.altitude_m,
        },
        "lookahead": cfg.lookahead_hours,
        "min_elev": cfg.min_elevation_deg,
        "frequencies": {
            "primary": cfg.frequencies.primary_hz,
            "backup": cfg.frequencies.backup_hz,
        },
        "pipelines": {
            "primary": cfg.pipelines.primary,
            "fallback": cfg.pipelines.fallback,
        },
        "satdump": {
            "path": cfg.satdump.path,
            "gain": cfg.satdump.gain_db,
            "bias": cfg.satdump.bias_tee,
            "samplerate": int(cfg.satdump.sample_rate_sps),
            "agc": cfg.satdump.enable_agc,
            "http_bind": cfg.satdump.http_bind,
        },
        "paths": {
            "outputs": cfg.paths.outputs_dir,
            "logs": cfg.paths.logs_dir,
            "cache": cfg.paths.cache_dir,
        },
    }


def write_config_yaml(path: Path, data: Dict[str, Any]) -> None:
    try:
        import yaml  # type: ignore
    except Exception as e:
        raise RuntimeError("PyYAML is required to write config") from e
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)


def tail_text_file(path: Path, max_bytes: int = 20000) -> str:
    """Return the trailing portion of a log file for display.

    Parameters
    ----------
    path:
        Path to the log file.
    max_bytes:
        Maximum bytes to read from the end of the file. Must be positive.

    Returns
    -------
    str
        Tail of the file decoded as UTF-8 (falls back to Latin-1) or a
        placeholder if the file cannot be read.

    Raises
    ------
    ValueError
        If ``max_bytes`` is not positive.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    if not path.exists():
        return "(log file not found)"
    try:
        size = path.stat().st_size
        start = 0 if size <= max_bytes else max(size - max_bytes, 0)
        with path.open("rb") as f:
            if start:
                f.seek(start)
            data = f.read()
    except OSError as exc:
        logger.warning("Unable to read log file %s: %s", path, exc)
        return "(failed to read log file)"
    try:
        return data.decode("utf-8", errors="replace")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


# ---------- Time & presentation helpers ----------

def utc_to_local(dt: datetime, utc_offset_hours: int) -> datetime:
    """Convert an aware UTC datetime to a fixed-offset local time.

    Parameters
    - dt: timezone-aware datetime to convert. Must include tzinfo.
    - utc_offset_hours: Local timezone offset in hours relative to UTC
      (e.g., -5 for UTC−05:00). Valid range is [-12, 14].

    Returns
    - datetime in the requested fixed-offset timezone.

    Raises
    - ValueError: if dt is naive or offset is out of range.
    """
    if dt.tzinfo is None:
        raise ValueError("dt must be timezone-aware (tzinfo is required)")
    if not (-12 <= int(utc_offset_hours) <= 14):
        raise ValueError("utc_offset_hours must be between -12 and +14")
    target_tz = timezone(timedelta(hours=int(utc_offset_hours)))
    return dt.astimezone(target_tz)


def format_time_for_display(
    dt: datetime, show_local: bool, utc_offset_hours: int
) -> str:
    """Return an ISO 8601 string without microseconds in UTC or local time.

    This is optimized for human readability in the UI; it keeps seconds
    precision and includes the timezone offset when shown in local time.
    """
    if show_local:
        base = utc_to_local(dt, utc_offset_hours)
    else:
        base = dt.astimezone(timezone.utc)
    return base.replace(microsecond=0).isoformat()


def classify_pass_quality(max_el_deg: float) -> str:
    """Classify pass quality from maximum elevation in degrees.

    Rules (heuristic):
    - ≥ 60°: Excellent — strongest signals, nearly overhead
    - 40–59°: Good — reliable reception
    - 25–39°: Fair — may be OK with good setup
    - < 25°: Low — challenging; likely noisy
    """
    if max_el_deg >= 60.0:
        return "🟢 Excellent"
    if max_el_deg >= 40.0:
        return "🟩 Good"
    if max_el_deg >= 25.0:
        return "🟨 Fair"
    return "🟠 Low"


# ---------- UI ----------

st.set_page_config(
    page_title="meteor-auto",
    page_icon=":material/satellite_alt:",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Welcome toast (one-time per session)
if "_welcomed" not in st.session_state:
    st.toast(
        "Welcome to meteor-auto dashboard!",
        icon=":material/rocket_launch:",
    )
    st.session_state["_welcomed"] = True

# Hero header with author credit and quick actions
header_left, header_right = st.columns([5, 2], gap="large")
with header_left:
    st.title(
        ":material/satellite_alt: METEOR Auto — LRPT Pass Scheduler"
        " & Dashboard"
    )
    st.caption(":material/badge: Developed by Diego Malpica, MD")
with header_right:
    st.link_button(
        "GitHub",
        url="https://github.com/strikerdlm/meteor",
        icon=":material/open_in_new:",
        use_container_width=True,
    )
    with st.popover(
        ":material/info: About",
        use_container_width=True,
    ):
        st.markdown(
            """
            - Predicts METEOR-M LRPT passes and plans SatDump runs
            - Local control/monitor UI; keep headless scheduler running
            - Configurable QTH, frequencies, pipelines, and paths
            """
        )
        st.link_button(
            ":material/menu_book: Project README",
            url="https://github.com/strikerdlm/meteor#readme",
            icon=":material/menu_book:",
            use_container_width=True,
        )

with st.sidebar:
    st.title("meteor-auto")
    st.caption("Local dashboard (control/monitor)")

    # Load .env if provided
    dotenv_file = st.text_input(".env path (optional)", value="")
    if st.button("Load .env", type="secondary"):
        load_dotenv_if_present(dotenv_file or None)
        st.success(".env loaded (if present)")

    # Config path
    cfg_path_str = st.text_input(
        "Config path",
        value=str(get_default_config_path()),
        help="Path to YAML config. Will be created if missing.",
    )
    cfg_path = Path(cfg_path_str)

    # Logging setup
    cfg_for_logs = load_config(str(cfg_path) if cfg_path.exists() else None)
    ensure_dir(Path(cfg_for_logs.paths.logs_dir))
    setup_logging(
        Path(cfg_for_logs.paths.logs_dir),
        console_level=logging.INFO,
    )


cfg = load_config(str(cfg_path) if cfg_path.exists() else None)
cfg_map = config_to_mapping(cfg)

tab_cfg, tab_pass, tab_logs = st.tabs(
    [
        "⚙️ Configuration",
        "🛰️ Pass prediction",
        "📜 Logs",
    ]
)

with tab_cfg:
    st.subheader(":material/tune: Configuration")
    with st.form("cfg_form"):
        col1, col2, col3 = st.columns(3)
        with col1:
            cfg_map["qth"]["lat"] = st.number_input(
                "Lat (deg)", value=float(cfg_map["qth"]["lat"])
            )
            cfg_map["lookahead"] = st.number_input(
                "Lookahead (h)", value=int(cfg_map["lookahead"])
            )
            cfg_map["frequencies"]["primary"] = st.number_input(
                "Primary freq (Hz)",
                value=float(cfg_map["frequencies"]["primary"]),
            )
            cfg_map["pipelines"]["primary"] = st.text_input(
                "Primary pipeline",
                value=cfg_map["pipelines"]["primary"],
            )
            cfg_map["paths"]["outputs"] = st.text_input(
                "Outputs dir",
                value=cfg_map["paths"]["outputs"],
            )
        with col2:
            cfg_map["qth"]["lon"] = st.number_input(
                "Lon (deg)", value=float(cfg_map["qth"]["lon"])
            )
            cfg_map["min_elev"] = st.number_input(
                "Min elevation (deg)", value=float(cfg_map["min_elev"])
            )
            cfg_map["frequencies"]["backup"] = st.number_input(
                "Backup freq (Hz)",
                value=float(cfg_map["frequencies"]["backup"]),
            )
            cfg_map["pipelines"]["fallback"] = st.text_input(
                "Fallback pipeline",
                value=cfg_map["pipelines"]["fallback"],
            )
            cfg_map["paths"]["logs"] = st.text_input(
                "Logs dir",
                value=cfg_map["paths"]["logs"],
            )
        with col3:
            cfg_map["qth"]["alt"] = st.number_input(
                "Alt (m)", value=float(cfg_map["qth"]["alt"])
            )
            cfg_map["satdump"]["path"] = st.text_input(
                "SatDump path",
                value=cfg_map["satdump"]["path"],
            )
            cfg_map["satdump"]["gain"] = st.number_input(
                "Gain (dB)",
                value=float(cfg_map["satdump"]["gain"]),
            )
            cfg_map["satdump"]["bias"] = st.checkbox(
                "Bias-tee",
                value=bool(cfg_map["satdump"]["bias"]),
            )
            cfg_map["satdump"]["samplerate"] = st.number_input(
                "Samplerate (sps)",
                value=int(cfg_map["satdump"]["samplerate"]),
            )
            cfg_map["satdump"]["agc"] = st.checkbox(
                "Enable AGC",
                value=bool(cfg_map["satdump"]["agc"]),
            )
            cfg_map["satdump"]["http_bind"] = st.text_input(
                "HTTP bind (optional)",
                value=str(cfg_map["satdump"]["http_bind"] or ""),
            )
            cfg_map["paths"]["cache"] = st.text_input(
                "Cache dir",
                value=cfg_map["paths"]["cache"],
            )

        submitted = st.form_submit_button(
            "Save config",
            type="primary",
            icon=":material/save:",
        )
        if submitted:
            try:
                write_config_yaml(cfg_path, cfg_map)
                st.success(f"Saved: {cfg_path}")
            except Exception as e:
                st.error(
                    f"Failed to save config: {e}"
                )

with tab_pass:
    st.subheader(":material/auto_awesome_motion: Pass prediction")
    if "pass_results" not in st.session_state:
        st.session_state["pass_results"] = None
    if "pass_meta" not in st.session_state:
        st.session_state["pass_meta"] = {}

    antenna = st.segmented_control(
        "Antenna profile",
        options=[
            "Dipole 137 MHz",
            "L-band HRPT (dish)",
            "Custom",
        ],
        selection_mode="single",
        default="Dipole 137 MHz",
    )
    with st.popover(
        ":material/ruler: Dipole length helper",
        use_container_width=True,
    ):
        st.caption("Quarter-wave V-dipole leg length (velocity factor 0.95)")
        freq_mhz = st.number_input(
            "Frequency (MHz)",
            value=137.900 if antenna == "Dipole 137 MHz" else 137.100,
            min_value=100.0,
            max_value=300.0,
            step=0.1,
        )
        c = 299_792_458.0  # m/s
        leg_m = 0.25 * c / (freq_mhz * 1e6) * 0.95
        leg_cm = leg_m * 100.0
        leg_in = leg_m * 39.3701
        st.metric(
            "Leg length (each)",
            f"{leg_cm:.1f} cm",
            help=f"{leg_in:.2f} in",
        )
        st.markdown(
            """
            - Cut two legs to the shown length and form a V at ~120°–135°.
            - Mount outdoors with clear sky view. Keep coax away from elements.
            - HRPT needs an L-band dish/helix; dipole is for 137 MHz LRPT/APT.
            """
        )
    ant_to_band = {
        "Dipole 137 MHz": "lrpt",
        "L-band HRPT (dish)": "hrpt",
    }
    ant_to_min = {
        "Dipole 137 MHz": 15.0,
        "L-band HRPT (dish)": 25.0,
    }
    band_choice = st.segmented_control(
        "Target set",
        options=["LRPT", "HRPT", "All"],
        selection_mode="single",
        default=(
            "LRPT" if ant_to_band.get(antenna) == "lrpt"
            else "HRPT" if ant_to_band.get(antenna) == "hrpt"
            else "LRPT"
        ),
        disabled=(antenna != "Custom"),
    )
    hours_override = st.number_input(
        "Hours (override)",
        value=cfg.lookahead_hours,
        min_value=1,
        max_value=168,
    )
    rec_min = ant_to_min.get(antenna, float(cfg.min_elevation_deg))
    min_elev_override = st.number_input(
        "Min elevation (deg)",
        value=max(cfg.min_elevation_deg, rec_min),
        min_value=0.0,
        max_value=90.0,
    )

    st.divider()
    tz_col1, tz_col2 = st.columns([2, 2])
    with tz_col1:
        show_local_time = st.toggle(
            "Show times in local time",
            value=True,
            help=(
                "Convert from UTC to a fixed local offset.\n"
                "DST is not applied automatically."
            ),
        )
    with tz_col2:
        local_utc_offset = st.number_input(
            "Local UTC offset (hours)",
            value=-5,
            min_value=-12,
            max_value=14,
            step=1,
            help="Example: -5 for Eastern Standard Time (EST).",
        )

    find_passes_clicked = st.button(
        "Find passes",
        icon=":material/satellite_alt:",
        type="primary",
    )
    if find_passes_clicked:
        cache_dir = Path(cfg.paths.cache_dir)
        ensure_dir(cache_dir)
        with st.status(
            "Fetching TLEs and computing passes...",
            expanded=True,
        ) as status:
            st.write("Fetching TLEs...")
            text = fetch_tles(cache_dir)
            st.write("Parsing TLEs...")
            triples = parse_tles(text)
            st.write("Selecting targets...")
            bands_map = {"LRPT": "lrpt", "HRPT": "hrpt", "All": "all"}
            if antenna != "Custom":
                bands = ant_to_band.get(antenna, "lrpt")
            else:
                bands = bands_map[band_choice or "LRPT"]
            targets = select_targets(triples, bands=bands)
            st.write(f"Targets selected: {len(targets)} (bands='{bands}')")
            meta_payload: Dict[str, Any] = {
                "bands": bands,
                "hours": int(hours_override),
                "min_elev": float(min_elev_override),
                "target_count": len(targets),
                "computed_at": datetime.now(timezone.utc).isoformat(),
            }
            if not targets:
                st.warning("No matching targets found in TLE set.")
                st.session_state["pass_results"] = []
                st.session_state["pass_meta"] = meta_payload
                status.update(
                    label="Done",
                    state="complete",
                    expanded=False,
                )
            else:
                st.write("Computing passes...")
                qth = ObserverQTH(
                    latitude_deg=cfg.qth.latitude_deg,
                    longitude_deg=cfg.qth.longitude_deg,
                    altitude_m=cfg.qth.altitude_m,
                )
                passes = find_passes(
                    targets,
                    qth,
                    int(hours_override),
                    float(min_elev_override),
                )
                st.session_state["pass_results"] = passes
                st.session_state["pass_meta"] = meta_payload
                msg = (
                    f"Passes found: {len(passes)} "
                    f"(min_el={float(min_elev_override)}, "
                    f"hours={int(hours_override)})"
                )
                st.write(msg)
                if not passes:
                    st.info("No passes within lookahead window.")
                status.update(
                    label="Pass search complete",
                    state="complete",
                    expanded=False,
                )

    cached_passes: Optional[List[PassEvent]] = st.session_state.get("pass_results")
    pass_meta: Dict[str, Any] = st.session_state.get("pass_meta", {})
    if cached_passes is None:
        st.info("Run a pass search to populate this view.")
    else:
        meta_caption_parts: List[str] = []
        if "target_count" in pass_meta:
            meta_caption_parts.append(f"Targets inspected: {pass_meta['target_count']}")
        if "hours" in pass_meta:
            meta_caption_parts.append(f"Lookahead: {pass_meta['hours']} h")
        if "min_elev" in pass_meta:
            meta_caption_parts.append(f"Min elevation: {pass_meta['min_elev']}°")
        if "bands" in pass_meta:
            meta_caption_parts.append(f"Bands: {pass_meta['bands']}")
        if "computed_at" in pass_meta:
            meta_caption_parts.append(f"Computed {pass_meta['computed_at']} UTC")
        if meta_caption_parts:
            st.caption(" | ".join(meta_caption_parts))

        if not cached_passes:
            st.warning(
                "No passes found in the last search. Increase lookahead hours "
                "or lower the minimum elevation."
            )
        else:
            min_display_default = float(pass_meta.get("min_elev", min_elev_override))
            min_display_default = min(90.0, max(0.0, min_display_default))
            display_min_el = st.slider(
                "Minimum max elevation to display (°)",
                min_value=0.0,
                max_value=90.0,
                value=min_display_default,
                step=1.0,
                help="Filter the table without recomputing passes.",
            )
            filtered_passes = [
                p for p in cached_passes if p.max_elevation_deg >= display_min_el
            ]
            if not filtered_passes:
                st.warning("No passes meet the current display filter.")
            else:
                summary_cols = st.columns(3)
                summary_cols[0].metric(
                    "Passes shown",
                    len(filtered_passes),
                    help="Count after applying the display filter.",
                )
                next_pass = min(filtered_passes, key=lambda p: p.aos)
                summary_cols[1].metric(
                    "Next AOS",
                    format_time_for_display(
                        next_pass.aos,
                        show_local_time,
                        int(local_utc_offset),
                    ),
                    help=next_pass.satellite_name,
                )
                strongest_pass = max(
                    filtered_passes,
                    key=lambda p: p.max_elevation_deg,
                )
                summary_cols[2].metric(
                    "Peak elevation",
                    f"{strongest_pass.max_elevation_deg:.1f}°",
                    help=strongest_pass.satellite_name,
                )

                rows: List[Dict[str, Any]] = []
                for pass_event in filtered_passes:
                    rows.append({
                        "satellite": pass_event.satellite_name,
                        "aos": format_time_for_display(
                            pass_event.aos,
                            show_local_time,
                            int(local_utc_offset),
                        ),
                        "tca": format_time_for_display(
                            pass_event.tca,
                            show_local_time,
                            int(local_utc_offset),
                        ),
                        "los": format_time_for_display(
                            pass_event.los,
                            show_local_time,
                            int(local_utc_offset),
                        ),
                        "max_el_deg": round(pass_event.max_elevation_deg, 1),
                        "quality": classify_pass_quality(
                            pass_event.max_elevation_deg
                        ),
                        "duration_s": pass_event.duration_sec,
                    })

                tz_label = "UTC" if not show_local_time else f"UTC{int(local_utc_offset):+d}"
                with st.popover(
                    ":material/help: What do these columns mean?",
                    use_container_width=True,
                ):
                    st.markdown(
                        f"""
                        - **AOS**: start time when the satellite rises
                          above your horizon ({tz_label}).
                        - **TCA**: midpoint of the pass at the highest
                          elevation ({tz_label}).
                        - **LOS**: end time when the satellite sets
                          below the horizon ({tz_label}).
                        - **Max elevation (°)**: highest elevation;
                          higher is usually stronger.
                        - **Quality**: quick rule-of-thumb from
                          max elevation.
                        - **Duration (s)**: total time above horizon.
                        """
                    )

                st.dataframe(
                    rows,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "satellite": st.column_config.TextColumn(
                            "Satellite",
                            help="Spacecraft name",
                        ),
                        "aos": st.column_config.TextColumn(
                            f"AOS start ({tz_label})",
                        ),
                        "tca": st.column_config.TextColumn(
                            f"TCA peak ({tz_label})",
                        ),
                        "los": st.column_config.TextColumn(
                            f"LOS end ({tz_label})",
                        ),
                        "max_el_deg": st.column_config.NumberColumn(
                            "Max elevation (°)",
                            format="%.1f",
                        ),
                        "quality": st.column_config.TextColumn(
                            "Quality",
                        ),
                        "duration_s": st.column_config.NumberColumn(
                            "Duration (s)",
                            format="%d",
                        ),
                    },
                )

                download_bytes = (
                    pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
                )
                st.download_button(
                    "Download passes as CSV",
                    download_bytes,
                    file_name="meteor_passes.csv",
                    mime="text/csv",
                    icon=":material/download:",
                    use_container_width=True,
                )

                quality_order = [
                    "🟢 Excellent",
                    "🟩 Good",
                    "🟨 Fair",
                    "🟠 Low",
                ]
                quality_counts = Counter(row["quality"] for row in rows)
                chart_rows = [
                    {"Quality": label, "Passes": quality_counts[label]}
                    for label in quality_order
                    if quality_counts.get(label, 0) > 0
                ]
                if chart_rows:
                    chart_df = pd.DataFrame(chart_rows).set_index("Quality")
                    st.bar_chart(chart_df, use_container_width=True)

                if st.button(
                    "Dry-run schedule filtered passes",
                    icon=":material/play_circle:",
                    key="dry_run_passes",
                ):
                    with st.status(
                        "Planning schedule (dry-run)...",
                        expanded=True,
                    ) as sched_status:
                        scheduler = PassScheduler(cfg)
                        try:
                            scheduler.schedule_passes(
                                filtered_passes,
                                dry_run=True,
                            )
                            st.success(
                                "Dry-run complete. See logs for details."
                            )
                            sched_status.update(
                                label="Dry-run complete",
                                state="complete",
                                expanded=False,
                            )
                        except Exception as e:
                            st.error(f"Dry-run failed: {e}")
                            sched_status.update(
                                label="Dry-run failed",
                                state="error",
                                expanded=True,
                            )

    if cached_passes is not None and st.button(
        "Clear saved pass results",
        icon=":material/delete:",
        type="secondary",
        key="clear_pass_state",
    ):
        st.session_state["pass_results"] = None
        st.session_state["pass_meta"] = {}
        st.rerun()

with tab_logs:
    st.subheader(":material/receipt_long: Logs")
    log_path = Path(cfg.paths.logs_dir) / "meteor-auto.log"
    col_a, col_b = st.columns([1, 6])
    with col_a:
        if st.button("Refresh logs", icon=":material/refresh:"):
            st.rerun()
    with col_b:
        log_text = tail_text_file(log_path)
        st.code(log_text, language="log")
