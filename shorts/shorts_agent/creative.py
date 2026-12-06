"""Prepare a paper-specific composition and its measured narration timeline."""

import hashlib
import html
import json
import math
import os
import re
import textwrap
import wave
from html.parser import HTMLParser

from . import production
from .intake import canonical_paper_key
from .pixabay import resolve_stock


def _local_asset(value):
    if not re.fullmatch(r'(?:#[A-Za-z0-9_.:-]+|(?:\./)?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)', value):
        raise ValueError('Composition assets must use local paths')
    if '..' in value.split('/'):
        raise ValueError('Composition assets must stay in the render directory')


def _validate_css(css):
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    css = re.sub(r'\\([0-9a-fA-F]{1,6})\s?|\\([^\n])',
                 lambda match: chr(min(int(match[1], 16), 0x10ffff)) if match[1] else match[2], css)
    if re.search(r'@import\b', css, re.I):
        raise ValueError('Composition CSS imports must be supplied as local modules')
    for match in re.finditer(r'\burl\s*\(([^)]*)\)', css, re.I):
        _local_asset(match[1].strip().strip("'").strip('"'))


class _CompositionMarkup(HTMLParser):
    """Validate references before the Node compiler can load them."""

    def __init__(self, markup):
        super().__init__()
        self.markup = markup
        self.offsets = [0, *(match.end() for match in re.finditer('\n', markup))]
        self.videos = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attributes):
        if tag in {'script', 'style', 'link', 'base', 'iframe', 'object', 'embed', 'form', 'meta'}:
            raise ValueError(f'Put authored {tag} behavior in the local composition files')
        attrs = dict(attributes)
        for name, value in attributes:
            if name.startswith('on') or name in {'srcset', 'imagesrcset', 'ping', 'srcdoc', 'data-composition-src'}:
                raise ValueError(f'Unsupported authored HTML attribute: {name}')
            if name in {'src', 'href', 'xlink:href', 'poster', 'data-src', 'background'}:
                _local_asset(value or '')
            if value and (name == 'style' or re.search(r'\burl\s*\(', value, re.I)):
                _validate_css(value)
        tokens = [name for name in attrs if re.fullmatch(r'\{\{video:[a-z][a-z0-9_-]*\}\}', name)]
        if not tokens:
            return
        if tag != 'video' or len(tokens) != 1:
            raise ValueError('Each stock token must appear once inside its video opening tag')
        line, column = self.getpos()
        start = self.offsets[line-1] + column
        token = tokens[0]
        del attrs[token]
        self.videos.append((start, start+len(self.get_starttag_text()), token[8:-2], attrs))

    def mount_videos(self, assets, shots, duration):
        markup = self.markup
        for first, last, name, attrs in reversed(self.videos):
            asset, shot = assets.get(name), shots[name]
            attrs = dict(attrs)
            if not asset or asset['kind'] != 'video':
                for attr in ('src', 'data-start', 'data-duration', 'data-track-index', 'data-media-start'):
                    attrs.pop(attr, None)
                attrs['hidden'] = None
            else:
                start = float(attrs.get('data-start', shot['start']))
                offset = float(attrs.get('data-media-start', 0))
                default_length = shot['end'] - shot['start']
                length = min(float(attrs.get('data-duration', default_length)),
                             asset['duration']-offset, duration-start)
                if not all(math.isfinite(value) for value in (start, offset, length)) or min(start, offset) < 0 or length <= 0:
                    raise ValueError(f'Invalid placement or trim for Pixabay video {name}')
                attrs.update({'class': f"{attrs.get('class') or ''} clip".strip(),
                              'src': './'+asset['path'], 'muted': None, 'playsinline': None,
                              'data-start': f'{start:.9f}', 'data-duration': f'{length:.9f}'})
                attrs.setdefault('data-track-index', '1')
                attrs.pop('data-has-audio', None)
            parts = [attr if value is None else f'{attr}="{html.escape(value, quote=True)}"'
                     for attr, value in attrs.items()]
            replacement = '<video ' + ' '.join(parts) + '>'
            markup = markup[:first] + replacement + markup[last:]
        return markup


def validate_sources(creative, segment_ids):
    _validate_css(creative['css'])
    markup = _CompositionMarkup(creative['html'])
    if any(name not in segment_ids for _, _, name, _ in markup.videos):
        raise ValueError('A stock video token refers to an unknown segment')


