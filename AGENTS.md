# AGENTS.md — GRGN (KiwiSDR HF TDoA geolocation)

Written for AI coding agents working in this repo (humans welcome). Turkish version: [AGENTS.tr.md](AGENTS.tr.md).
Project status: **work in progress** (research prototype).

## What it does
Locates HF (shortwave) transmitters by **TDoA** using GPS-timestamped IQ recordings from public **KiwiSDR** receivers.
Models the ionosphere (multi-hop skywave), validates continuously against known transmitters, and reports every result
with **error + 95 % confidence region** and *ambiguous* / *unstable* flags.

## First run (agent checklist)
1. `bin/grgn setup` (first time) — venv, dependencies, kiwiclient, receiver + transmitter data.
2. `bin/grgn doctor` — dependencies, data freshness, upstream updates (vendor repos, PyPI, KiwiSDR reference list).
   On warnings run `bin/grgn doctor --fix`. Package upgrades only with `--upgrade`, then always `bin/grgn test` and `bin/grgn bench`.
3. `bin/grgn test` — regression tests must PASS.
4. Before changing algorithms: `bin/grgn bench --tag before`; after: `--tag after`.
   **A change that makes the benchmark worse is not enabled by default** (see the Hampel / TID examples below).
5. MCP: `.mcp.json` → tools `doctor, onair, validate, locate, runs, run_result, validation_summary, benchmark, listen_decode`.

## Commands (`bin/grgn`)
| command | purpose |
|---|---|
| `setup` | first install |
| `doctor [--fix --tests --upgrade --json]` | health + freshness + upstream updates |
| `serve` | web UI at http://127.0.0.1:8765 (CesiumJS globe; UI text currently Turkish) |
| `mcp` | MCP server (stdio) |
| `test` / `bench` | regression tests / benchmark on known recordings |
| `validate --name N --khz F --lat A --lon B --tx T` | known transmitter: pick 6 Kiwis, record 60 s, solve, append to `data/validation.jsonl` |
| `locate --name N --khz F --lat A --lon B` | unknown transmitter (A,B only a rough region for receiver selection) |
| `onair [kHz]` | known transmitters on air now |
| `campaign --until HH:MM --every M` | automatic validation campaign |
| `dcfcal` | receiver delay calibration with DCF77 ground wave |

Anything needing PyIRI/MCP runs with `.venv/bin/python`; scripts run in isolated mode (`-I`). Paths derive from the repo root.

## Architecture (`grgn/`)
| module | role |
|---|---|
| `kiwiwav.py` | Kiwi IQ WAV reader; GPS time per sample (robust timestamp screening) |
| `record.py` | one `kiwirecorder` process per station, bounded retries; stores ionosphere snapshot |
| `select.py` | receiver choice: **GDOP**-optimal, GPS health, firmware, rest time, quality record |
| `pulse.py`, `hfloc.py` | pulsed signals (RWM, WWV): folding + edge derivative → multipath arrivals; **multi-hop solver** (mirror model, per-station hop count, h prior, multi-start + rival check, jackknife uncertainty, heatmap) |
| `audiotdoa.py` | AM audio (voice/music/buzz): envelope → GCC-PHAT; joint all-pairs WLS |
| `bias.py` | per-receiver constant delay learned from validation residuals (Kalman; DCF77 ground wave trusted most) |
| `iono.py`, `globaliono.py` | live ionosondes (GIRO/KC2G), NOAA; PyIRI + assimilation; h prior |
| `ionoprof.py` | electron-density profile, Breit–Tuve virtual height, ray tables (experimental; worse than mirror in benchmark) |
| `transmitters.py` | EiBi schedules + site coordinates, refined by KiwiSDR `refs.cjson` |
| `receivers.py`, `kiwimeta.py` | receiver directories (6 sources, refreshed every 30 min); Kiwi metadata |
| `coverage.py` | global coverage map (expected error with best 6 receivers) |
| `live.py` | listening layer: live audio, WAV recording, whitelisted decoders |
| `stability.py` | measurement-instability flag (informational only) |
| `doctor.py`, `mcp_server.py` | health/freshness, MCP tools |
| `ui/` | Flask + CesiumJS UI (design language: light, america.gov-like; no neon/cyan) |

Data (not in git): `data/` (recordings, `validation.jsonl`, `residuals.jsonl`, `station_quality.json`, `campaign.log`, `audio/`),
`data_receivers/`, `data_tx/`, `data_iono/archive/`, `vendor/`.

## RULES (non-negotiable)
- **At most 6 KiwiSDRs per measurement** (KiwiSDR community etiquette per IP). One measurement at a time (`data/.measure.lock`).
  A Kiwi is used at most every 45 min (`select.REST_S`). Stop any recording that enters a reconnect loop immediately.
- **No targeting of individuals**: do not locate private persons, hobby or pirate operators. Broadcasters, time stations,
  public reference lists and stations whose location is publicly documented by the community are in scope.
- Decoders are a whitelist (`live.DECODERS`). Never add pager (POCSAG/FLEX/GSC) or caller-ID (CLIPFSK) decoders.
- Do not redistribute receiver directory data (it contains operators' contact details); fetch it locally.
- websdr.org list is not open for automated reuse — do not scrape it.
- No probing of individual receivers outside normal recording/listening; one request per directory per refresh.
- Report honestly: error, 95 % region, *ambiguous* and *unstable* flags.
- Git: no AI signatures in commits; never push without the maintainer asking.

## Findings (proven — read before changing things)
- HF receivers should be ~400–2600 km from the transmitter; close receivers (near-vertical reflection) cut position sensitivity ~3×.
- Time stations: search the pulse edge 0–30 ms after the second / 0.1 s (WWV tick is a 1000 Hz tone).
- Mirror model + ionosonde h prior beats PyIRI ray tracing in our benchmark (RWM: 17.5 vs 60.8 µs RMS).
- KiwiSDR processing delay (28.9 ms) is common to all Kiwis; inter-receiver offsets come from GPS fix rate / firmware / mode → DCF77 calibration.
- Web-888 timestamps (one sample tested) update once per second with ~0.6 ms jitter → not usable for precise TDoA.
- Disabled because they made the benchmark worse: Hampel glitch filter (`pulse.HAMPEL`, `audiotdoa.HAMPEL`), instability σ inflation.
- Pulse edges (carrier-keyed, RWM): 10 µs bins + 150 µs Gaussian derivative filter (synthetic: std 50→19 µs; RWM 8.1→5.5 km). Tone ticks (WWV) keep the coarse 50 µs method (fine filter made WWV 63→139 km).
- Blind validation: solver and receiver selection never see the true coordinate (search box from receivers / a rough region 150–400 km off the truth); truth is used only for scoring. Test: same estimate with and without `truth.json`.
- With 5 receivers, 4 unknowns (lat, lon, T0, h) are nearly degenerate → the h prior is essential; rival-solution check catches failures.

## Listening layer
Live audio from one KiwiSDR (normal listener load), falls back to the next receiver after 12 s of silence, max 30 min.
Decoders: CW (tone-locked ±50 Hz filter), RTTY 45.45 Bd, APRS/AFSK1200, EAS/SAME, DTMF. WAV recordings in `data/audio/`.
