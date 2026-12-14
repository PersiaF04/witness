# Witness

From a US crash location to footage-preservation letters, in minutes.

**Launch film (latest build):** [narrated pitch](video/witness-launch-film.mp4) ([9:16](video/witness-launch-film-9x16.mp4)) · [first cut](video/witness-launch-film-v1.mp4) ([9:16](video/witness-launch-film-v1-9x16.mp4)) · [source](video/).
**Live demo:** https://witness-footage.vercel.app · **Earlier demo video:** https://witness-footage.vercel.app/witness-demo.mp4
(also in the repo at [docs/video/witness-demo.mp4](docs/video/witness-demo.mp4); script in [docs/video/script.md](docs/video/script.md)).

![Witness after a practice run in Austin: four premises with a camera listed with their evidence images, and a drafted preservation letter to Congress Avenue Fuel with an Approve letter button](docs/gallery/4-letter.png)

Built at the Algosoup FDE Hackathon (13 Dec 2026) for the Swans "Find the footage"
client challenge. When a crash claim depends on video, the footage sits on a nearby
shop, gas-station or home camera and is overwritten on the owner's schedule. Firms
mail preservation letters fast — but today a person finds candidate premises by
hand, and the step gets skipped. Witness does the finding.

- **List 1:** nearby businesses within 100 m with mailable address, phone and
  website (OpenStreetMap + Nominatim — public data, no API keys).
- **List 2:** premises with a security camera visible on street-level imagery. An
  AutoCua computer-use agent walks Street View premise by premise, and Claude
  judges each frontage. A camera only counts with confidence ≥ 0.7 **and** an
  evidence image a judge can check.
- One **Approve** per drafted preservation letter. Nothing is sent from the demo.

## Quickstart

```bash
pip install fastapi uvicorn httpx
uvicorn backend.app:app --port 8787
```

Open http://127.0.0.1:8787, type a crash address or `lat, lng`, press
**Find footage**. `frontend/mock.html` shows the same flow on sample data.

### Before the final

- Start the server, then run `curl -X POST http://127.0.0.1:8787/api/warmup` once: it opens headless Chrome on Google Maps and clears the consent page, so the first live run doesn't stall on a cold browser.
- Put `WESTKITE_API_KEY=` in `.env`: List 1 then shows each premises' owner of record and property type from West Kite property records (cached on disk, so repeat runs are free), and the letter gets a cc line to the owner.
- Put `MAPILLARY_TOKEN=` (free client token from mapillary.com/dashboard/developers, no billing) in `.env`: List 2 then also checks Mapillary street photos facing each premises, and still works with no Google Maps key.
- Paste the coordinate as given: `30.2496, -97.7494`, `30.2496° N, 97.7494° W`, DMS (`30°14'58.6"N 97°44'57.8"W`) or a Google Maps link all work.
- A coordinate that isn't one of the five samples runs in final mode: the 6 nearest named or addressed premises, 3 at once, and any premises taking over 90 s is skipped so the walk always finishes.

## Architecture

