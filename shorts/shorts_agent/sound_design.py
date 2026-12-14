"""Mix the channel's music and paper-specific effects under measured narration."""

import json
import os
import math
import subprocess
import wave
from pathlib import Path


AUDIO = Path(__file__).resolve().parents[1] / 'media' / 'audio'
EFFECTS = {
    'whoosh': (.34, -22),
    'pop': (.16, -21),
    'click': (.09, -23),
    'impact': (.37, -19),
    'digital': (.23, -22),
}


def validate_events(events, scenes):
    if not isinstance(events, list):
        raise ValueError('Sound cues must be an array')
    phrases = {scene['kind']: [' '.join(line['text'].split()) for line in scene['speech']] for scene in scenes}
    names = set()
    for event in events:
        if not isinstance(event, dict) or set(event) != {'id', 'scene', 'phrase', 'offset', 'kind'}:
            raise ValueError('Invalid sound cue fields')
        name, scene, phrase, offset, kind = (event[key] for key in ('id', 'scene', 'phrase', 'offset', 'kind'))
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError('Sound cue IDs must be nonempty and unique')
        if not isinstance(scene, str) or scene not in phrases or not isinstance(kind, str) or kind not in EFFECTS:
            raise ValueError(f'Sound cue {name} has an unknown scene or sound')
        if phrase is not None and (not isinstance(phrase, str) or not phrase.strip()
                                   or sum(' '.join(phrase.split()) in line for line in phrases[scene]) != 1):
            raise ValueError(f'Sound cue {name} must match one narration phrase in {scene}')
        if type(offset) not in (int, float) or not math.isfinite(offset) or not 0 <= offset <= 2:
            raise ValueError(f'Sound cue {name} offset must be within 0–2 seconds')
        names.add(name)


def _phrase_start(scene, phrase):
    line = next(line for line in scene['utterances'] if phrase in line['text'])
    remaining = line['text'].index(phrase)
    for cue in scene.get('cues', []):
        if not line['start'] <= cue['start'] < line['end']:
            continue
        if remaining < len(cue['text']):
            word = cue['text'].rfind(' ', 0, remaining) + 1
            return cue.get('word_starts', {}).get(str(word), cue['start'])
        remaining -= len(cue['text']) + 1
    return line['start']


def resolve_events(events, timeline, fps):
    scenes = {scene['kind']: scene for scene in timeline['scenes']}
    resolved = []
    for event in events:
        scene = scenes[event['scene']]
        anchor = scene['start']
        if event['phrase'] is not None:
            phrase = ' '.join(event['phrase'].split())
            anchor = _phrase_start(scene, phrase)
        start = math.ceil((anchor + event['offset']) * fps - 1e-9) / fps
        if start < scene['end']:
            resolved.append({**event, 'time': start})
    return sorted(resolved, key=lambda event: event['time'])


def _effect(kind, rate):
    import numpy as np

    duration, peak_db = EFFECTS[kind]
    time = np.arange(round(duration * rate)) / rate
    progress = time / duration
    sine = lambda cycles: np.sin(2 * np.pi * cycles)
    if kind == 'whoosh':
        noise = np.random.default_rng(31).standard_normal(len(time))
        smooth_noise = np.convolve(noise, np.hanning(29) / 14, mode='same')
        wave_shape = (.72 * smooth_noise + .12 * sine(170 * time + 120 * time ** 2)) * np.sin(np.pi * progress)
    elif kind == 'pop':
        wave_shape = sine(170 * time + 24 * (1 - np.exp(-22 * time))) * np.exp(-27 * time)
    elif kind == 'click':
        wave_shape = (sine(970 * time) + .27 * sine(1660 * time)) * np.exp(-65 * time)
    elif kind == 'impact':
        wave_shape = (sine(58 * time + 2.1 * (1 - np.exp(-26 * time)))
                      + .24 * sine(140 * time) + .08 * sine(480 * time)) * np.exp(-13 * time)
    else:
        wave_shape = .66 * sine(520 * time + 760 * time ** 2) * np.exp(-34 * time)
        after = np.maximum(0, time - .061)
        wave_shape += .55 * sine(845 * after) * np.exp(-33 * after) * np.minimum(after / .005, 1)
    envelope = np.minimum(time / .006, 1) * np.minimum((duration - time) / .026, 1)
    effect = wave_shape * envelope
    return (effect * (10 ** (peak_db / 20) / np.max(np.abs(effect)))).astype(np.float32)


