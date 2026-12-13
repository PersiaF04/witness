"""Assemble the Witness demo video from rec/ (record.py) and voice/ (make_voice.py).

python build.py --voice   -> witness-demo.mp4 (narration + music bed)
python build.py           -> witness-silent.mp4 (same cut, captions only)
"""
import json, os, pathlib, shutil, subprocess, sys, textwrap

HERE = pathlib.Path(__file__).resolve().parent
BIN = pathlib.Path(os.environ.get("FFMPEG_BIN", "C:/Users/persi/AppData/Local/Microsoft/WinGet/Packages/"
      "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.1-full_build/bin"))
FF, FP = str(BIN / "ffmpeg"), str(BIN / "ffprobe")
REC, VOICE, WORK = HERE / "rec", HERE / "voice", HERE / "build"
voiced = "--voice" in sys.argv
scenes = json.loads((HERE / "scenes.json").read_text(encoding="utf-8"))
marks = {**json.loads((REC / "marks.json").read_text()),
         **(json.loads((REC / "marks_real.json").read_text()) if (REC / "marks_real.json").exists() else {}),
         **({"l" + k: v for k, v in json.loads((REC / "marks_letter.json").read_text()).items()} if (REC / "marks_letter.json").exists() else {}),
         **({"t" + k: v for k, v in json.loads((REC / "marks_tips.json").read_text()).items()} if (REC / "marks_tips.json").exists() else {})}
W, H, FPS, X = 1440, 900, 30, 8 / 30  # 8-frame crossfades

def dur(p):
    return float(subprocess.check_output([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).strip())
def ff(*a): subprocess.run([FF, "-loglevel", "error", "-y", *a], cwd=WORK, check=True)

WORK.mkdir(exist_ok=True)
shutil.copy("C:/Windows/Fonts/segoeuib.ttf", WORK / "font.ttf")

def caption(sid, text):
    if not text: return ""
    lines = textwrap.wrap(text, 64)
    (WORK / f"{sid}.txt").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    bh = 36 + 50 * len(lines)
    return (f",drawbox=x=0:y=ih-{bh}-60:w=iw:h={bh}:color=0x13242e@0.7:t=fill,"
            f"drawbox=x=0:y=ih-{bh}-60:w=10:h={bh}:color=0xd6127e@1:t=fill,"
            f"drawtext=fontfile=font.ttf:textfile={sid}.txt:fontcolor=white:fontsize=38:line_spacing=14:x=60:y=h-{bh}-60+20")

def push(z1, cx=0.5, cy=0.5, n=1):
    # slow push-in from 1.0 to z1 over n frames, centred on (cx, cy)
    return (f"scale={W*2}:{H*2},zoompan=z='1+({z1}-1)*on/{n}':x='(iw-iw/zoom)*{cx}':y='(ih-ih/zoom)*{cy}'"
            f":d=1:s={W}x{H}:fps={FPS}")

durs, parts = [], []
for s in scenes:
    sid = s["id"]
    d = max(dur(VOICE / f"{sid}.mp3") + 0.6, s["min"]) if voiced else s["min"]
    n = int(d * FPS)
    if s["kind"] == "kb":
        half = d / len(s["src"])
        inp, fc = [], []
        for i, img in enumerate(s["src"]):
            inp += ["-loop", "1", "-framerate", str(FPS), "-t", f"{half}", "-i", str(REC / img)]
            fc.append(f"[{i}:v]scale=-2:{H},crop={W}:{H},setsar=1,{push(1.12, 0.5 + 0.1 * (-1) ** i, 0.45, int(half * FPS))},trim=duration={half}[k{i}]")
        vf = ";".join(fc) + ";" + "".join(f"[k{i}]" for i in range(len(s["src"]))) + f"concat=n={len(s['src'])}:v=1"
    elif s["kind"] == "hero":
        # push in on the real street photo towards the camera, then the ringed close-up with a pulsing ring
        a, bdur = d * 0.55, d * 0.45
        inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{a}", "-i", str(REC / s["src"]),
               "-loop", "1", "-framerate", str(FPS), "-t", f"{bdur}", "-i", str(REC / s["zoomsrc"])]
        vf = (f"[0:v]scale=-2:{H},crop={W}:{H},setsar=1,{push(2.4, s['cx'], s['cy'], int(a * FPS))},trim=duration={a}[h0];"
              f"[1:v]scale=1080:810:flags=lanczos,setsar=1,pad={W}:{H}:(ow-iw)/2:20:color=0x13242e,"
              f"drawbox=x=(iw-1080)/2-14:y=6:w=1108:h=838:color=0xd6127e:t=10:enable='lt(mod(t,0.9),0.45)',"
              f"fps={FPS},trim=duration={bdur}[h1];[h0][h1]concat=n=2:v=1")
    else:
        f = s["from"]
        if f == "hook": f = max(0.0, dur(REC / s["src"]) - 4.8)  # the line starts typing ~5 s before the card closes
        elif isinstance(f, str): f = marks[f]
        inp = ["-ss", f"{f}", "-t", f"{d}", "-i", str(REC / s["src"])]
        z = s.get("zoom", 1.0)
        vf = f"[0:v]fps={FPS},scale={W}:{H},tpad=stop_mode=clone:stop_duration={d},trim=duration={d},setpts=PTS-STARTPTS"
        if z > 1: vf += "," + push(z, 0.3, 0.55, n)
    vf += f",setsar=1,format=yuv420p,trim=duration={d}" + caption(sid, s.get("caption", "")) + "[v]"
    ff(*inp, "-filter_complex", vf, "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-r", str(FPS), f"{sid}.mp4")
    durs.append(d); parts.append(f"{sid}.mp4"); print(sid, round(d, 2), flush=True)

