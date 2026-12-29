"""Turn a video into things Claude can read: timestamped frames and a transcript.

  video.py setup                      install dependencies into a private venv
  video.py info VIDEO                 duration, size, audio, sidecar subtitles
  video.py frames VIDEO --out DIR     timestamped contact sheets (JPEG)
  video.py transcript VIDEO --out DIR timestamped text

VIDEO is a local file or a direct http(s) link to one. Links are streamed: no
copy of the video is saved. All processing is local.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("VIDEO_READER_HOME", Path.home() / ".claude" / "video-reader"))
VENV = HOME / "venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PACKAGES = ["av", "pillow", "faster-whisper"]


def fail(message, code=1):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def parse_time(text):
    """Accept 75, 1:15 or 0:01:15.5."""
    try:
        parts = [float(p) for p in text.split(":")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"bad time: {text}")
    if len(parts) > 3 or any(p < 0 for p in parts):
        raise argparse.ArgumentTypeError(f"bad time: {text}")
    total = 0.0
    for part in parts:
        total = total * 60 + part
    return total


def is_url(source):
    return isinstance(source, str)


def video_source(text):
    """A URL stays a string; a local file becomes a Path."""
    if re.match(r"https?://([\w-]+\.)*(youtube\.com|youtu\.be|youtube-nocookie\.com)([/:?#]|$)", text, re.IGNORECASE):
        raise argparse.ArgumentTypeError(
            "YouTube links are read in the browser, not by this script; see skills/watch/youtube.md")
    if re.match(r"https?://", text, re.IGNORECASE):
        return text
    if "://" in text:
        raise argparse.ArgumentTypeError("only http and https links are supported")
    return Path(text)


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def positive_float(text):
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def parse_crop(text):
    """X,Y,W,H as fractions of the picture, for example 0,0.8,0.3,0.2."""
    try:
        x, y, w, h = (float(p) for p in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("crop is X,Y,W,H as fractions, e.g. 0,0.8,0.3,0.2")
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1.001 or y + h > 1.001:
        raise argparse.ArgumentTypeError("crop must stay inside the picture (0 to 1)")
    return x, y, w, h


def parse_times(text):
    return sorted({parse_time(part.strip()) for part in text.split(",")})


def stamp(seconds):
    tenths = round(max(seconds, 0) * 10)
    hours, rest = divmod(tenths, 36000)
    minutes, rest = divmod(rest, 600)
    return f"{hours}:{minutes:02d}:{rest / 10:04.1f}"


# ---------------------------------------------------------------- setup

def cmd_setup(args):
    import venv

    if not VENV_PY.exists():
        print(f"Creating {VENV}")
        venv.create(VENV, with_pip=True)
    subprocess.run([str(VENV_PY), "-m", "pip", "install", "--upgrade", *PACKAGES], check=True)
    print("Setup complete.")


def use_venv():
    """Re-run this script inside the private venv."""
    if Path(sys.prefix).resolve() == VENV.resolve():
        return
    if not VENV_PY.exists():
        fail(f'not set up yet. Run: python "{Path(__file__).resolve()}" setup', 3)
    result = subprocess.run([str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])
    sys.exit(result.returncode)


# ---------------------------------------------------------------- probing

def open_video(path):
    import av

    if is_url(path):
        container = av.open(path, timeout=(20, 30), options={
            "protocol_whitelist": "http,https,tls,tcp,crypto,data"})
    else:
        container = av.open(str(path))
    # Audio files can carry cover art as a one-frame "video" stream.
    streams = [s for s in container.streams.video if s.average_rate]
    return container, (streams[0] if streams else None)


def origin_of(stream):
    return float(stream.start_time * stream.time_base) if stream.start_time else 0.0


def duration_of(container, stream):
    if container.duration:
        return container.duration / 1_000_000
    if stream is not None and stream.duration:
        return float(stream.duration * stream.time_base)
    return None


def sidecars(path):
    if is_url(path):
        return []
    found = []
    for item in sorted(path.parent.iterdir()):
        if item.suffix.lower() in (".srt", ".vtt") and (
            item.stem == path.stem or item.name.startswith(path.stem + ".")
        ):
            found.append(item)
    return found


def cmd_info(args):
    container, stream = open_video(args.video)
    with container:
        duration = duration_of(container, stream)
        info = {
            "file": str(args.video),
            "duration_seconds": round(duration, 2) if duration else None,
            "duration": stamp(duration) if duration else "unknown",
            "video": stream is not None,
            "audio": bool(container.streams.audio),
            "subtitle_files": [str(p) for p in sidecars(args.video)],
        }
        if stream is not None:
            info.update(
                width=stream.codec_context.width,
                height=stream.codec_context.height,
                fps=round(float(stream.average_rate), 3),
                codec=stream.codec_context.name,
            )
    print(json.dumps(info, indent=2))


# ---------------------------------------------------------------- frames

def to_image(frame, width, crop=None):
    image = frame.to_image()
    rotation = getattr(frame, "rotation", 0) or 0  # phone footage
    if rotation:
        image = image.rotate(rotation, expand=True)
    if crop:
        x, y, w, h = crop
        left, top = int(image.width * x), int(image.height * y)
        image = image.crop((left, top, max(left + 1, round(image.width * (x + w))),
                            max(top + 1, round(image.height * (y + h)))))
    if image.width > width:
        image = image.resize((width, max(1, round(image.height * width / image.width))))
    return image


def decode(container, stream, start, end):
    """Yield (seconds, frame) for start <= seconds <= end."""
    origin = origin_of(stream)
    if start > 0:
        container.seek(int((start + origin) / stream.time_base), stream=stream, backward=True)
    for frame in container.decode(stream):
        if frame.time is None:
            continue
        seconds = frame.time - origin
        if end is not None and seconds > end + 1e-6:
            return
        if seconds >= start - 1e-6:
            yield seconds, frame


def sample_at(container, stream, times, end, width, crop):
    for target in times:
        for seconds, frame in decode(container, stream, target, end):
            yield seconds, to_image(frame, width, crop)
            break


def sample_even(container, stream, start, end, every, width, crop):
    if every > 5:  # sparse: seeking beats decoding everything in between
        target = start
        while target < end:
            for seconds, frame in decode(container, stream, target, end):
                yield seconds, to_image(frame, width, crop)
                break
            else:
                return
            target += every
        return
    target = start
    for seconds, frame in decode(container, stream, start, end):
        if seconds >= target - 1e-6:
            yield seconds, to_image(frame, width, crop)
            while target <= seconds + 1e-6:
                target += every


def sample_scenes(container, stream, start, end, threshold, limit, width, crop):
    """Keep frames that differ from the last kept one; over the limit, drop the mildest."""
    from PIL import ImageChops, ImageStat

    kept, last, dropped, checked = [], None, 0, None
    for seconds, frame in decode(container, stream, start, end):
        if crop:  # cropping is slower, so look at most 5 times a second
            if checked is not None and seconds - checked < 0.2 - 1e-6:
                continue
            checked = seconds
            small = to_image(frame, 240, crop).convert("L")
        else:
            small = frame.reformat(width=64, height=36, format="gray").to_image().convert("L")
        if last is None:
            score = float("inf")
        else:
            difference = ImageChops.difference(small, last)
            if crop:  # share of pixels that clearly changed: catches one digit
                difference = difference.point(lambda value: 255 if value > 40 else 0)
            score = ImageStat.Stat(difference).mean[0] / 255 * 100
            if score < threshold:
                continue
        last = small
        kept.append((score, seconds, to_image(frame, width, crop)))
        if len(kept) > limit:
            kept.remove(min(kept, key=lambda item: item[0]))
            dropped += 1
    return [(seconds, image) for _, seconds, image in kept], dropped


def make_sheet(cells, columns, path):
    from PIL import Image, ImageDraw, ImageFont

    label = 26
    cell_w = max(image.width for _, image in cells)
    cell_h = max(image.height for _, image in cells) + label
    columns = min(columns, len(cells))
    rows = -(-len(cells) // columns)
    sheet = Image.new("RGB", (cell_w * columns, cell_h * rows), "black")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=20)
    for index, (seconds, image) in enumerate(cells):
        x, y = index % columns * cell_w, index // columns * cell_h
        draw.text((x + 6, y + 1), stamp(seconds), fill="yellow", font=font)
        sheet.paste(image, (x, y + label))
    sheet.save(path, quality=88)


def cmd_frames(args):
    container, stream = open_video(args.video)
    with container:
        if stream is None:
            fail("no video stream in this file")
        stream.thread_type = "AUTO"
        duration = duration_of(container, stream)
        end = args.end if args.end is not None else duration
        if end is None:
            fail("duration unknown; pass --end")
        if duration:
            end = min(end, duration)
        if end <= args.start:
            fail(f"empty range: start {stamp(args.start)}, end {stamp(end)}")

        # Tiles add up to about 1536 px, near the largest useful image size.
        columns = args.columns
        width = 1536 // columns

        threshold = args.threshold or (0.5 if args.crop else 6)
        note = ""
        if args.scenes:
            frames, dropped = sample_scenes(
                container, stream, args.start, end, threshold, args.max, width, args.crop)
            if dropped:
                note = f"{dropped} smaller changes omitted (limit {args.max})"
        elif args.at:
            times = [t for t in args.at if args.start <= t < end]
            if len(times) < len(args.at):
                note = f"{len(args.at) - len(times)} requested times are outside the range"
            if len(times) > args.max:
                fail(f"{len(times)} times requested; the limit is {args.max} (raise --max)")
            frames = list(sample_at(container, stream, times, end, width, args.crop))
        else:
            fps = float(stream.average_rate)
            every = args.every or max((end - args.start) / args.max, 1 / fps)
            frames = []
            for item in sample_even(container, stream, args.start, end, every, width, args.crop):
                if len(frames) == args.max:
                    note = f"stopped at the {args.max}-frame limit, before {stamp(end)}"
                    break
                frames.append(item)
            print(f"One frame every {every:.2f}s")
    if not frames:
        fail("no frames decoded in that range")
    first = frames[0][1]  # already rotated for display
    rows = max(1, columns // 2) if first.height > first.width else columns
    rows = max(rows, 960 // (first.height + 26))  # short strips: fit more per sheet
    per_sheet = columns * rows

    args.out.mkdir(parents=True, exist_ok=True)
    kind = "scenes" if args.scenes else "moments" if args.at else "frames"
    if args.crop:
        kind += "-crop" + "_".join(f"{round(v * 100)}" for v in args.crop)
    prefix = f"{kind}-{round(args.start * 1000):08d}-{round(end * 1000):08d}"
    for old in args.out.glob(f"{prefix}-*.jpg"):
        old.unlink()
    print(f"{len(frames)} frames from {stamp(args.start)} to {stamp(end)}")
    if note:
        print(f"note: {note}")
    for number, i in enumerate(range(0, len(frames), per_sheet), 1):
        cells = frames[i:i + per_sheet]
        path = (args.out / f"{prefix}-{number:03d}.jpg").resolve()
        make_sheet(cells, columns, path)
        print(f"{path}  [{stamp(cells[0][0])} - {stamp(cells[-1][0])}]")


# ---------------------------------------------------------------- transcript

CUE = re.compile(
    r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)")


def read_subtitles(path):
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    cues, i = [], 0
    while i < len(lines):
        match = CUE.search(lines[i])
        i += 1
        if not match:
            continue
        begin, finish = (parse_time(t.replace(",", ".")) for t in match.groups())
        text = []
        while i < len(lines) and lines[i].strip():
            text.append(re.sub(r"<[^>]+>", "", lines[i]).strip())
            i += 1
        cues.append((begin, finish, " ".join(text)))
    return cues


def split_sentences(segment):
    """Whisper segments can hold several sentences; give each its own times."""
    cues, words = [], []
    for word in segment.words or []:
        words.append(word)
        if word.word.rstrip().endswith((".", "?", "!")):
            cues.append(words)
            words = []
    if words:
        cues.append(words)
    if not cues:
        return [(segment.start, segment.end, segment.text.strip())]
    return [(c[0].start, c[-1].end, "".join(w.word for w in c).strip()) for c in cues]


def load_audio(source, start, end):
    """Decode only start..end as 16 kHz mono; return (samples, time of first sample)."""
    import av
    import numpy as np

    container, video = open_video(source)
    with container:
        if not container.streams.audio:
            fail("no audio stream in this file")
        audio = container.streams.audio[0]
        origin = origin_of(video if video is not None else audio)
        if start > 0:
            container.seek(int((start + origin) / audio.time_base), stream=audio, backward=True)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks, first = [], None
        for frame in container.decode(audio):
            if frame.time is None:
                continue
            seconds = frame.time - origin
            if end is not None and seconds >= end:
                break
            if seconds + frame.samples / frame.sample_rate <= start:
                continue
            if first is None:
                first = seconds
            chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
        if first is None:
            fail("no audio in that range")
        chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]
    return np.concatenate(chunks).astype(np.float32) / 32768, first


def run_whisper(args):
    from faster_whisper import WhisperModel

    samples, offset = load_audio(args.video, args.start, args.end)
    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        samples, language=args.language, word_timestamps=True, vad_filter=True)
    print(f"Language: {info.language} ({info.language_probability:.0%})", flush=True)
    return [(a + offset, b + offset, text)
            for segment in segments for a, b, text in split_sentences(segment)]


def cmd_transcript(args):
    subtitles = [] if args.whisper else sidecars(args.video)
    if subtitles:
        source = f"subtitles: {subtitles[0].name}"
        cues = read_subtitles(subtitles[0])
        cues = [c for c in cues
                if c[1] >= args.start and (args.end is None or c[0] <= args.end)]
    else:
        source = f"speech recognition: whisper {args.model}"
        cues = run_whisper(args)
    args.out.mkdir(parents=True, exist_ok=True)
    path = (args.out / "transcript.txt").resolve()
    body = "".join(f"[{stamp(a)} - {stamp(b)}] {text}\n" for a, b, text in cues)
    path.write_text(f"# {source}\n{body}", encoding="utf-8")
    print(f"{len(cues)} segments ({source})\n{path}")


# ---------------------------------------------------------------- cli

def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").set_defaults(run=cmd_setup)

    info = commands.add_parser("info")
    info.set_defaults(run=cmd_info)

    frames = commands.add_parser("frames")
    frames.set_defaults(run=cmd_frames)
    how = frames.add_mutually_exclusive_group()
    how.add_argument("--every", type=positive_float, help="seconds between frames (default: spread --max evenly)")
    how.add_argument("--scenes", action="store_true", help="only frames where the picture changes")
    how.add_argument("--at", type=parse_times, help="exact moments, e.g. 1:10,2:35.5")
    frames.add_argument("--crop", type=parse_crop, help="only part of the picture: X,Y,W,H as fractions; with --scenes, only changes there count")
    frames.add_argument("--threshold", type=positive_float, help="scene sensitivity, percent change (default 6, or 0.5 with --crop)")
    frames.add_argument("--max", type=positive_int, default=36, help="frame limit (default 36)")
    frames.add_argument("--columns", type=int, choices=(1, 2, 3, 4), default=3, help="1 = one large frame per image")

    transcript = commands.add_parser("transcript")
    transcript.set_defaults(run=cmd_transcript)
    transcript.add_argument("--model", default="base", help="tiny, base, small, medium, large-v3")
    transcript.add_argument("--language", help="for example en; default: detect")
    transcript.add_argument("--whisper", action="store_true", help="ignore subtitle files")

    for sub in (info, frames, transcript):
        sub.add_argument("video", type=video_source, help="local file or direct http(s) link")
    for sub in (frames, transcript):
        sub.add_argument("--out", type=Path, required=True)
        sub.add_argument("--start", type=parse_time, default=0.0)
        sub.add_argument("--end", type=parse_time)

    args = parser.parse_args()
    if args.command != "setup":
        if not is_url(args.video):
            if not args.video.is_file():
                fail(f"no such file: {args.video}")
            args.video = args.video.resolve()
        use_venv()
        import av

        try:
            args.run(args)
        except av.error.FFmpegError as error:
            hint = ""
            if is_url(args.video):
                hint = ("\nThe link may be a web page rather than a video file, may need a login, "
                        "or the site may not support streaming.")
            reason = error.strerror or str(error)
            if isinstance(error, av.error.ExitError):  # raised when our timeout fires
                reason = "the site took too long to respond"
            elif reason.startswith("Error number"):
                reason = "could not connect" if is_url(args.video) else reason
            fail(f"could not read the video: {reason}{hint}", 4)
    else:
        args.run(args)


if __name__ == "__main__":
    for output in (sys.stdout, sys.stderr):
        output.reconfigure(encoding="utf-8", errors="replace")
    main()
