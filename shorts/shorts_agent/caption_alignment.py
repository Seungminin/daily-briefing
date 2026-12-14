"""Fit the authored captions to a local transcript without replacing their text."""

import json
import logging
import os
import re
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory


LOG = logging.getLogger('shorts')


def _letters(text):
    return ''.join(char for char in text.casefold() if char.isalnum())


def _matching_positions(expected, recognized):
    matcher = SequenceMatcher(None, expected, recognized, autojunk=False)
    positions = {first + i: second + i for first, second, size in matcher.get_matching_blocks()
                 for i in range(size)}
    return matcher.ratio(), positions


def _cue_tracks(cues, recognized, times):
    display = [_letters(cue['text']) for cue in cues]
    pronunciation = [_letters(cue.get('spoken') or cue['text']) for cue in cues]
    tracks = []
    for texts in (display,) if display == pronunciation else (display, pronunciation):
        ratio, matched = _matching_positions(''.join(texts), recognized)
        if ratio < .55:
            continue
        anchors = []
        offset = 0
        for cue, text, written in zip(cues, texts, display):
            # Spoken numbers can have a different length. Map shared words back to the displayed spelling.
            mapping = None if text == written else _matching_positions(written, text)[1]
            offsets = {word.start(): len(_letters(cue['text'][:word.start()])) for word in re.finditer(r'\S+', cue['text'])}
            starts = {}
            for raw, index in offsets.items():
                position = index if mapping is None else mapping.get(index)
                if position is None:
                    continue
                token = matched.get(offset + position)
                if token is not None and matched.get(offset + position + 1) == token + 1:
                    starts[str(raw)] = times[token]
            token = matched.get(offset)
            first = times[token] if token is not None and len(text) >= 2 and matched.get(offset + 1) == token + 1 else None
            anchors.append((first, starts))
            offset += len(text)
        tracks.append((ratio, anchors))
    return [anchors for _, anchors in sorted(tracks, key=lambda track: track[0], reverse=True)]


def align_cues(timeline, words):
    recognized, times = [], []
    for word in words:
        text = _letters(word['text'])
        if not text:
            continue
        start, end = (word['offsets'][key] / 1000 for key in ('from', 'to'))
        recognized.append(text)
        times.extend(start + (end - start) * i / len(text) for i in range(len(text)))

    cues = [cue for scene in timeline['scenes'] for cue in scene['cues']]
    tracks = _cue_tracks(cues, ''.join(recognized), times)
    if not tracks:
        return 0

    count, index = 0, 0
    for scene in timeline['scenes']:
        current = scene['cues']
        if not current:
            continue
        original = [cue['start'] for cue in current]
        end = current[-1]['end']
        starts = original[:]
        for cue_index, _ in enumerate(current):
            lower = starts[cue_index - 1] + .32 if cue_index else scene['start']
            upper = (original[cue_index + 1] if cue_index + 1 < len(current) else end) - .32
            candidates = [track[index + cue_index][0] for track in tracks]
            measured = next((time for time in candidates if time is not None and lower <= time <= upper
                             and abs(time - original[cue_index]) <= 1.35), None)
            if measured is not None:
                starts[cue_index] = measured
                count += 1
        updated = dict(zip(original, starts))
        for cue_index, (cue, first, last) in enumerate(zip(current, starts, [*starts[1:], end])):
            cue.update(start=first, end=last)
            offsets = {}
            for track in reversed(tracks):
                offsets.update({word: time for word, time in track[index + cue_index][1].items()
                                if first <= time < last})
            if offsets:
                cue['word_starts'] = offsets
        for phrase in scene.get('utterances', []):
            phrase['start'] = updated.get(phrase['start'], phrase['start'])
            phrase['end'] = updated.get(phrase['end'], phrase['end'])
        index += len(current)
    return count


def refine(timeline, narration, ffmpeg, cache, env):
    """Use the offline recognizer when installed, retaining acoustic cues otherwise."""
    directory = cache / 'whisper'
    local = directory / 'runtime' / 'Release' / 'whisper-cli.exe'
    binary = os.environ.get('SHORTS_WHISPER_PATH') or (str(local) if local.is_file() else shutil.which('whisper-cli'))
    model = Path(os.environ.get('SHORTS_WHISPER_MODEL') or directory / 'ggml-base-q5_1.bin')
    if not binary or not model.is_file():
        return
    try:
        with TemporaryDirectory(prefix='caption-', dir=narration.parent) as temporary:
            scratch = Path(temporary)
            voice, transcript = scratch / 'voice.wav', scratch / 'transcript'
            options = {'check': True, 'capture_output': True, 'timeout': 90, 'env': env}
            subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', str(narration),
                            '-ar', '16000', '-ac', '1', str(voice)], **options)
            subprocess.run([binary, '-m', str(model), '-f', str(voice), '-l', 'ko', '-ng', '-t', '4',
                            '-oj', '-of', str(transcript), '-sow', '-ml', '1'], **options)
            # whisper가 한글 바이트를 토큰 경계에서 쪼개면 UTF-8이 깨져 보정 전체가 꺼진다 → 깨진 글자만 대체.
            raw = transcript.with_suffix('.json').read_bytes().decode('utf-8', errors='replace')
            words = json.loads(raw)['transcription']
            count = align_cues(timeline, words)
            LOG.info('Caption timing matched %d spoken boundaries', count)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        LOG.warning('Caption recognizer unavailable, retaining waveform timing (%s)', type(exc).__name__)
