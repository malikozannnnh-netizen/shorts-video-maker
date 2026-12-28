import os
import json
import subprocess
import urllib.request
from faster_whisper import WhisperModel

# 1. Make.com'dan gelen verileri oku ve boş linkleri otomatik temizle
raw_images = json.loads(os.environ["IMAGES_JSON"])
images = [u.strip() for u in raw_images if u and u.strip()]
audio_url = os.environ["AUDIO_URL"].strip()

os.makedirs("work", exist_ok=True)

def download_file(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as resp, open(dest, "wb") as out:
        out.write(resp.read())

# 2. Ses dosyasını indir
download_file(audio_url, "work/audio.mp3")

# Ses süresini ölç
probe = subprocess.check_output([
    "ffprobe", "-v", "error", "-show_entries", "format=duration",
    "-of", "default=noprint_wrappers=1:nokey=1", "work/audio.mp3"
])
audio_duration = float(probe.decode().strip())
scene_duration = audio_duration / len(images)

# 3. Görselleri indir ve her birine 1080x1920 dikey Zoom efekti ver
clip_files = []
for i, url in enumerate(images):
    img_path = f"work/img_{i}.jpg"
    clip_path = f"work/clip_{i}.mp4"
    download_file(url, img_path)
    
    # Çift sahnelerde yakınlaşma, tek sahnelerde uzaklaşma efekti
    frames = int(scene_duration * 30) + 15
    if i % 2 == 0:
        zoom_expr = "min(zoom+0.0012,1.15)"
    else:
        zoom_expr = "if(lte(zoom,1.0),1.15,max(1.001,zoom-0.0012))"
        
    vf = (
        f"scale=1080:1920:force_original_aspect_ratio=increase,"
        f"crop=1080:1920,"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30"
    )
    
    subprocess.run([
        "ffmpeg", "-y", "-i", img_path, "-vf", vf,
        "-t", str(scene_duration), "-c:v", "libx264", "-pix_fmt", "yuv420p", clip_path
    ], check=True)
    clip_files.append(clip_path)

# 4. Klipleri birleştir
with open("work/concat.txt", "w") as f:
    for c in clip_files:
        f.write(f"file '{os.path.abspath(c)}'\n")

subprocess.run([
    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "work/concat.txt",
    "-c", "copy", "work/merged.mp4"
], check=True)

# 5. Faster-Whisper ile kelime bazlı sarı-beyaz vurgulu ASS altyazı oluştur
model = WhisperModel("base", device="cpu", compute_type="int8")
segments, _ = model.transcribe("work/audio.mp3", word_timestamps=True)

def fmt_time(t):
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"

ass_header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,78,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,5,40,40,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

words = []
for seg in segments:
    for w in seg.words:
        words.append((w.word.strip(), w.start, w.end))

# 3 kelimelik gruplar halinde aktif kelimeyi sarıya boya
ass_lines = []
for idx in range(0, len(words), 3):
    chunk = words[idx:idx+3]
    for active_i, (_, w_start, w_end) in enumerate(chunk):
        parts = []
        for j, (w_text, _, _) in enumerate(chunk):
            if j == active_i:
                parts.append(r"{\c&H00FFFF&}" + w_text + r"{\c&HFFFFFF&}")
            else:
                parts.append(w_text)
        line_text = " ".join(parts)
        ass_lines.append(f"Dialogue: 0,{fmt_time(w_start)},{fmt_time(w_end)},Default,,0,0,0,,{line_text}")

with open("work/subs.ass", "w", encoding="utf-8") as f:
    f.write(ass_header + "\n".join(ass_lines))

# 6. Video, Ses ve Altyazıyı birleştirip final MP4 üret
subprocess.run([
    "ffmpeg", "-y", "-i", "work/merged.mp4", "-i", "work/audio.mp3",
    "-vf", "ass=work/subs.ass",
    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
    "-c:a", "aac", "-b:a", "192k", "-shortest", "final_video.mp4"
], check=True)
