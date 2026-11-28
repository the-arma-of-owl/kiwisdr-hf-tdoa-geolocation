# KiwiSDR HF TDoA Geolocation — locate shortwave radio transmitters with public SDRs

<p align="center"><img src="docs/demo.gif" alt="GRGN demo: global coverage, live ionosphere, on-air transmitters, RWM located within 3 km, listening and decoding" width="100%"></p>

**English** · [Türkçe](README.tr.md) · [Русский](README.ru.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · [हिन्दी](README.hi.md)

> ⚠️ **Work in progress.** This is an active research prototype. Methods, accuracy numbers and the API change often. Expect rough edges.

**GRGN** (Global RF Geolocation Network) finds where an HF (shortwave, 3–30 MHz) radio transmitter is, using
**time difference of arrival (TDoA)** between GPS-timestamped recordings from the public **KiwiSDR** network.
It models the **ionosphere** (multi-hop skywave propagation), validates itself continuously against transmitters
whose positions are known, and reports every result with an **error estimate and a 95 % confidence region**.

## Features
- **Multi-hop skywave solver** — per-receiver hop count, ionospheric height from live ionosondes, multi-start search
  with *rival / mirror solution* detection (results are flagged as *ambiguous* when two places fit almost equally well).
- **Pulse & audio methods** — time stations (RWM, WWV…) by pulse folding with µs-level edge timing; broadcasts / voice /
  music by envelope **GCC-PHAT** with joint all-pairs weighted least squares.
- **Smart receiver selection** — GDOP-optimal choice of ≤ 6 KiwiSDRs, GPS-health and firmware aware, load spreading.
- **Live global ionosphere** — PyIRI (IRI) background corrected with real-time GIRO ionosondes; effective solar index fitted.
- **Known-transmitter database** — EiBi schedules + KiwiSDR TDoA reference list (≈1 600 sites, 6 000 broadcasts).
- **Self-validation campaign** — measures on-air known transmitters automatically, learns per-receiver delays (Kalman),
  calibrates receivers with DCF77 ground wave.
- **Coverage map** — expected location error anywhere on Earth with the best 6 receivers.
- **Listening layer** — live audio from one KiwiSDR in the browser, WAV recording, decoders (CW/Morse, RTTY, APRS, EAS/SAME, DTMF).
- **3D web UI** — CesiumJS globe, light design. *(UI text is currently Turkish; English UI is planned.)*
- **Agent-ready** — `AGENTS.md`, single CLI `bin/grgn`, **MCP server** for AI assistants, self-check `doctor` that detects stale data and upstream updates.

## Results so far (honest numbers)
| Test | Method | Receivers | Error | 95 % region |
|---|---|---|---|---|
| DCF77 77.5 kHz (ground wave) | correlation | 5 | 6 km | – |
| RWM 9996 kHz (Moscow) | pulse, multi-hop | 8 | **3 km** | 75 km |
| RWM 4996 kHz | pulse, multi-hop | 5 | 45 km (flagged *ambiguous*) | 875 km |
| WWV 5000 kHz (USA) | pulse, multi-hop | 5 | 63 km | 129 km |
| Radio Gloria 6140 kHz (broadcast) | audio GCC-PHAT | 8–9 | 26–30 km | 350–390 km |

Typical HF accuracy is **tens of km**. Results depend strongly on receiver geometry, frequency and ionosphere.
Validation statistics accumulate automatically (`bin/grgn doctor` shows the current median).

## Quick start
```bash
git clone https://github.com/the-arma-of-owl/kiwisdr-hf-tdoa-geolocation.git
cd kiwisdr-hf-tdoa-geolocation
bin/grgn setup          # venv, dependencies, kiwiclient, receiver & transmitter data
bin/grgn test           # regression tests
bin/grgn serve          # UI → http://127.0.0.1:8765
```
Optional decoders: `multimon-ng`, `minimodem`. Python ≥ 3.11.

```bash
bin/grgn onair 9996                                   # known transmitters on air now
bin/grgn validate --name rwm --khz 9996 --lat 56.7333 --lon 37.6633 --tx "RWM, Taldom"
bin/grgn locate   --name x   --khz 4625 --lat 60 --lon 30   # unknown signal (lat/lon = rough region)
bin/grgn doctor --fix                                 # health check, refresh stale data
```

## How it works (short)
1. Pick ≤ 6 public KiwiSDRs around the target (GDOP-optimal, 400–2600 km for HF).
2. Record 30–60 s of IQ with per-packet GPS timestamps simultaneously.
3. Extract arrival times: pulse-edge derivative (time stations) or GCC-PHAT of the AM envelope (audio).
4. Solve for position, emission time and effective ionospheric height with a multi-hop mirror model; check rival minima;
   estimate uncertainty with jackknife and cost-surface analysis.
5. Correct with learned receiver delays; flag ambiguous / unstable results.

## For AI agents
Read **[AGENTS.md](AGENTS.md)**. MCP tools (`.mcp.json`): `doctor, onair, validate, locate, runs, run_result,
validation_summary, benchmark, listen_decode`. Every change must be checked with `bin/grgn bench` before/after.

## Rules & ethics
- **At most 6 KiwiSDRs per measurement** (KiwiSDR community etiquette for one IP), one measurement at a time,
  each receiver used at most every 45 min. These are volunteer-run receivers — be gentle.
- **No targeting of individuals**: the project is for broadcasters, time stations and publicly documented stations —
  not for locating private persons or hobby/pirate operators. Decoders for personal messages (pagers, caller-ID) are deliberately excluded.
- Listening to broadcasts is generally legal; recording or sharing the *content* of private communications may not be. You are responsible for local law.

## Limitations
- Receivers are unevenly distributed: oceans, Africa, Russia/Central Asia have poor geometry.
- HF propagation is complex (E/F layers, O/X modes, multipath); a simple mirror model still beats full ray tracing here, but not always.
- Web-888 timestamps tested so far were not accurate enough for TDoA; classic WebSDR provides audio only.

## Credits
KiwiSDR & kiwiclient (John Seamons), hcab14/TDoA (Christoph Mayer), PyIRI, GIRO / KC2G ionosonde data, NOAA SWPC,
EiBi shortwave schedules, KiwiSDR TDoA reference list, CesiumJS, Esri basemaps, multimon-ng, minimodem.
Ideas from mlat-server / mlat-ng, multi-coherent-kiwisdr, falochronos-atdoa and HamSCI.

## License
MIT — see [LICENSE](LICENSE).
