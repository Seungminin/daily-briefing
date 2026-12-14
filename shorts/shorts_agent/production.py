"""Synthesize a Korean research script and render it as a local vertical MP4."""

from __future__ import annotations

import hashlib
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
# 연동 설정: 공통 환경 파일에서 75로 올린다 (visual_qa·creative가 이 값을 함께 쓴다). 기본 = 운영 60초.
MAX_DURATION = int(os.environ.get("SHORTS_MAX_DURATION", "60"))
MAX_TEMPO = 1.5
START_PAD = 0.16
CUE_GAP = 0.14
SCENE_GAP = 0.36
END_PAD = 0.72
SCENE_KINDS = ("hook", "background", "method", "results", "application", "takeaway")
SENTENCE_BREAK = re.compile(r"(?<=[.!?。！？])\s+")
CLAUSE_BREAK = re.compile(r"(?<=[,.!?…，。！？])\s+")
SENTENCE_GAP = 0.22
RESEARCH_SCENE_GAP = 0.25
MIN_CUE = 0.60
MEDIA_ENVIRONMENT = {
    "APPDATA", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LOCALAPPDATA", "LOGNAME",
    "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMDRIVE", "SYSTEMROOT",
    "TZ", "USERDOMAIN", "USERNAME", "USERPROFILE", "WINDIR",
}


class MediaError(RuntimeError):
    """A Shorts media tool or deliverable failed validation."""


class NarrationTimingError(MediaError):
    """The rendered speech needs a shorter or longer editorial script."""


def narration_sentences(scene):
    subtitles = scene["subtitles"]
    sentences = SENTENCE_BREAK.split(" ".join(scene["narration"].split()))
    if (not isinstance(subtitles, list) or not subtitles
            or any(not isinstance(line, str) or not line.strip() or len(line) > 16 or len(line.splitlines()) > 1
                   for line in subtitles)):
        raise ValueError("Each separate screen subtitle must be one line of up to 16 characters")
    result, consumed = [], 0
    for sentence in sentences:
        count = len(CLAUSE_BREAK.split(sentence))
        result.append((sentence, subtitles[consumed:consumed + count]))
        consumed += count
    if consumed != len(subtitles):
        raise ValueError("Korean narration clauses and subtitles must match one-to-one")
    return result


