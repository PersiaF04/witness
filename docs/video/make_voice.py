"""Generate narration (and a music bed) for the demo with ElevenLabs, then build the voiced cut.

Reads ELEVENLABS_API_KEY from the environment or the repo's .env (never printed).
Writes voice/<scene>.mp3 and voice/music.mp3, then runs build.py --voice.
"""
import json, os, pathlib, subprocess, sys, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
VOICE_ID = "nPczCjzI2devNBz1zQrb"  # Brian: deep, warm narrator
def key():
    if os.environ.get("ELEVENLABS_API_KEY"): return os.environ["ELEVENLABS_API_KEY"]
    for env in (HERE.parents[1] / ".env", pathlib.Path("C:/Users/persi/src/witness-scan/.env")):
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith("ELEVENLABS_API_KEY="): return line.split("=", 1)[1].strip().strip('"')
    sys.exit("ELEVENLABS_API_KEY not found")
K = key()
def post(url, body, out):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"xi-api-key": K, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    with urllib.request.urlopen(req, timeout=120) as r: out.write_bytes(r.read())
    print("wrote", out.name)
vd = HERE / "voice"; vd.mkdir(exist_ok=True)
force = "--force" in sys.argv
for s in json.loads((HERE / "scenes.json").read_text(encoding="utf-8")):
    out = vd / f"{s['id']}.mp3"
    if out.exists() and not force: continue
    post(f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}?output_format=mp3_44100_128",
         {"text": s["say"], "model_id": "eleven_multilingual_v2",
          "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.3}}, out)
music = vd / "music.mp3"
if not music.exists():
    try:
        post("https://api.elevenlabs.io/v1/sound-generation",
             {"text": "minimal cinematic documentary underscore, soft low pulse and gentle piano, tense then hopeful, no drums, no vocals",
              "duration_seconds": 30, "prompt_influence": 0.5}, music)
    except Exception as e:
        print("music skipped:", e)
if "--no-build" not in sys.argv:
    subprocess.run([sys.executable, str(HERE / "build.py"), "--voice"], check=True)
