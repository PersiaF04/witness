# Witness API contract (backend on http://127.0.0.1:8787, frontend served by the same app at /)

GET /api/geocode?q=<address or "lat, lng">  -> {"lat":29.75,"lng":-95.36,"label":"..."}

GET /api/businesses?lat=&lng=&radius=100   (List 1)
-> {"crash":{"lat":..,"lng":..},"premises":[
   {"id":"osm-node-123","name":"Westheimer Shell","kind":"business|residence",
    "lat":..,"lng":..,"distance_m":42,
    "address":{"line":"1001 Westheimer Rd","city":"Houston","state":"TX","zip":"77006","full":"1001 Westheimer Rd, Houston, TX 77006"},
    "phone":"+1 713 ...|null","website":"https://...|null","email":null,
    "sources":["openstreetmap","nominatim"]}]}

POST /api/scan  body {"lat":..,"lng":..,"premises":[<premise objects from above>], "limit":8}   (List 2)
-> text/event-stream, one JSON per "data:" line:
   {"type":"start","total":8}
   {"type":"walking","premise_id":"..","lat":..,"lng":..,"heading":135,"step":"Opening Street View"}
   {"type":"result","premise_id":"..","camera_visible":true,"where":"Dome camera above door","confidence":0.9,
    "evidence_url":"/evidence/<file>.png"}
   {"type":"done","cameras":4}
   Rule: camera_visible is only true when confidence >= 0.7 and an evidence image exists.

GET /evidence/<file>.png  -> the screenshot that shows the camera.