# crossfade chain + audio placement
inp, fc, starts = [], [], []
for p in parts: inp += ["-i", p]
prev, t = "[0:v]", 0.0
starts.append(0.0)
for i in range(1, len(parts)):
    t += durs[i - 1] - X
    starts.append(t)
    fc.append(f"{prev}[{i}:v]xfade=transition=fade:duration={X:.4f}:offset={t:.3f}[x{i}]"); prev = f"[x{i}]"
total = t + durs[-1]
fc.append(f"{prev}fade=t=out:st={total-0.6:.2f}:d=0.6[vout]")
amap = []
if voiced:
    k = len(parts)
    for i, s in enumerate(scenes):
        inp += ["-i", str(VOICE / f"{s['id']}.mp3")]
        ms = int((starts[i] + (0.35 if i else 0.5)) * 1000)
        fc.append(f"[{k+i}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[a{i}]")
    fc.append("".join(f"[a{i}]" for i in range(len(scenes))) + f"amix=inputs={len(scenes)}:normalize=0,apad,atrim=duration={total:.3f},asplit=2[voice][key]")
    m = VOICE / "music.mp3"
    if m.exists():
        inp += ["-i", str(m)]
        mi = k + len(scenes)
        # three copies joined with 4 s crossfades: no audible loop seam
        fc.append(f"[{mi}:a]aresample=44100,aformat=channel_layouts=stereo,asplit=3[m1][m2][m3];"
                  f"[m1][m2]acrossfade=d=4:c1=tri:c2=tri[m12];[m12][m3]acrossfade=d=4:c1=tri:c2=tri[mloop]")
        fc.append(f"[mloop]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={total:.3f},volume=-17dB,"
                  f"afade=t=in:d=1.5,afade=t=out:st={total-3:.2f}:d=3[mus]")
        fc.append("[mus][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck]")
        fc.append("[voice][duck]amix=inputs=2:normalize=0,alimiter=limit=0.95[aout]")
    else:
        fc.append("[voice]anull[aout]")
    amap = ["-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
final = "witness-demo.mp4" if voiced else "witness-silent.mp4"
ff(*inp, "-filter_complex", ";".join(fc), "-map", "[vout]", *amap, "-c:v", "libx264", "-preset", "medium", "-crf", "21",
   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(HERE / final))
out = HERE / final
print(out, round(dur(out), 1), "s", round(out.stat().st_size / 1e6, 1), "MB")
