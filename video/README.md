# Witness launch film

- [`witness-launch-film.mp4`](witness-launch-film.mp4): the narrated version. 1920×1080, 30 fps, 73.8 s, music, an ElevenLabs pitch voice-over and burned-in captions. [9:16 cut](witness-launch-film-9x16.mp4).
- [`witness-launch-film-v1.mp4`](witness-launch-film-v1.mp4): the first cut, with the same picture and a calmer local Kokoro voice. [9:16 cut](witness-launch-film-v1-9x16.mp4).
- The 9:16 cuts are letterboxed over a blurred copy of the film.
- Credits and licences: [`CREDITS.md`](CREDITS.md).

## Shots

| Time | Beat | Picture |
| --- | --- | --- |
| 0:00 | Hook | A Midtown Atlanta street: "Somewhere on this street, a camera saw the crash." |
| 0:05 | Problem | South Congress, Austin, with a camera's REC overlay: the footage proves fault, sits on a stranger's camera and is overwritten in days. |
| 0:18 | Title | The Witness ring and wordmark; the camera zooms through the ring. |
| 0:22 | Crash location | Real UI: the Atlanta sample crash is clicked, the 3D map flies in, 25 places within 100 m are listed. |
| 0:33 | Agent walks | Real UI: the agent's marker walks the street, then "What the agent sees" finds the camera. |
| 0:44 | The find | The street photo from the opening: a scan sweeps left, the ring lands on a dome camera, the evidence card (confidence 0.80) and a second camera follow. |
| 0:53 | The letter | Real UI: the drafted preservation letter, then one human Approve. |
| 1:02 | Proof | 25 places, 8 frontages walked, 2 cameras, 2 letters, from the recorded run. |
| 1:06 | End card | "Every crash has a witness. Witness finds it.", the repo and the live demo. |

## Rebuild

1. Serve the app offline: `cd frontend && python -m http.server 8811`. The `?demo` URL replays the recorded run, so no API is called.
2. Capture: `python video/capture/capture.py <frames-dir>`, then `python video/capture/build_clip.py <frames-dir> run.mp4`, and cut `film/assets/ui/` from it (map 0.4–11.4 s; walk 11–38.8 s at 2.5×; letter from 47 s).
3. Voice: with `ELEVENLABS_API_KEY` set, run `node voice-elevenlabs.mjs` in `video/film/`. It voices every line in `assets/vo/lines.json` (the pitch script, its voice and settings), then `vo-captions.mjs` refits the captions, the on-screen lines, the VO clips and the music ducking to the voice's own timings. `node voice-elevenlabs.mjs v7` redoes one line.
4. Render from `video/film/`: `hyperframes render --quality delivery -o renders/film.mp4`, re-encode with x264 CRF 19, then `python video/vertical/make_vertical.py <film.mp4> <out-9x16.mp4>`.
