// Voice the launch film with ElevenLabs, then refit captions and VO timings.
//
//   node voice-elevenlabs.mjs            # generate every line in assets/vo/lines.json
//   node voice-elevenlabs.mjs v7 v9      # regenerate only these lines
//
// The API key comes ONLY from the ELEVENLABS_API_KEY environment variable (on Windows, the
// user-scope variable is read too, for a key set after this shell started). It is never
// printed, logged or written to disk. Writes assets/vo/<id>.mp3 and assets/vo/<id>.align.json
// (ElevenLabs character timings), levels each line to -18 LUFS with ffmpeg, then runs vo-captions.mjs.
import { execFileSync } from "node:child_process";
import { readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const vo = join(here, "assets", "vo");
const cfg = JSON.parse(readFileSync(join(vo, "lines.json"), "utf8"));

function apiKey() {
  if (process.env.ELEVENLABS_API_KEY) return process.env.ELEVENLABS_API_KEY.trim();
  if (process.platform === "win32") {
    try {
      const v = execFileSync("powershell", ["-NoProfile", "-Command",
        "[Environment]::GetEnvironmentVariable('ELEVENLABS_API_KEY','User')"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
      if (v) return v;
    } catch { /* fall through */ }
  }
  console.error("ELEVENLABS_API_KEY is not set. Set it in the environment and re-run; nothing was generated.");
  process.exit(2);
}

const key = apiKey();
const only = new Set(process.argv.slice(2));
const voiceId = process.env.ELEVENLABS_VOICE_ID || cfg.voice.voice_id;

for (const line of cfg.lines) {
  if (only.size && !only.has(line.id)) continue;
  const text = line.phrases.join(" ");
  const res = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${voiceId}/with-timestamps?output_format=mp3_44100_128`, {
    method: "POST",
    headers: { "xi-api-key": key, "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ text, model_id: cfg.voice.model_id, voice_settings: cfg.voice.voice_settings }),
  });
  if (!res.ok) {
    console.error(`${line.id}: ElevenLabs answered HTTP ${res.status}: ${(await res.text()).slice(0, 300)}`);
    process.exit(1);
  }
  const body = await res.json();
  // level every line to -18 LUFS speech with -1.5 dBTP headroom, so it sits over the ducked bed
  const raw = join(vo, `${line.id}.raw.mp3`);
  writeFileSync(raw, Buffer.from(body.audio_base64, "base64"));
  execFileSync("ffmpeg", ["-v", "error", "-y", "-i", raw, "-af", "loudnorm=I=-18:TP=-1.5:LRA=7", "-ar", "44100",
    "-c:a", "libmp3lame", "-b:a", "160k", join(vo, `${line.id}.mp3`)]);
  unlinkSync(raw);
  writeFileSync(join(vo, `${line.id}.align.json`), JSON.stringify({ text, alignment: body.alignment }, null, 1));
  const a = body.alignment.character_end_times_seconds;
  const len = a[a.length - 1];
  console.log(`${line.id}: ${len.toFixed(2)} s (slot ${line.slot} s)${len > line.slot ? "  <-- longer than its slot" : ""}`);
}

execFileSync(process.execPath, [join(here, "vo-captions.mjs")], { stdio: "inherit" });
