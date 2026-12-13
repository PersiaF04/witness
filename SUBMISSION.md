# Witness — find the footage before it is overwritten

**Swans "Find the footage" client challenge · Algosoup FDE Hackathon · 13 December 2026**

## The problem, and what it costs

When someone is hurt in a crash that was another driver's fault, their personal-injury
firm has to prove fault before the insurer pays a cent. It is often one driver's word
against the other's — video settles it.

That video almost never belongs to the firm. It sits on a camera owned by a nearby
shop, gas station or homeowner, and it is **overwritten on the owner's schedule** —
sometimes in days. Nobody is required to keep it, so the firm mails a
footage-preservation letter to every nearby premises, as fast as it can.

Today a person finds those premises **by hand on Google Maps and Street View** — and
the step gets skipped when the team is busy. When it is skipped or slow, the footage
is overwritten, the evidence that would prove fault is gone, and with it the claim.
On "no win, no fee" pricing, the firm earns nothing either.

Swans has already automated **list 1** (the nearby-business list) for a client.
**List 2 — spotting which premises actually have a visible camera — is the part it
had not built. That is what we built.**

## What Witness does

Type a US crash location. In minutes, a paralegal gets:

- **List 1 — nearby businesses.** Every premises within ~100 m with a mailable
  postal address (number, street, city, state, ZIP), phone and website where public
  data has them.
- **List 2 — premises with a visible camera.** A computer-use agent walks Street
  View frontage by frontage around the crash. A premises only reaches this list when
  a camera is judged visible **and** an evidence screenshot exists that a human can
  check. No evidence, no claim.
- **Drafted preservation letters.** For each camera premises, a letter naming the
  premises, the mailable address, the incident window and where the camera was seen.
  **A human approves each letter. Nothing is mailed from the app.**
- **Take it with you.** Both lists download as CSV in one click, and approved
  letters print one-per-page with firm, paralegal and date filled once.
- **Works on a phone.** The whole flow — map, live agent walk, evidence photos,
  letters — is checked at 390 px.

## How it works, step by step

1. **Locate.** The paralegal types a crash address or `lat, lng`. Nominatim geocodes
   it (US only, per the brief).
2. **List 1.** One Overpass query pulls named businesses *and* addressed buildings
   (so homes count too) within 100 m. Nominatim reverse-geocoding fills missing
   address parts at a policy-respecting 1 request/second. A premises is kept only
   if it is mailable or a named business.
3. **List 2 — the scan.** For each premise, an AutoCua computer-use agent opens
   Street View at the right position and heading, pans across the frontage and takes
   screenshots. Claude judges each view: is a camera visible, where, and with what
   confidence? A frame counts only at **confidence ≥ 0.7 with a saved evidence
   image** — the screenshot is served back to the UI for a judge to verify.
4. **Live on the map.** Results stream over SSE; pins flip magenta as cameras are
   confirmed while the agent keeps walking.
5. **Human approves.** Click a camera premises → read the drafted preservation
   letter → **Approve**. One approval per letter; nothing is sent. If the agent saw
   no camera, there is no letter to approve — we only claim what the evidence shows.

## How we tested, and what does not work yet

- Ran the brief's five coordinates (three commercial, two residential) through
  list 1 and checked that returned addresses are complete enough to mail.
- Eyeballed evidence images ourselves: a premises only counts if a human judge can
  see the camera too.
- **Honest limits:** Street View imagery age varies — a camera fitted after the last
  imagery pass will not appear; on dense residential streets the agent sometimes
  needs extra pans to find the right frontage; Nominatim rate limits bound how many
  reverse lookups we run per search; letters are drafts for human approval, not
  legal review; and per the rules nothing contacts any business or resident — the
  held-back final coordinate is fresh to us too.

## Built with

- **Backend:** Python, FastAPI, `httpx`. Endpoints per `CONTRACT.md`:
  `/api/geocode`, `/api/businesses`, `/api/scan` (SSE), `/evidence/<file>.png`.
- **List 1:** OpenStreetMap Overpass + Nominatim — public data, no API keys,
  usage-policy-respecting.
- **List 2:** AutoCua computer-use agent driving Google Street View (Mapillary as a
  second source); Claude judges each frontage screenshot.
- **Frontend:** vanilla JS + Leaflet, served by the same app. Designed for a
  non-technical paralegal: one input, one button, a three-step progress story,
  cameras as big photo cards, one Approve per letter — on desktop and phone.

## What is next

- Residential doorbell-camera heuristics (Ring-style devices are easy to miss).
- Re-walk passes at different headings, and fallback to other imagery sources when
  Street View coverage is thin.
- Export approved letters straight into the firm's mailing workflow — the last
  manual step left.
