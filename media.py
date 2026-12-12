"""Dựng các thẻ tin gốc, giọng đọc eSpeak NG và phụ đề có mốc thời gian."""

import shutil
import subprocess
import textwrap
import wave
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = (1280, 720)
FONT = Path("/System/Library/Fonts/Supplemental")
PCM_MONO = (1, 2, "NONE")
OUTPUT_SAMPLE_RATE = 44100
SPEECH_PAUSE = 0.22
OUTRO = "Bạn có thể xem đường dẫn bài gốc trong phần mô tả. Cảm ơn bạn đã lắng nghe."
ORDINALS = ("một", "hai", "ba", "bốn", "năm")


def ffmpeg():
    installed = shutil.which("ffmpeg")
    if installed:
        return installed
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        output = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(f"{Path(command[0]).name}: " + (output[-1] if output else "xử lý thất bại"))


@lru_cache(maxsize=16)
def font(size, bold=False):
    return ImageFont.truetype(FONT / ("Arial Bold.ttf" if bold else "Arial.ttf"), size)


def wrap_pixels(text, draw, face, width):
    lines, line = [], ""
    for word in text.split():
        combined = f"{line} {word}".strip()
        if line and draw.textlength(combined, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = combined
    if line:
        lines.append(line)
    return lines


def make_card(path, date_label, title, detail, tag, number):
    image = Image.new("RGB", SIZE, "#0e1726")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1280, 9), fill="#71e1c1")
    draw.text((64, 47), "ĐIỂM TIN", font=font(27, True), fill="#f4f8fd")
    draw.text((1214, 51), date_label, font=font(24), fill="#abbccf", anchor="ra")
    draw.line((64, 104, 1216, 104), fill="#3b5065", width=2)
    draw.rounded_rectangle((64, 144, 1216, 534), radius=24, fill="#17263a", outline="#355168", width=2)
    draw.text((96, 177), tag, font=font(24, True), fill="#71e1c1")

    for headline_size in (62, 56, 50, 44, 38):
        headline = font(headline_size, True)
        lines = wrap_pixels(title, draw, headline, 1070)
        if len(lines) < 4:
            break
    for i, line in enumerate(lines[:4]):
        draw.text((96, 231 + i * (headline_size + 8)), line, font=headline, fill="#f4f8fd")
    if detail:
        draw.text((96, 476), detail, font=font(25), fill="#bccae0")

    for idx in range(5):
        start = 64 + 51 * idx
        draw.rounded_rectangle((start, 587, start + 40, 593), radius=3,
                               fill="#71e1c1" if idx < number else "#435a70")
    draw.text((1216, 583), "Bản tin tiếng Việt · Giọng đọc tổng hợp",
              font=font(22), fill="#c4d0de", anchor="ra")
    image.save(path)