![Hand-drawn architecture in four stacked bands. Band 1, Input: the crash coordinate in any format (decimal, DMS or a Google Maps link). An arrow labelled "where is the crash?" goes down to band 2, List 1, who is nearby and how to write to them, every premises within 100 m: OpenStreetMap Overpass + Nominatim (premises, mailable addresses); residential frontages sampled along the street; contacts from business websites + Claude web search, each with its source; West Kite property records (owner of record, registered agent, occupants, parcels OSM missed, outlines, security permits as a hint only, aerials). An arrow labelled "each premises" goes down to band 3, List 2, who has a camera (no photo, no claim): the AutoCua computer-use agent walks street-level imagery building by building and streams "What the agent sees" frames over SSE; it opens Google Street View outdoor panos (via the metadata API) or Mapillary street photos; each frame goes to a Claude vision check, whole image then tiled zoom on a miss, and a camera seen at confidence 0.7 or more gets a magenta ring and a zoom crop. Band 4, What the firm gets: "live frames + findings" feed FastAPI's SSE stream to a 3D MapLibre map and side panel with disk cache and replay; "camera + picture" leads to drafted preservation letters, one human Approve each, nothing sent; a long arrow "List 1 rows" from West Kite leads to the CSV export of both lists and printable letters.](docs/architecture/overview.svg)

Editable scene: [`docs/architecture/overview.excalidraw`](docs/architecture/overview.excalidraw).
Re-render with `node docs/architecture/render.mjs docs/architecture/overview.excalidraw`
(set `PLAYWRIGHT_FROM` to a `package.json` whose folder has `@playwright/test` installed).
Screenshots for the Devpost gallery are in [`docs/gallery/`](docs/gallery/).

### Street-level imagery: Street View or Mapillary

For each premises the agent first asks Google's free Street View metadata API for the
nearest **outdoor** panorama facing the building (`backend/panos.py`), so it never lands
inside a shop. With `MAPILLARY_TOKEN` set, it also checks Mapillary street photos taken
near the premises whose compass heading points at it (`backend/mapillary.py`); those are
downloaded and judged with the same Claude vision check, with no browser and no Google key.

### West Kite property records

With `WESTKITE_API_KEY` set, List 1 gains each premises' owner of record, registered agent
and occupants (`backend/westkite.py`), and the letter gets a cc line to the owner. Around
the crash, West Kite also adds parcels OpenStreetMap missed, parcel outlines on the map,
aerials and security or alarm permits (`backend/westkite_area.py`). A permit is a hint
only: it never counts as a camera. Every call is cached on disk.

### Live agent view

While the AutoCua agent walks a premises, the side panel's "What the agent sees" shows its
browser about twice a second: `backend/liveview.py` attaches to the agent's own Chrome over
CDP and pushes small JPEG frames on the scan's SSE stream. The last frame also serves as an
evidence fallback when the agent's own screenshot is missing.

## How it works

<details><summary>Request flow (Mermaid)</summary>

```mermaid
flowchart LR
    A[Crash address or lat,lng] --> G[/api/geocode]
    G --> B[/api/businesses<br/>OSM Overpass + Nominatim]
    B --> L1[List 1: mailable businesses]
    B --> S[/api/scan<br/>SSE]
    S --> W[AutoCua agent walks<br/>Street View per premise]
    W --> J[Claude judges each frontage]
    J -->|confidence >= 0.7 + evidence image| L2[List 2: cameras]
    J -->|otherwise| X[no claim]
    L2 --> D[Draft preservation letter]
    D --> H[Human approves each letter]
```

</details>

1. **Geocode** the crash (Nominatim, US).
2. **Nearby premises** within 100 m from one Overpass query — named businesses
   plus addressed buildings — with reverse-geocoding to complete mailable
   addresses at a policy-respecting 1 req/s.
3. **Scan** streams over SSE: the agent walks each frontage, screenshots, and a
   camera is claimed only when confidence ≥ 0.7 and an evidence image exists.
   Evidence images are served back at `/evidence/<file>.png`.
4. **Letters** are drafted per camera premises; a human approves each. No camera
   claim → no letter. Nothing is mailed.

See `CONTRACT.md` for the API, `SUBMISSION.md` for the Devpost write-up and
`PITCH.md` for the 3-minute demo script.

## Rules we kept to

- Public data only; no business or resident is contacted.
- A camera claim without a visible evidence image does not count — we only claim
  what a judge can see.
- Letters are drafts for human approval, nothing is sent.

## Layout

```
backend/    FastAPI app: geocode, businesses, scan (SSE), evidence, serves frontend/
frontend/   Vanilla JS + MapLibre 3D map UI (mock.html is a static sample-data walkthrough)
CONTRACT.md API contract between the lanes
```
