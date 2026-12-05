"""Synthesize a Korean research script and render it as a local vertical MP4."""

from __future__ import annotations

import html
import json
import math
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.parse import urlsplit

MEDIA_DIR = Path(__file__).resolve().parents[1] / "media"
CACHE_DIR = MEDIA_DIR / ".cache"
WIDTH = 1080
HEIGHT = 1920
FPS = 24
SAMPLE_RATE = 44100
MIN_DURATION = 45
MAX_DURATION = 60
MAX_TEMPO = 1.5
START_PAD = 0.16
CUE_GAP = 0.14
SCENE_GAP = 0.36
END_PAD = 0.72
SCENE_KINDS = ("hook", "background", "method", "results", "application", "takeaway")
MEDIA_ENVIRONMENT = {
    "APPDATA", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LOCALAPPDATA", "LOGNAME",
    "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMDRIVE", "SYSTEMROOT",
    "TZ", "USERDOMAIN", "USERNAME", "USERPROFILE", "WINDIR",
}


class MediaError(RuntimeError):
    """A Shorts media tool or deliverable failed validation."""


def caption_chunks(text: str) -> list[str]:
    """Break Korean speech at punctuation or word boundaries for large captions."""
    limit = 43
    chunks = []
    for sentence in re.split(r"(?<=[.!?。！？])\s+", " ".join(text.split())):
        while len(sentence) > limit:
            piece_count = math.ceil(len(sentence) / limit)
            target = math.ceil(len(sentence) / piece_count)
            boundaries = [index for index in range(target // 2, limit + 1) if sentence[index] == " "]
            split = min(boundaries, key=lambda index: abs(index - target), default=limit)
            chunks.append(sentence[:split].rstrip())
            sentence = sentence[split:].lstrip()
        if sentence:
            chunks.append(sentence)
    return chunks


def assemble_timeline(clips: list[list[tuple[str, float]]]) -> dict:
    natural_duration = START_PAD + END_PAD + SCENE_GAP * (len(clips) - 1)
    for scene in clips:
        natural_duration += sum(duration for _, duration in scene) + CUE_GAP * (len(scene) - 1)
    frames = max(MIN_DURATION * FPS + 1, min((MAX_DURATION - 1) * FPS, math.ceil(natural_duration * FPS)))
    if natural_duration > frames / FPS * MAX_TEMPO:
        frames = min(MAX_DURATION * FPS - 1, math.ceil(natural_duration / MAX_TEMPO * FPS))
    duration = frames / FPS
    tempo = natural_duration / duration
    if not 0.65 <= tempo <= MAX_TEMPO:
        raise MediaError(f"Narration is {natural_duration:.1f}s before timing adjustment. Revise the script for a 45–60 second short.")

    cursor = 0.0
    scenes = []
    for scene_index, scene in enumerate(clips):
        start = cursor / tempo
        if scene_index == 0:
            cursor += START_PAD
        cues = []
        for cue_index, (message, length) in enumerate(scene):
            cues.append({"text": message, "start": cursor / tempo, "end": (cursor + length) / tempo})
            cursor += length
            if cue_index != len(scene) - 1:
                cursor += CUE_GAP
        last = scene_index == len(clips) - 1
        cursor += END_PAD if last else SCENE_GAP
        scenes.append({"start": start, "end": duration if last else cursor / tempo, "cues": cues})
    return {"duration": duration, "tempo": tempo, "scenes": scenes}


def _vtt_time(seconds: float) -> str:
    whole, milliseconds = divmod(round(seconds * 1000), 1000)
    minutes, seconds = divmod(whole, 60)
    return f"00:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def write_captions(timeline: dict, path: Path) -> None:
    blocks = ["WEBVTT"]
    for scene in timeline["scenes"]:
        for cue in scene["cues"]:
            text = html.escape(cue["text"], quote=False)
            blocks.append(f"{_vtt_time(cue['start'])} --> {_vtt_time(cue['end'])}\n{text}")
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def validate_video_probe(probe: dict, expected_duration: float | None = None) -> None:
    streams = probe.get("streams", [])
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    file_info = probe.get("format", {})
    if len(videos) != 1 or len(audios) != 1 or "mp4" not in file_info.get("format_name", "").split(","):
        raise MediaError("Expected an MP4 with one video stream and one audio stream.")
    video, audio = videos[0], audios[0]
    if (video.get("width"), video.get("height"), video.get("codec_name")) != (WIDTH, HEIGHT, "h264"):
        raise MediaError(f"Expected {WIDTH}x{HEIGHT} H.264 video.")
    try:
        duration = float(file_info["duration"])
        audio_duration = float(audio["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MediaError("FFprobe did not report both video and audio durations.") from exc
    if not MIN_DURATION <= duration <= MAX_DURATION:
        raise MediaError(f"Short duration is {duration:.3f}s. Expected {MIN_DURATION}–{MAX_DURATION}s.")
    if expected_duration is not None and abs(duration - expected_duration) > 0.1:
        raise MediaError("Rendered duration differs from the caption and narration timeline.")
    if audio.get("codec_name") != "aac" or not math.isfinite(audio_duration) or abs(duration - audio_duration) > 0.2:
        raise MediaError("Expected an AAC narration track covering the full timeline.")


def _media_binary(name: str) -> str:
    configured = os.environ.get(f"SHORTS_{name.upper()}")
    if configured:
        located = shutil.which(configured)
        if not located:
            raise MediaError(f"SHORTS_{name.upper()} does not point to an executable: {configured}")
        return str(Path(located).resolve())
    bundled = CACHE_DIR / "ffmpeg-9.0.2-essentials_build" / "bin" / f"{name}.exe"
    if bundled.is_file():
        return str(bundled)
    located = shutil.which(name)
    if not located:
        raise MediaError(f"{name} is missing. Run shorts/media/setup.ps1 or set SHORTS_{name.upper()}.")
    return str(Path(located).resolve())


def _media_environment(temporary: Path) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name.upper() in MEDIA_ENVIRONMENT}
    env.update({name: str(temporary) for name in ("TEMP", "TMP", "TMPDIR")})
    return env


def _run(command: list[str], *, log: Path, timeout: int, env: dict, cwd: Path | None = None) -> None:
    with log.open("wb") as stream:
        try:
            subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=timeout,
                           env=env, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaError(f"{Path(command[0]).name} failed. See {log}.") from exc


def _synthesize(scenes: list[dict], output: Path) -> dict:
    import numpy as np
    from supertonic import TTS

    model_dir = Path(os.environ.get("SHORTS_TTS_MODEL_DIR", str(CACHE_DIR / "supertonic3"))).resolve()
    tts = TTS(model="supertonic-3", model_dir=model_dir, auto_download=False,
              intra_op_num_threads=1, inter_op_num_threads=1)
    if tts.sample_rate != SAMPLE_RATE:
        raise MediaError(f"Expected a Supertonic voice sampled at {SAMPLE_RATE} Hz.")
    style = tts.get_voice_style(os.environ.get("SHORTS_TTS_VOICE", "F1"))
    timing, samples = [], []
    rng = np.random.get_state()
    try:
        np.random.seed(1107)
        for scene in scenes:
            cues, audio = [], []
            for chunk in caption_chunks(scene["narration"]):
                waveform, _ = tts.synthesize(chunk, style, total_steps=6, speed=1.0, lang="ko")
                waveform = np.asarray(waveform, dtype=np.float32).reshape(-1)
                if not waveform.size or not np.isfinite(waveform).all() or np.max(np.abs(waveform)) < 0.0001:
                    raise MediaError(f"Supertonic returned empty or invalid narration for {scene['kind']}.")
                cues.append((chunk, waveform.size / SAMPLE_RATE))
                audio.append((waveform.clip(-1, 1) * 32767).astype("<i2").tobytes())
            timing.append(cues)
            samples.append(audio)
    finally:
        np.random.set_state(rng)

    def silence(seconds: float) -> bytes:
        return bytes(round(seconds * SAMPLE_RATE) * 2)

    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframes(silence(START_PAD))
        for index, audio in enumerate(samples):
            if index:
                wav.writeframes(silence(SCENE_GAP))
            wav.writeframes(silence(CUE_GAP).join(audio))
        wav.writeframes(silence(END_PAD))
    return assemble_timeline(timing)


def _prepare_composition(story: dict, timeline: dict, composition: Path) -> None:
    modules = MEDIA_DIR / "node_modules"
    for filename in ("three.module.js", "three.core.js"):
        shutil.copyfile(modules / "three" / "build" / filename, composition / filename)
    font_dir = modules / "@fontsource-variable" / "noto-sans-kr"
    shutil.copyfile(font_dir / "index.css", composition / "font.css")
    shutil.copytree(font_dir / "files", composition / "files", dirs_exist_ok=True)
    for filename in ("composition.css", "composition.js", "architecture.js"):
        shutil.copyfile(MEDIA_DIR / filename, composition / filename)
    source = urlsplit(story["source_url"])
    source_label = f"{source.netloc}{source.path}" if source.netloc else story["source_url"]
    render_data = {
        "title": story["title"], "source": source_label,
        "duration": timeline["duration"],
        "scenes": [{**scene, **timing} for scene, timing in zip(story["scenes"], timeline["scenes"])],
    }
    escaped_data = json.dumps(render_data, ensure_ascii=False).replace("<", r"\u003c")
    index = (MEDIA_DIR / "index.html").read_text(encoding="utf-8")
    index = index.replace("__DURATION__", f"{timeline['duration']:.9f}").replace("__RENDER_DATA__", escaped_data)
    (composition / "index.html").write_text(index, encoding="utf-8")


def produce(story: dict, directory: Path) -> Path:
    """Render and verify one story, then publish the verified MP4 in its version directory."""
    directory = directory.resolve()
    scenes = story["scenes"]
    if tuple(scene["kind"] for scene in scenes) != SCENE_KINDS or any(not scene["narration"].strip() for scene in scenes):
        raise MediaError("Expected all six editorial scenes in order with Korean narration.")
    ffmpeg, ffprobe = _media_binary("ffmpeg"), _media_binary("ffprobe")
    node = shutil.which(os.environ.get("SHORTS_NODE", "node"))
    if not node or not (MEDIA_DIR / "node_modules" / "hyperframes" / "dist" / "cli.js").is_file():
        raise MediaError("Install the pinned Shorts media dependencies with npm ci --prefix shorts/media.")

    directory.mkdir(parents=True, exist_ok=True)
    composition = directory / "composition"
    composition.mkdir(exist_ok=True)
    raw_audio = directory / "narration-raw.wav"
    try:
        timeline = _synthesize(scenes, raw_audio)
    except (ImportError, OSError, RuntimeError) as exc:
        if isinstance(exc, MediaError):
            raise
        raise MediaError("Supertonic synthesis failed. Install the pinned model into shorts/media/.cache/supertonic3 or set SHORTS_TTS_MODEL_DIR.") from exc
    narration = directory / "narration.wav"
    temporary = CACHE_DIR / "tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    env = _media_environment(temporary)
    audio_filter = (
        f"atempo={timeline['tempo']:.12f},loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"aresample={SAMPLE_RATE},apad,atrim=duration={timeline['duration']:.9f}"
    )
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-cpucount", "1", "-threads", "1",
          "-filter_threads", "1", "-i", str(raw_audio), "-af", audio_filter, "-threads", "1",
          "-c:a", "pcm_s16le", str(narration)], log=directory / "narration.log", timeout=90, env=env)
    raw_audio.unlink()
    shutil.copyfile(narration, composition / "narration.wav")
    write_captions(timeline, directory / "captions.vtt")
    _prepare_composition(story, timeline, composition)

    pending_video = directory / "video.pending.mp4"
    hf_cache = CACHE_DIR / "hyperframes"
    env.update({
        "HYPERFRAMES_CACHE_DIR": str(hf_cache),
        "HYPERFRAMES_CONFIG_DIR": str(hf_cache / "config"),
        "HYPERFRAMES_EXTRACT_CACHE_DIR": str(hf_cache / "frames"),
        "HYPERFRAMES_NO_TELEMETRY": "1",
        "HYPERFRAMES_FFMPEG_PATH": ffmpeg,
        "HYPERFRAMES_FFPROBE_PATH": ffprobe,
        "PRODUCER_MAX_WORKERS": "1",
        "PRODUCER_DISABLE_HEALTH_WORKER": "1",
        "PRODUCER_RESTRICT_PAGE_NETWORK": "1",
    })
    browser = os.environ.get("SHORTS_CHROMIUM")
    if browser:
        env["PRODUCER_HEADLESS_SHELL_PATH"] = str(Path(browser).resolve())
    _run([node, str(MEDIA_DIR / "render.js"), "render", str(composition), "--output", str(pending_video),
          "--fps", str(FPS), "--workers", "1", "--no-browser-gpu", "--low-memory-mode", "--quality", "standard"],
         log=directory / "render.log", timeout=900, env=env, cwd=composition)

    result = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json",
                             pending_video.name], cwd=directory, check=True, capture_output=True, timeout=30,
                            env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    probe = json.loads(result.stdout)
    probe["format"]["filename"] = "video.mp4"
    (directory / "ffprobe.json").write_text(json.dumps(probe, indent=2) + "\n", encoding="utf-8")
    validate_video_probe(probe, timeline["duration"])
    video = directory / "video.mp4"
    pending_video.replace(video)
    return video