def synthesize(scenes, output, tts):
    import numpy as np

    rate = production.SAMPLE_RATE
    fps = production.FPS
    voice = None
    position = 0
    timings = []
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))

        def pause(seconds):
            nonlocal position
            frames = round(seconds * rate)
            wav.writeframesraw(bytes(2 * frames))
            position += frames

        for scene in scenes:
            start, cues, utterances = position / rate, [], []
            for index, line in enumerate(scene['speech']):
                if voice is None:
                    voice = tts.get_voice_style('M1')
                if index:
                    pause(production.SENTENCE_GAP)
                spoken = line.get('spoken') or line['text']
                audio, _ = tts.synthesize(spoken, voice, total_steps=10, speed=1.08, lang='ko')
                audio = np.asarray(audio, dtype=np.float32).reshape(-1)
                if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < .001:
                    raise production.MediaError(f"Supertonic returned invalid speech for {scene['kind']}.")
                audio = production._trim_utterance(audio)
                cue_start = position / rate
                wav.writeframesraw((audio.clip(-1, 1) * 32767).astype('<i2').tobytes())
                position += len(audio)
                text = ' '.join(line['text'].split())
                parts = textwrap.wrap(text, width=16, break_long_words=False, break_on_hyphens=False)
                if any(len(part) > 16 for part in parts):
                    raise production.NarrationTimingError(
                        f"An unbroken caption token exceeds 16 characters in {scene['kind']}. "
                        "Use a shorter display label or put spaces at natural word boundaries."
                    )
                timing = production.caption_boundaries(spoken, audio, len(parts), phrases=parts)
                cues.extend({'text': part, 'start': cue_start + first, 'end': cue_start + last}
                            for part, first, last in zip(parts, timing, timing[1:]))
                utterances.append({'text': text, 'start': cue_start, 'end': position / rate})
            pause(scene['hold'])
            segment = {'kind': scene['kind'], 'start': start, 'end': position / rate, 'cues': cues}
            if utterances:
                segment['utterances'] = utterances
            timings.append(segment)

    natural = position / rate
    frames = min(production.MAX_DURATION * fps, max(production.MIN_DURATION * fps, math.ceil(natural * fps)))
    duration = frames / fps
    tempo = natural / duration
    if not .94 <= tempo <= 1.06:
        raise production.NarrationTimingError(
            f'The current recording and authored holds total {natural:.1f}s. '
            'Revise speech or holds for a 45–60s film at a natural speaking pace.'
        )
    for scene in timings:
        for entry in (scene, *scene['cues'], *scene.get('utterances', ())):
            entry['start'] /= tempo
            entry['end'] /= tempo
    timings[-1]['end'] = duration
    return {'duration': duration, 'tempo': tempo, 'scenes': timings}


def prepare(story, timeline, composition):
    production._copy_composition_libraries(composition)
    paper = canonical_paper_key(story['source_url'])
    key = os.environ.get('SHORTS_PIXABAY_API_KEY', '').strip()
    assets = resolve_stock(story['scenes'], composition, production.CACHE_DIR / 'pixabay',
                           key=key, paper_id=paper)
    shots = {shot['kind']: shot for shot in timeline['scenes']}

    source = story['creative']
    duration = timeline['duration']
    markup = _CompositionMarkup(source['html']).mount_videos(assets, shots, duration)
    title = html.escape(story['title'])
    index = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; base-uri 'none'; form-action 'none'">
  <title>{title}</title>
  <link rel="stylesheet" href="./font.css">
  <link rel="stylesheet" href="./film.css">
</head>
<body>
  <main id="film" data-composition-id="film" data-start="0" data-duration="{duration:.9f}"
        data-width="{production.WIDTH}" data-height="{production.HEIGHT}" data-no-timeline>
    {markup}
    <audio id="narration" class="clip" src="./narration.wav" data-start="0"
           data-duration="{duration:.9f}" data-track-index="0"></audio>
  </main>
  <script type="module" src="./film-runtime.js"></script>
</body>
</html>
"""
    (composition / 'index.html').write_text(index, encoding='utf-8')
    (composition / 'film.css').write_text(source['css'], encoding='utf-8')
    (composition / 'film.js').write_text(source['javascript'], encoding='utf-8')
    screen_assets = {key: {field: asset[field] for field in ('kind', 'path', 'duration') if field in asset}
                     for key, asset in assets.items()}
    data = json.dumps({'duration': duration, 'scenes': timeline['scenes'], 'assets': screen_assets}, ensure_ascii=False)
    runtime = f"""import {{draw}} from './film.js';
const film = {data};
film.root = document.querySelector('#film');
window.addEventListener('hf-seek', event => {{
  const ready = draw(event.detail.time, film);
  event.detail.waitUntil(Promise.all([ready, document.fonts.ready]));
}});
await draw(0, film);
"""
    (composition / 'film-runtime.js').write_text(runtime, encoding='utf-8')
    return {
        'paper': paper, 'concept': source['concept'], 'assets': assets,
        'source_sha256': hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest(),
    }


def media_sources(assets):
    """Build publishing credits from media selected for this render."""
    unique = {}
    for asset in assets.values():
        url = asset['page_url']
        unique[url] = {
            'credit': asset['credit'], 'url': url, 'kind': asset['kind'],
            'license_url': 'https://pixabay.com/service/terms/',
        }
    return list(unique.values())