def _speech_activity(voice, rate):
    import numpy as np

    block = rate // 100
    frames = len(voice)
    padded = np.pad(voice, ((0, -frames % block), (0, 0)))
    rms = np.sqrt(np.mean(padded.reshape(-1, block, voice.shape[1]) ** 2, axis=(1, 2)))
    target = np.clip((20 * np.log10(np.maximum(rms, 1e-7)) + 48) / 18, 0, 1)
    envelope = np.empty_like(target)
    level = 0
    for index, activity in enumerate(target):
        coefficient = .62 if activity > level else .055
        level += coefficient * (activity - level)
        envelope[index] = level
    return np.interp(np.arange(frames), np.arange(len(rms)) * block, envelope).astype(np.float32)


def mix(narration, output, events, ffmpeg, env):
    """Preserve the original narration samples and return publishing credits."""
    import numpy as np

    sources = json.loads((AUDIO / 'sources.json').read_text(encoding='utf-8'))
    with wave.open(str(narration), 'rb') as wav:
        rate, frames, channels = wav.getframerate(), wav.getnframes(), wav.getnchannels()
        if wav.getsampwidth() != 2:
            raise ValueError('Sound design requires a 16-bit PCM narration WAV')
        voice = np.frombuffer(wav.readframes(frames), dtype='<i2').reshape(-1, channels).astype(np.float32) / 32768
    # 연동 설정 SHORTS_BGM_LOOP=1: 내레이션이 공통 BGM(62초)보다 길면 반복한다. 이음매 샘플 손실을 1초 여유로 덮는다.
    loop = os.environ.get('SHORTS_BGM_LOOP', '0') == '1'
    result = subprocess.run(
        [ffmpeg, '-nostdin', '-v', 'error', '-threads', '1', *(['-stream_loop', '-1'] if loop else []),
         '-i', str(AUDIO / sources['bgm']['file']),
         '-t', f'{frames / rate + (1.0 if loop else 0.0):.9f}', '-ar', str(rate), '-ac', '2', '-f', 'f32le', '-'],
        capture_output=True, check=True, timeout=45, env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    music = np.frombuffer(result.stdout, dtype='<f4').reshape(-1, 2)[:frames].copy()
    if len(music) != frames:
        raise ValueError('The common background music is shorter than this narration')
    music *= 10 ** (-28 / 20) / np.sqrt(np.mean(music ** 2))
    fade_in, fade_out = round(.7 * rate), round(1.25 * rate)
    music[:fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)[:, None]
    music[-fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)[:, None]
    activity = _speech_activity(voice, rate)
    music *= (10 ** (-10 * activity / 20))[:, None]
    effects = np.zeros(frames, dtype=np.float32)
    for event in events:
        first = round(event['time'] * rate)
        room = frames - first
        clip = _effect(event['kind'], rate)[:max(0, room)]
        effects[first:first + len(clip)] += clip
    music += (effects * (10 ** (-5 * activity / 20)))[:, None]
    voice = np.broadcast_to(voice, music.shape)
    # Reduce only the added audio when it would exceed the available peak headroom.
    np.clip(music, np.minimum(0, -.985 - voice), np.maximum(0, .985 - voice), out=music)
    pcm = np.rint(np.clip(voice + music, -1, 32767 / 32768) * 32768).astype('<i2')
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm.tobytes())
    credits = [sources['bgm']] + ([sources['sfx']] if events else [])
    return [{key: value for key, value in credit.items() if key != 'file'} for credit in credits]
