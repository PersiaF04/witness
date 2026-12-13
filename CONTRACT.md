# Witness API contract (backend on http://127.0.0.1:8787, frontend served by the same app at /)

GET /api/geocode?q=<address or "lat, lng">  -> {"lat":29.75,"lng":-95.36,"label":"..."}

GET /api/businesses?lat=&lng=&radius=100   (List 1)
-> {"crash":{"lat":..,"lng":..},"premises":[
   {"id":"osm-node-123","name":"Westheimer Shell","kind":"business|residence",
    "lat":..,"lng":..,"distance_m":42,
    "address":{"line":"1001 Westheimer Rd","city":"Houston","state":"TX","zip":"77006","full":"1001 Westheimer Rd, Houston, TX 77006"},
    "phone":"+1 713 ...|null","website":"https://...|null","email":null,
    "sources":["openstreetmap","nominatim","westkite"],
    "owner_of_record":{"name":"1401 S CONGRESS LLC","type":"llc",   (West Kite property records; absent if unknown)
       "mailing_address":"803 W ELIZABETH ST, AUSTIN, TX 78704",
       "registered_agent":{"name":"..","address":"..|null"},        (companies only, state registry)
       "officers":[{"name":"..","title":"Manager"}]},                (names and titles only)
    "property":{"id":"property:<uuid>","type":"Retail","sqft":1099},
    "aerial_url":"/api/aerial/property:<uuid>",          (free public aerial JPEG, parcel outlined)
    "camera_hint":{"text":"Low voltage - CCTV install","date":"2021-03-01"},   (security/alarm/camera permit;
       a hint only: it never sets camera_visible)
    "westkite_occupants":["Sabah Shoes LLC","Imogene and Willie"]}]}   (business names registered at the parcel)
   "parcels":[{"property_id":"..","owner_name":"..","address":"..","outline":<GeoJSON Polygon>}]  (top level)
   Parcels within the radius that no premises sits on are added as "kind":"parcel" premises
   (address and owner_of_record from the county roll), so homes missing from OSM are covered.
   GET /api/aerial/<property_id> -> image/jpeg (404 when no public aerial).
   West Kite (WESTKITE_API_KEY) only adds these fields; it never overwrites address or phone. Only
   /v1/properties, /v1/owners/{name}/officers, /v1/find (properties, permits) and the free
   /v1/properties/{id}/image are called, never /v1/research or /v1/contacts.
   The letter is addressed to the business and cc's the owner of record (c/o registered agent for companies).

POST /api/scan  body {"lat":..,"lng":..,"premises":[<premise objects from above>], "limit":8}   (List 2)
-> text/event-stream, one JSON per "data:" line:
   {"type":"start","total":8}
   {"type":"walking","premise_id":"..","lat":..,"lng":..,"heading":135,"step":"Opening Street View"}
   {"type":"frame","premise_id":"..","jpeg":"<base64 JPEG, ~640 px wide>","source":"agent"|"mirror"}
     (live view: "agent" = the AutoCua agent's own headless Chrome; "mirror" = our own page on the
      same view, panning, used only if the agent's browser can't be reached; at most 2 per second per premises,
      from the walking event until that premises' result; show the latest one, drop the rest)
   {"type":"result","premise_id":"..","camera_visible":true,"where":"Dome camera above door","confidence":0.9,
    "evidence_url":"/evidence/<file>.png","evidence_zoom_url":"/evidence/<file>-zoom.png|null"}
   {"type":"result","premise_id":"..","camera_visible":false,"no_imagery":true,"where":"No public street imagery here",...}
     (no Google outdoor panorama within 50 m, or no GOOGLE_MAPS_API_KEY: unknown, not a no-camera finding; show grey)
   {"type":"done","cameras":4}
   Street View is opened on Google's own outdoor pano (Street View metadata API, source=outdoor, copyright Google),
   never a user photosphere; if AutoCua drifts onto a user photo, the vision check of our pano decides alone.
   Rule: camera_visible is only true when AutoCua AND a Claude vision check of the evidence
   image both see a camera, confidence (the lower of the two) >= 0.7, and an evidence image exists.
   When the vision check boxes the camera, evidence_url has a magenta (#d6127e) ring around it and
   evidence_zoom_url is a 2x crop around the camera; otherwise evidence_zoom_url is null.
   Mapillary (MAPILLARY_TOKEN): images within 40 m facing the premises (+-35 deg) get the same vision check
   (no browser); a camera found there emits "source":"mapillary", "captured_at" (ms) and "street_view_url" = the
   Mapillary viewer link. No Google pano -> AutoCua walks the Mapillary viewer; neither -> no_imagery.
   Optional "final": true -> 6 nearest named/addressed premises, 3 at once; >90 s per premises -> "Took too long, skipped".
   AutoCua gets 55 s of that: past it, its premises is judged by the vision check alone (like a drift onto a
   user photo), and a finished walk waits at most 10 s more for the Mapillary check.
POST /api/warmup -> {"ok":true}  (opens Maps once, clears the consent page)
GET /api/geocode also takes "lat lng", degrees with N/S/E/W, DMS and Google Maps URLs; out of range -> 400.

GET /evidence/<file>.png  -> the screenshot that shows the camera (ringed in magenta when found).

GET /api/area?lat=&lng= -> {"lat","lng","bullets":[{"id","text","source":"West Kite"}]}
   0-5 one-line bullets (traffic, crime, land_use, transit, sales), each saying where footage is likely.
   West Kite lookup + recent sales, cached in data/cache/area-<lat4>_<lng4>.json (replays cost $0);
   live spend capped at $2 (data/cache/area-spend.json). A category that errors or isn't covered is left out.
   The frontend (area.js) fetches it when a scan starts; practice mode (?demo, *.vercel.app) shows nothing.