def caption_boundaries(utterance, audio, count, *, weights=None):
    """Find pauses near spoken-clause boundaries, falling back to a proportional split."""
    import numpy as np

    duration = len(audio) / SAMPLE_RATE
    if count == 1:
        return [0.0, duration]
    if duration < count * MIN_CUE:
        raise NarrationTimingError("An utterance has too many short subtitle clauses. Join short clauses.")
    step = SAMPLE_RATE // 100
    windows = audio[:len(audio) // step * step].reshape(-1, step)
    quiet = np.sqrt(np.mean(windows ** 2, axis=1)) < 10 ** (-35 / 20)
    changes = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    pauses = [(first + last) / 200 for first, last in zip(changes[::2], changes[1::2])
              if last - first >= 8]
    if weights is None:
        weights = [sum(char.isalnum() for char in clause) or 1 for clause in CLAUSE_BREAK.split(utterance)]
    total = sum(weights)
    boundaries = [0.0]
    for index in range(1, count):
        earliest = boundaries[-1] + MIN_CUE
        latest = duration - (count - index) * MIN_CUE
        target = min(latest, max(earliest, duration * sum(weights[:index]) / total))
        matches = [pause for pause in pauses if earliest <= pause <= latest and abs(pause - target) <= 0.55]
        boundaries.append(min(matches, key=lambda pause: abs(pause - target), default=target))
    return [*boundaries, duration]


def _trim_utterance(audio):
    """Remove model lead-in/tail silence while retaining space for quiet consonants."""
    import numpy as np

    step = SAMPLE_RATE // 100
    pad = (-len(audio)) % step
    signal = np.pad(audio, (0, pad)) if pad else audio
    windows = signal.reshape(-1, step)
    active = np.flatnonzero(np.sqrt(np.mean(windows ** 2, axis=1)) >= 10 ** (-45 / 20))
    if not len(active):
        return audio
    start = max(0, (active[0] - 6) * step)
    end = min(len(audio), (active[-1] + 9) * step)
    return audio[start:end]


def _compact_narration_pauses(audio):
    """Shorten sustained quiet inside a paragraph before timing its captions."""
    import numpy as np

    step = SAMPLE_RATE // 100
    windows = audio[:len(audio) // step * step].reshape(-1, step)
    if not len(windows):
        return audio
    level = np.sqrt(np.mean(windows ** 2, axis=1))
    floor = min(10 ** (-52 / 20), .04 * np.percentile(level, 90))
    edges = np.flatnonzero(np.diff(np.r_[False, level < floor, False]))
    # 기본(운영 Supertonic): 0.32초 넘는 쉼 → 0.18초. Azure 연동: SHORTS_PAUSE_MIN_WINDOWS=45, KEEP=20 (문장 끝 약 0.4초).
    keep = int(os.environ.get("SHORTS_PAUSE_KEEP_WINDOWS", "9"))
    minimum = int(os.environ.get("SHORTS_PAUSE_MIN_WINDOWS", "32"))
    cuts = [(first + keep, last - keep) for first, last in zip(edges[::2], edges[1::2])
            if first > 0 and last < len(windows) and last - first >= minimum]
    if not cuts:
        return audio
    # Taper both sides of each quiet splice without changing the voiced samples.
    audio = audio.copy()
    fade = np.linspace(0, 1, step // 2)
    parts, cursor = [], 0
    for first, last in cuts:
        start, end = first * step, last * step
        audio[start - len(fade): start] *= fade[::-1]
        audio[end: end + len(fade)] *= fade
        parts.append(audio[cursor:start])
        cursor = end
    return np.concatenate([*parts, audio[cursor:]])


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


def voice_key(story: dict) -> str:
    """영상(논문)마다 목소리를 고정한다. 제목은 수정 요청으로 바뀔 수 있어 논문 링크로 정한다."""
    from .intake import canonical_paper_key
    try:
        return canonical_paper_key(story["source_url"])
    except (KeyError, TypeError, ValueError):
        return story.get("title", "")


def _synthesize(scenes: list[dict], output: Path, *, creative=False, voice_key: str = "") -> dict:
    import numpy as np

    if creative and os.environ.get("SHORTS_TTS_ENGINE", "supertonic") == "azure":
        from .azure_tts import AzureTTS, pick_voice
        from .creative import synthesize

        voice, speed = pick_voice(voice_key)
        return synthesize(scenes, output, AzureTTS(CACHE_DIR / "azure-tts"), voice=voice, speed=speed)
    from supertonic import TTS

    model_dir = Path(os.environ.get("SHORTS_TTS_MODEL_DIR", str(CACHE_DIR / "supertonic3"))).resolve()
    tts = TTS(model="supertonic-3", model_dir=model_dir, auto_download=False,
              intra_op_num_threads=1, inter_op_num_threads=1)
    if tts.sample_rate != SAMPLE_RATE:
        raise MediaError(f"Expected a Supertonic voice sampled at {SAMPLE_RATE} Hz.")
    if creative or "subtitles" in scenes[0]:
        rng = np.random.get_state()
        try:
            np.random.seed(1107)
            if creative:
                from .creative import synthesize
                return synthesize(scenes, output, tts)
            return _synthesize_research(scenes, output, tts)
        finally:
            np.random.set_state(rng)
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


def _synthesize_research(scenes, output, tts):
    import numpy as np

    style = tts.get_voice_style("M1")
    timing = []
    position = 0
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))

        def pause(seconds):
            nonlocal position
            frames = round(seconds * SAMPLE_RATE)
            wav.writeframesraw(bytes(frames * 2))
            position += frames

        pause(START_PAD)
        for index, scene in enumerate(scenes):
            start = 0.0 if index == 0 else position / SAMPLE_RATE
            captions = []
            for turn, (utterance, subtitles) in enumerate(narration_sentences(scene)):
                if turn:
                    pause(SENTENCE_GAP)
                speech, _ = tts.synthesize(utterance, style, total_steps=10, speed=1.08, lang="ko")
                samples = np.asarray(speech, dtype=np.float32).reshape(-1)
                if not samples.size or not np.isfinite(samples).all() or np.max(np.abs(samples)) < 0.001:
                    raise MediaError(f"Supertonic returned invalid speech for {scene['kind']}.")
                samples = _trim_utterance(samples)
                edges = caption_boundaries(utterance, samples, len(subtitles))
                offset = position / SAMPLE_RATE
                captions.extend({"text": text, "start": offset + first, "end": offset + last}
                                for text, first, last in zip(subtitles, edges, edges[1:]))
                wav.writeframesraw((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
                position += len(samples)
            last_scene = index == len(scenes) - 1
            pause(max(END_PAD, 2.9 - (position / SAMPLE_RATE - start)) if last_scene else RESEARCH_SCENE_GAP)
            timing.append({"start": start, "end": position / SAMPLE_RATE, "cues": captions})

    natural = position / SAMPLE_RATE
    longest = max(timing[:-1], key=lambda scene: scene["end"] - scene["start"])
    longest_duration = longest["end"] - longest["start"]
    scene_limit_frames = math.floor(natural * FPS * 7.0 / longest_duration)
    frames = max(MIN_DURATION * FPS + 1, min(MAX_DURATION * FPS - 1, math.ceil(natural * FPS), scene_limit_frames))
    duration = frames / FPS
    tempo = natural / duration
    if not 0.88 <= tempo <= 1.15:
        kind = scenes[timing.index(longest)]["kind"]
        raise NarrationTimingError(f"Speech measures {natural:.1f}s; the {kind} scene measures {longest_duration:.1f}s. "
                                   "Fit 45–60s and seven seconds per scene with tempo between 0.88 and 1.15.")
    if longest_duration / tempo > 7.01:
        kind = scenes[timing.index(longest)]["kind"]
        raise NarrationTimingError(f"The {kind} scene lasts {(longest['end'] - longest['start']) / tempo:.1f}s. "
                                   "Shorten the longest scenes to seven seconds or less.")
    for scene in timing:
        scene["start"] /= tempo
        scene["end"] /= tempo
        for cue in scene["cues"]:
            cue["start"] /= tempo
            cue["end"] /= tempo
            if cue["end"] - cue["start"] < MIN_CUE - 0.001:
                raise NarrationTimingError("An on-screen subtitle is shorter than 0.6s. Join short clauses.")
    timing[-1]["end"] = duration
    return {"duration": duration, "tempo": tempo, "scenes": timing}


def _copy_composition_libraries(composition: Path):
    modules = MEDIA_DIR / "node_modules"
    for filename in ("three.module.js", "three.core.js"):
        shutil.copyfile(modules / "three" / "build" / filename, composition / filename)
    font_dir = modules / "@fontsource-variable" / "noto-sans-kr"
    shutil.copyfile(font_dir / "index.css", composition / "font.css")
    shutil.copytree(font_dir / "files", composition / "files", dirs_exist_ok=True)


def _prepare_composition(story: dict, timeline: dict, composition: Path) -> dict:
    _copy_composition_libraries(composition)
    for filename in ("composition.css", "composition.js", "architecture.js", "planned-visuals.js",
                     "directed-shots.css", "directed-shots.js"):
        shutil.copyfile(MEDIA_DIR / filename, composition / filename)
    source = urlsplit(story["source_url"])
    source_label = f"{source.netloc}{source.path}" if source.netloc else story["source_url"]
    render_data = {
        "title": story["title"], "source": source_label,
        "duration": timeline["duration"],
        "scenes": [{**scene, **timing} for scene, timing in zip(story["scenes"], timeline["scenes"])],
    }
    if "title_lines" in story:
        render_data["titleLines"] = story["title_lines"]
    assets = {}
    video_elements = []
    if "visual_plan" in story:
        from .intake import canonical_paper_key
        from .pixabay import resolve_stock

        render_data["visual_plan"] = story["visual_plan"]
        key = os.environ.get("SHORTS_PIXABAY_API_KEY", "").strip()
        paper = canonical_paper_key(story["source_url"])
        if key:
            assets = resolve_stock(story["scenes"], composition, CACHE_DIR / "pixabay", key=key, paper_id=paper)
        for scene in render_data["scenes"]:
            asset = assets.get(scene["kind"])
            if asset is None:
                continue
            scene["asset"] = asset
            if asset["kind"] == "video":
                path = asset["path"]
                if not re.fullmatch(r"stock/[A-Za-z0-9_.-]+\.mp4", path):
                    raise MediaError("Unexpected local path for the stock video")
                start, duration = scene["start"], scene["end"] - scene["start"]
                duration = min(duration, asset.get("duration", duration))
                if duration <= 0:
                    raise MediaError("Stock video has no playable frames")
                video_elements.append(
                    f'<video class="clip planned-video" src="./{path}" data-start="{start:.6f}" '
                    f'data-duration="{duration:.6f}" data-track-index="1" muted playsinline></video>'
                )
    escaped_data = json.dumps(render_data, ensure_ascii=False).replace("<", r"\u003c")
    index = (MEDIA_DIR / "index.html").read_text(encoding="utf-8")
    index = index.replace("__DURATION__", f"{timeline['duration']:.9f}").replace("__RENDER_DATA__", escaped_data)
    index = index.replace("<!-- __VIDEO_ASSETS__ -->", "\n".join(video_elements))
    (composition / "index.html").write_text(index, encoding="utf-8")
    return assets


def _visual_review(story, assets):
    plan = story["visual_plan"]
    stages = []
    for scene in story["scenes"]:
        visual = scene["visual"]
        stages.append({
            "kind": scene["kind"], "visual": visual["kind"], "explanation": visual["caption"],
            "framing": visual.get("framing", "open"), "motion": visual.get("motion"),
            "source_ref": scene["source_ref"], "requested_stock": visual["stock"]["kind"],
            "stock_reason": visual["stock"]["reason"], "asset": assets.get(scene["kind"]),
            "art_direction": scene.get("direction"),
        })
    treatments = []
    for stage in stages:
        shot = stage["art_direction"]
        if shot is None:
            treatments.append((stage["visual"], stage["framing"], stage["motion"]))
        else:
            treatments.append((shot["background"], shot["caption_y"], shot["transition"],
                               [(prop["shape"], prop["to"]) for prop in shot["objects"]]))
    design = json.dumps([plan["title_layout"], plan["palette"], treatments], sort_keys=True).encode("utf-8")
    signature = hashlib.sha256(design).hexdigest()
    from .intake import canonical_paper_key
    paper = canonical_paper_key(story["source_url"])
    peers = []
    for report in (MEDIA_DIR.parent / "runtime" / "videos").glob("*/v*/visual-review.json"):
        try:
            published = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(published, dict):
            prior_paper = published.get("paper")
            if isinstance(prior_paper, str) and prior_paper != paper and published.get("design_sha256") == signature:
                peers.append(prior_paper)
    return {
        "paper": paper, "concept": plan["concept"], "title_layout": plan["title_layout"],
        "palette": plan["palette"], "design_sha256": signature,
        "same_layout_palette_and_scene_modes_as": sorted(set(peers)),
        "pixabay_configured": bool(os.environ.get("SHORTS_PIXABAY_API_KEY", "").strip()),
        "scenes": stages,
    }


def _write_effects(timeline, path):
    """Create quiet, original transition tones scheduled on scene/caption cues."""
    import numpy as np

    track = np.zeros(round(timeline["duration"] * SAMPLE_RATE), dtype=np.float32)
    time = np.arange(round(0.15 * SAMPLE_RATE)) / SAMPLE_RATE
    envelope = np.sin(np.pi * time / 0.15) ** 2
    for index, scene in enumerate(timeline["scenes"]):
        cues = [(scene["start"], 190 + 20 * (index % 3), 0.020)]
        if len(scene["cues"]) > 1:
            cues.append((scene["cues"][-1]["start"], 410 + 35 * (index % 4), 0.012))
        for position, pitch, volume in cues:
            first = round(position * SAMPLE_RATE)
            last = first + len(time)
            track[first:last] += volume * envelope * np.sin(2 * np.pi * pitch * time)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        stream.writeframes((track * 32767).astype("<i2").tobytes())


def _check_loudness(ffmpeg, video, env):
    log = video.parent / "loudness.log"
    _run([ffmpeg, "-hide_banner", "-nostats", "-cpucount", "1", "-threads", "1", "-i", str(video),
          "-vn", "-af", "ebur128", "-f", "null", "-"], log=log, timeout=90, env=env)
    values = re.findall(r"I:\s+(-?[\d.]+) LUFS", log.read_text(encoding="utf-8", errors="replace"))
    if not values or not -22 <= float(values[-1]) <= -10:
        raise MediaError("The rendered speech loudness must stay between -22 and -10 LUFS.")
    return float(values[-1])


def _narration_displacement(reference, encoded, sample_rate):
    """Measure AAC alignment at the strongest speech excerpt in each third."""
    import numpy as np

    window = sample_rate // 2
    radius = sample_rate // 4
    blocks = reference[:len(reference) // window * window].reshape(-1, window)
    padded = np.pad(encoded, (radius, radius + max(0, len(reference)-len(encoded))))
    offsets = []
    for group in np.array_split(np.arange(len(blocks)), 3):
        if not len(group):
            continue
        index = group[np.argmax(np.sum(blocks[group] ** 2, axis=1))]
        excerpt = blocks[index]
        energy = np.sum(excerpt ** 2)
        if energy < .002:
            continue
        start = index * window
        candidate = padded[start:start + window + 2*radius]
        scores = np.correlate(candidate, excerpt, mode='valid')
        accumulated = np.r_[0, np.cumsum(candidate ** 2, dtype=np.float64)]
        energies = accumulated[window:] - accumulated[:-window]
        scores = scores / np.sqrt(np.maximum(energies * energy, 1e-12))
        best = int(np.argmax(scores))
        if scores[best] < .6:
            raise MediaError("The MP4 audio does not match the timed narration.")
        offsets.append(abs(best-radius) / sample_rate)
    if not offsets or max(offsets) > 2 / FPS:
        raise MediaError("The encoded audio is out of sync with the measured caption timeline.")
    return round(max(offsets) * 1000, 1)


def _check_narration_sync(ffmpeg, narration, video, env):
    import numpy as np

    rate = 4000

    def decode(path):
        command = [ffmpeg, '-nostdin', '-v', 'error', '-threads', '1', '-i', str(path),
                   '-map', '0:a:0', '-ac', '1', '-ar', str(rate), '-f', 'f32le', '-']
        try:
            result = subprocess.run(command, capture_output=True, check=True, timeout=60, env=env,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaError('Unable to decode narration for the audio sync check.') from exc
        return np.frombuffer(result.stdout, dtype='<f4')

    return _narration_displacement(decode(narration), decode(video), rate)


def produce(story: dict, directory: Path) -> Path:
    """Render and verify one story, then publish the verified MP4 in its version directory."""
    directory = directory.resolve()
    scenes = story["scenes"]
    original = "creative" in story
    if original or "title_lines" in story:
        from .editorial import validate_story
        validate_story(story)
    if original:
        from .creative import media_sources, prepare
        from .sound_design import mix, resolve_events
    elif "title_lines" in story:
        scenes = [*scenes, {"kind": "source", "heading": "논문 원문",
                           "narration": "논문 원문은 영상 설명에서 확인하세요.",
                           "subtitles": ["원문은 영상 설명에서 확인"],
                           "visual_nodes": [story["youtube"]["paper_title"], story["youtube"]["published_date"]],
                           "metrics": []}]
    elif tuple(scene["kind"] for scene in scenes) != SCENE_KINDS or any(not scene["narration"].strip() for scene in scenes):
        raise MediaError("Expected all six legacy scenes in order with Korean narration.")
    story = {**story, "scenes": scenes}
    ffmpeg, ffprobe = _media_binary("ffmpeg"), _media_binary("ffprobe")
    node = shutil.which(os.environ.get("SHORTS_NODE", "node"))
    if not node or not (MEDIA_DIR / "node_modules" / "hyperframes" / "dist" / "cli.js").is_file():
        raise MediaError("Install the pinned Shorts media dependencies with npm ci --prefix shorts/media.")

    directory.mkdir(parents=True, exist_ok=True)
    composition = directory / "composition"
    composition.mkdir(exist_ok=True)
    raw_audio = directory / "narration-raw.wav"
    try:
        timeline = _synthesize(scenes, raw_audio, creative=original, voice_key=voice_key(story))
    except (ImportError, OSError, RuntimeError) as exc:
        if isinstance(exc, MediaError):
            raise
        raise MediaError("Supertonic synthesis failed. Install the pinned model into shorts/media/.cache/supertonic3 or set SHORTS_TTS_MODEL_DIR.") from exc
    narration = directory / "narration.wav"
    temporary = CACHE_DIR / "tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    env = _media_environment(temporary)
    samples = round(SAMPLE_RATE * timeline["duration"])
    audio_filter = f"loudnorm=I=-16:TP=-1.5:LRA=11,aresample={SAMPLE_RATE},apad,atrim=end_sample={samples}"
    if timeline["tempo"] != 1.0:
        audio_filter = f"atempo={timeline['tempo']:.12f},{audio_filter}"
    audio_args = ["-af", audio_filter]
    if "title_lines" in story:
        effects = directory / "effects.wav"
        _write_effects(timeline, effects)
        audio_args = ["-i", str(effects), "-filter_complex_threads", "1", "-filter_complex",
                      f"[0:a]{audio_filter}[voice];[voice][1:a]amix=inputs=2:duration=first:normalize=0"]
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-cpucount", "1", "-threads", "1",
          "-filter_threads", "1", "-i", str(raw_audio), *audio_args, "-threads", "1",
          "-c:a", "pcm_s16le", str(narration)], log=directory / "narration.log", timeout=90, env=env)
    raw_audio.unlink()
    if original and any(scene["speech"] for scene in scenes):
        from .caption_alignment import refine
        refine(timeline, narration, ffmpeg, CACHE_DIR, env)
    composition_audio = composition / "narration.wav"
    if original:
        timeline["sound_events"] = resolve_events(story["creative"].get("sound", []), timeline, FPS)
        audio_sources = mix(narration, composition_audio, timeline["sound_events"], ffmpeg, env)
    else:
        shutil.copyfile(narration, composition_audio)
    write_captions(timeline, directory / "captions.vtt")
    (directory / "timing.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if original:
        report = prepare(story, timeline, composition)
    else:
        assets = _prepare_composition(story, timeline, composition)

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
    validate_video_probe(probe, timeline["duration"])
    if "title_lines" in story or (original and any(scene["speech"] for scene in scenes)):
        probe["integrated_lufs"] = _check_loudness(ffmpeg, pending_video, env)
    if original and any(scene["speech"] for scene in scenes):
        probe["narration_displacement_ms"] = _check_narration_sync(ffmpeg, narration, pending_video, env)
    if original and "data-shorts-caption" in story["creative"]["html"]:
        from .visual_qa import check_caption_boxes
        probe["caption_boxes_verified"] = check_caption_boxes(story, timeline, pending_video, ffmpeg, env, FPS)
    if "visual_plan" in story:
        report = _visual_review({**story, "scenes": scenes[:-1]}, assets)
    if original or "visual_plan" in story:
        (directory / "visual-review.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
    if original:
        sources = media_sources(report["assets"]) + audio_sources
        (directory / "media-sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    (directory / "ffprobe.json").write_text(json.dumps(probe, indent=2) + "\n", encoding="utf-8")
    video = directory / "video.mp4"
    pending_video.replace(video)
    return video
