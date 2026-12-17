# Forecast and decoding methods

## Orbit data

The catalog uses [CelesTrak GP JSON](https://celestrak.org/NORAD/documentation/gp-data-formats.php) with explicit group and format parameters. [Skyfield](https://rhodesmill.org/skyfield/earth-satellites.html) constructs SGP4 models directly from OMM fields. NORAD identifiers 57166, 59051, 38771 and 43689 select METEOR-M 2-3, METEOR-M 2-4, MetOp-B and MetOp-C respectively. Names in the feed can change without affecting the mapping. A local two-line or named three-line element file must have matching catalog numbers and valid checksums.

All processes sharing a cache use a download lock. Reuse the cache for six hours and wait at least two hours between online attempts. Validate before atomic replacement. A failed refresh can reuse recent elements with a warning. Reject epochs more than a day ahead of station time or older than seven days. Stop forecasting a satellite once its elements would be over seven days old at LOS. These are conservative application defaults. They are not timing accuracy guarantees. The four-record [test fixture](../tests/data/weather.json) is a historical subset of the public weather feed retrieved on 17 December 2026.

## From elements to a pass

Skyfield searches for rise, culmination and set around the requested window using a WGS84 observer and geometric elevation. Padding includes contacts already in progress and full passes setting beyond the lookahead. If several peaks occur in one contact, the highest determines eligibility. The elevation filter is independent of the horizon mask. The geometric quality labels retain the earlier thresholds of 25°, 40° and 60° for fair, good and excellent. Weather, interference, antenna gain, pointing, transmitter status and local obstructions are outside this model.

The service samples both sides of culmination for 25 topocentric observations. For relative position **r** in km and velocity **v** in km/s, radial speed is **r** · **v** / |**r**|. First-order received frequency shift in Hz is −f × radial speed / 299792.458. Approaching contacts generally show positive shift. The CSV reports UTC timestamps and the selected nominal frequency. No real-time oscillator correction is inferred from this curve. A configured receiver PPM correction is independent.

The globe plots subpoints and altitudes along a longer Earth-fixed arc. The spacecraft icon is enlarged for readability. Its position represents a selected sample during the predicted contact. The rendered lighting, surface and clouds are illustrative. The stored UTC windows and reported geometry come from the propagator.

## Receiver and decoder choices

- The [published SatDump CLI](https://github.com/SatDump/SatDump/blob/1.2.2/README.md) uses `live` and a positional pipeline for offline processing. The [newer CLI source](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/README.md) uses `legacy live` and `pipeline`. Choose the dialect explicitly. The newer syntax was checked against source.
- The [METEOR pipeline](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/resources/pipelines/Meteor-M.json) and [reception guide](https://www.a-centauri.com/articoli/meteor-satellite-reception) inform the LRPT presets. The [live processor](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/src-cli/legacy/live.cpp) needs `--finish_processing` to continue from decoded frames to products. Keep Reed–Solomon checking at the SatDump default.
- [EUMETSAT](https://www.eumetsat.int/our-satellites/metop-series) identifies the MetOp spacecraft. [SatDump's AHRPT pipeline](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/resources/pipelines/MetOp.json) uses a wider sampling profile. Check regional service availability and supported sample rates before reserving an L-band pass.
- The [NOAA decommissioning notice](https://www.nesdis.noaa.gov/news/legacy-orbit-noaa-decommissions-the-poes-satellite-constellation) rules out planning new POES captures. Archived APT audio remains useful for regression tests.

## Interpreting outputs

SatDump does demodulation, error correction and instrument decoding. Meteor invokes an argument list without a shell. A nonzero exit fails the job. A clean exit plus nonempty image products gives a decoded result. A CADU-only run is reported separately. An image file count does not establish signal quality, valid geolocation or radiometric calibration.

For aligned METEOR LRPT files, `meteor-auto inspect` reads 1,024 bytes at a time and checks the attached synchronization marker `1ACFFC1D`. It reports trailing bytes, unrecognized syncs, duplicate counters and discontinuities across 24-bit rollover, grouped by spacecraft and virtual channel. See [SatDump's AOS parser](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/src-core/common/ccsds/ccsds_aos/vcdu.cpp) and [MSU-MR decoder](https://github.com/SatDump/SatDump/blob/9fee0793c7d42bea2d401d330422e18c33c126fa/plugins/meteor_support/meteor/instruments/msumr/module_meteor_msumr_lrpt.cpp). The inspector assumes fixed alignment and does not repair framing. Counter gaps can also indicate resets or reordering. They do not directly measure bit error rate.

An offline smoke check used SatDump 1.2.2 and the [public Argentina WAV](https://github.com/martinber/noaa-apt/blob/48a9eb8321f722634aafd1f9dcf4d80e9bfe274d/docs/examples/argentina.wav) from noaa-apt. The station found 15 image files and flagged a missing valid dataset timestamp. This checks audio processing and product discovery. It does not validate satellite identity, projected composites, live LRPT or MetOp hardware.
