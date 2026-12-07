"""Fit the authored captions to a local transcript without replacing their text."""

import json
import logging
import os
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory


LOG = logging.getLogger('shorts')


def _letters(text):
    return ''.join(char for char in text.casefold() if char.isalnum())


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
    expected = [_letters(cue['text']) for cue in cues]
    matcher = SequenceMatcher(None, ''.join(expected), ''.join(recognized), autojunk=False)
    if matcher.ratio() < .55:
        return 0
    matches = {first + i: second + i for first, second, size in matcher.get_matching_blocks()
               for i in range(size)}

    candidates, offset = [], 0
    for text in expected:
        boundary = matches.get(offset)
        candidates.append(times[boundary] if boundary is not None and len(text) >= 2
                          and matches.get(offset + 1) == boundary + 1 else None)
        offset += len(text)

    count, index = 0, 0
    for scene in timeline['scenes']:
        current = scene['cues']
        if not current:
            continue
        original = [cue['start'] for cue in current]
        end = current[-1]['end']
        starts = original[:]
        for cue_index, time in enumerate(candidates[index:index + len(current)]):
            lower = starts[cue_index - 1] + .32 if cue_index else scene['start']
            upper = (original[cue_index + 1] if cue_index + 1 < len(current) else end) - .32
            if time is not None and lower <= time <= upper and abs(time - original[cue_index]) <= 1.35:
                starts[cue_index] = time
                count += 1
        updated = dict(zip(original, starts))
        for cue, first, last in zip(current, starts, [*starts[1:], end]):
            cue.update(start=first, end=last)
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
            words = json.loads(transcript.with_suffix('.json').read_text(encoding='utf-8'))['transcription']
            count = align_cues(timeline, words)
            LOG.info('Caption timing matched %d spoken boundaries', count)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        LOG.warning('Caption recognizer unavailable, retaining waveform timing (%s)', type(exc).__name__)