def subtitle_time(seconds):
    total = round(seconds * 1000)
    hours, rest = divmod(total, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def captions(segments):
    blocks, start = [], 0.0
    for narration, duration in segments:
        lines = textwrap.wrap(narration, width=55, break_long_words=False, break_on_hyphens=False)
        weights = [len(line.split()) for line in lines]
        total_words = sum(weights)
        used = 0
        for line, weight in zip(lines, weights):
            cue_start = start + used / total_words * duration
            used += weight
            cue_end = start + used / total_words * duration
            blocks.append(f"{len(blocks) + 1}\n{subtitle_time(cue_start)} --> {subtitle_time(cue_end)}\n{line}")
        start += duration
    return "\n\n".join(blocks) + "\n"


def append_speech(merged, raw_audio, sample_rate):
    with wave.open(str(raw_audio), "rb") as audio:
        fmt = audio.getnchannels(), audio.getsampwidth(), audio.getcomptype()
        rate, length = audio.getframerate(), audio.getnframes()
        if fmt != PCM_MONO or (sample_rate is not None and sample_rate != rate):
            raise RuntimeError("eSpeak NG không tạo WAV PCM mono đồng nhất.")
        if length < rate // 2:
            raise RuntimeError("Giọng đọc không tạo đủ âm thanh. Kiểm tra mã giọng và dữ liệu eSpeak NG.")
        if sample_rate is None:
            merged.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        pause = round(rate * SPEECH_PAUSE)
        merged.writeframesraw(audio.readframes(length))
        merged.writeframesraw(bytes(pause * 2))
        return rate, (length + pause) / rate


def render(episode, output, scratch, voice, rate):
    executable = ffmpeg()
    speech = shutil.which("espeak-ng")
    if not speech:
        raise RuntimeError("Cần eSpeak NG trong PATH. Trên macOS có thể dùng brew install espeak-ng.")
    label = date.fromisoformat(episode["date"]).strftime("%d/%m/%Y")
    parts = [
        (f"5 tin {episode['topic']}", "Điểm nhanh những tin đáng chú ý", "BẢN TIN", 0,
         f"Xin chào. Sau đây là năm tin đáng chú ý về {episode['topic']}."),
        *[(news["headline"], "Nguồn: " + news["source"], f"TIN {i:02d} / 05", i,
           f"Tin {ORDINALS[i-1]}. Theo {news['source']}. {news['narration']}")
          for i, news in enumerate(episode["news"], 1)],
        ("Xem các bài gốc trong phần mô tả", "Cảm ơn bạn đã lắng nghe", "HẾT BẢN TIN", 5, OUTRO),
    ]
    segments = []
    frames = []
    sample_rate = None
    with wave.open(str(scratch / "all.wav"), "wb") as merged:
        for i, (headline, detail, tag, progress, narration) in enumerate(parts):
            frame = scratch / f"card-{i}.png"
            make_card(frame, label, headline, detail, tag, progress)
            if i == 0:
                with Image.open(frame) as original:
                    original.save(output / "bia.jpg", quality=94)
            text = scratch / f"doc-{i}.txt"
            text.write_text(narration, encoding="utf-8")
            raw_audio = scratch / f"raw-{i}.wav"
            run([speech, "-b", "1", "-v", voice, "-s", str(rate),
                 "-w", str(raw_audio), "-f", str(text)])
            sample_rate, duration = append_speech(merged, raw_audio, sample_rate)
            frames.extend([f"file '{frame.name}'", f"duration {duration:.6f}"])
            segments.append((narration, duration))

    frames.append(f"file '{frame.name}'")
    concat = scratch / "cards.txt"
    concat.write_text("\n".join(frames) + "\n", encoding="ascii")
    run([executable, "-hide_banner", "-loglevel", "error", "-y",
         "-i", str(scratch / "all.wav"), "-c:a", "libmp3lame", "-ar", str(OUTPUT_SAMPLE_RATE), "-b:a", "128k",
         "-metadata", f"title=5 tin {episode['topic']} - {label}", str(output / "podcast.mp3")])
    run([executable, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "concat", "-safe", "1", "-i", str(concat), "-i", str(scratch / "all.wav"),
         "-vf", "fps=24,format=yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", "21",
         "-c:a", "aac", "-ar", str(OUTPUT_SAMPLE_RATE), "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(output / "ban-tin.mp4")])
    (output / "phu-de.srt").write_text(captions(segments), encoding="utf-8")

    timeline = []
    elapsed = segments[0][1]
    for i, news in enumerate(episode["news"], 1):
        minutes, seconds = divmod(int(elapsed), 60)
        timeline.append(f"{minutes:02d}:{seconds:02d} — {news['headline']}\n{news['source']}: {news['link']}")
        elapsed += segments[i][1]
    description = (
        f"5 tin {episode['topic']} · {label}\n\n"
        "Bản tin biên tập từ RSS công khai. Giọng đọc tổng hợp.\n\n"
        "00:00 — Mở đầu\n" + "\n\n".join(timeline) + "\n"
    )
    (output / "mo-ta-youtube.txt").write_text(description, encoding="utf-8")
