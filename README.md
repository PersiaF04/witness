# Witness

From a US crash location to footage-preservation letters, in minutes.

**Demo video (about 64 s):** [docs/video/witness-demo.mp4](docs/video/witness-demo.mp4) — script in [docs/video/script.md](docs/video/script.md).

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

![Hand-drawn architecture in four bands. Band 1, Paralegal (browser): types the crash address, watches the map, presses Approve; an arrow labelled "crash address" goes down to band 2, Witness API (FastAPI), which finds the crash, lists premises within 100 m and streams the camera hunt. Three arrows fan out into band 3: "who is nearby?" to List 1, OpenStreetMap + Nominatim; "how to reach them?" to Contacts, business websites + Claude web search (sourced); "who has a camera?" to List 2, AutoCua walks Street View + Claude vision check. Arrows labelled "mailing address", "phone, email" and "only confidence >= 0.7 with a picture" lead into band 4, What the firm gets: evidence images + preservation letters, one Approve each.](docs/architecture/overview.svg)

Editable scene: [`docs/architecture/overview.excalidraw`](docs/architecture/overview.excalidraw).
Re-render with `node docs/architecture/render.mjs docs/architecture/overview.excalidraw`
(set `PLAYWRIGHT_FROM` to a `package.json` whose folder has `@playwright/test` installed).
Screenshots for the Devpost gallery are in [`docs/gallery/`](docs/gallery/).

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
frontend/   Vanilla JS + Leaflet UI (mock.html is a static sample-data walkthrough)
CONTRACT.md API contract between the lanes
```
