"""Turn screencast frames (capture.py output) into a constant 30 fps MP4.
Usage: python video/capture/build_clip.py FRAMEDIR OUT.mp4 [WIDTH]"""
import json, pathlib, subprocess, sys
d = pathlib.Path(sys.argv[1]); out = sys.argv[2]; w = int(sys.argv[3]) if len(sys.argv) > 3 else 2560
t = json.loads((d / "frames.json").read_text())["t"]
lines = ["ffconcat version 1.0"]
for i, ts in enumerate(t):
    dur = (t[i + 1] - ts) if i + 1 < len(t) else 0.5
    lines += [f"file f{i:05d}.jpg", f"duration {max(dur, 0.001):.4f}"]
lines.append(f"file f{len(t)-1:05d}.jpg")
(d / "list.ffconcat").write_text("\n".join(lines))
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(d / "list.ffconcat"),
                "-vf", f"fps=30,scale={w}:-2:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
                "-crf", "20", "-threads", "4", "-movflags", "+faststart", out], check=True)
