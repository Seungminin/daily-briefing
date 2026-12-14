"""Prepare a paper-specific composition and its measured narration timeline."""

import hashlib
import html
import json
import math
import os
import re
import shutil
import textwrap
import wave
from html.parser import HTMLParser

from . import production
from .intake import canonical_paper_key
from .pixabay import resolve_stock


MAGAZINE_ROLES = {'data-shorts-layout', 'data-shorts-title', 'data-shorts-emphasis',
                  'data-shorts-main', 'data-shorts-caption'}
MASCOT_ASSETS = ('mascot-gesture.webp', 'mascot-review.webp')
NARRATION_VOICE = 'M3'
NARRATION_SPEED = 1.10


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
        self.frame_roles = set()
        self.has_mascot = False
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attributes):
        if tag in {'script', 'style', 'link', 'base', 'iframe', 'object', 'embed', 'form', 'meta'}:
            raise ValueError(f'Put authored {tag} behavior in the local composition files')
        attrs = dict(attributes)
        self.frame_roles.update(MAGAZINE_ROLES.intersection(attrs))
        if 'data-shorts-mascot' in attrs:
            source = (attrs.get('src') or '').removeprefix('./')
            if tag != 'img' or source not in MASCOT_ASSETS or 'hidden' in attrs:
                raise ValueError('Use a visible, bundled mascot image for data-shorts-mascot')
            self.has_mascot = True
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


def validate_sources(creative, segment_ids, *, require_magazine=False, require_mascot=False):
    _validate_css(creative['css'])
    markup = _CompositionMarkup(creative['html'])
    if require_magazine and not MAGAZINE_ROLES <= markup.frame_roles:
        missing = ', '.join(sorted(MAGAZINE_ROLES - markup.frame_roles))
        raise ValueError(f'The magazine composition is missing layout roles: {missing}')
    if require_mascot and not markup.has_mascot:
        raise ValueError('Place the bundled channel mascot in the opening with data-shorts-mascot')
    if any(name not in segment_ids for _, _, name, _ in markup.videos):
        raise ValueError('A stock video token refers to an unknown segment')


def synthesize(scenes, output, tts, *, voice=NARRATION_VOICE, speed=NARRATION_SPEED):
    import numpy as np

    rate = production.SAMPLE_RATE
    fps = production.FPS
    style = None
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
            if scene['speech']:
                if style is None:
                    style = tts.get_voice_style(voice)
                spoken = ' '.join(line.get('spoken') or line['text'] for line in scene['speech'])
                audio, _ = tts.synthesize(spoken, style, total_steps=10, speed=speed, lang='ko',
                                          max_chunk_length=len(spoken), silence_duration=0.0)
                audio = np.asarray(audio, dtype=np.float32).reshape(-1)
                if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < .001:
                    raise production.MediaError(f"TTS returned invalid speech for {scene['kind']}.")
                audio = production._compact_narration_pauses(production._trim_utterance(audio))
                wav.writeframesraw((audio.clip(-1, 1) * 32767).astype('<i2').tobytes())
                position += len(audio)
                parts, weights, ranges = [], [], []
                pronunciations = {}
                for line in scene['speech']:
                    text = ' '.join(line['text'].split())
                    chunks = textwrap.wrap(text, width=16, break_long_words=False, break_on_hyphens=False)
                    counts = [sum(char.isalnum() for char in chunk) or 1 for chunk in chunks]
                    spoken_count = sum(char.isalnum() for char in (line.get('spoken') or text)) or 1
                    weights.extend(count * spoken_count / sum(counts) for count in counts)
                    first = len(parts)
                    if len(chunks) == 1 and line.get('spoken') and line['spoken'] != text:
                        pronunciations[first] = line['spoken']
                    parts.extend(chunks)
                    ranges.append((text, first, len(parts)))
                timing = production.caption_boundaries(spoken, audio, len(parts), weights=weights)
                cues.extend({'text': part, 'start': start + first, 'end': start + last}
                            for part, first, last in zip(parts, timing, timing[1:]))
                for index, pronunciation in pronunciations.items():
                    cues[index]['spoken'] = pronunciation
                utterances.extend({'text': text, 'start': start + timing[first], 'end': start + timing[last]}
                                  for text, first, last in ranges)
            pause(scene['hold'])
            segment = {'kind': scene['kind'], 'start': start, 'end': position / rate, 'cues': cues}
            if utterances:
                segment['utterances'] = utterances
            timings.append(segment)

        # A short closing hold can cover rounding and synthesis variation without retiming speech.
        missing = round(production.MIN_DURATION * rate) - position
        if 0 < missing <= rate and timings[-1].get('utterances'):
            if missing + round(scenes[-1]['hold'] * rate) <= rate:
                pause(missing / rate)

    natural = position / rate
    frames = math.ceil(natural * fps)
    duration = frames / fps
    if not production.MIN_DURATION <= duration <= production.MAX_DURATION:
        raise production.NarrationTimingError(
            f'The current recording and authored holds total {natural:.1f}s. '
            f'Revise speech or holds to fit {production.MIN_DURATION}–{production.MAX_DURATION}s at the fixed {speed:.2f} narration speed.'
        )
    timings[-1]['end'] = duration
    return {'duration': duration, 'tempo': 1.0, 'scenes': timings}


def prepare(story, timeline, composition):
    production._copy_composition_libraries(composition)
    shutil.copyfile(production.MEDIA_DIR / 'shorts-layout.css', composition / 'shorts-layout.css')
    fonts = production.MEDIA_DIR.parents[1] / 'assets' / 'fonts'
    for filename in ('Pretendard-SemiBold.woff2', 'Pretendard-Bold.otf'):
        shutil.copyfile(fonts / filename, composition / filename)
    paper = canonical_paper_key(story['source_url'])
    key = os.environ.get('SHORTS_PIXABAY_API_KEY', '').strip()
    assets = resolve_stock(story['scenes'], composition, production.CACHE_DIR / 'pixabay',
                           key=key, paper_id=paper)
    shots = {shot['kind']: shot for shot in timeline['scenes']}

    source = story['creative']
    duration = timeline['duration']
    authored = _CompositionMarkup(source['html'])
    if authored.has_mascot:
        for filename in MASCOT_ASSETS:
            shutil.copyfile(production.MEDIA_DIR / filename, composition / filename)
    markup = authored.mount_videos(assets, shots, duration)
    title = html.escape(story['title'])
    index = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; base-uri 'none'; form-action 'none'">
  <title>{title}</title>
  <link rel="stylesheet" href="./font.css">
  <link rel="stylesheet" href="./shorts-layout.css">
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
    data = json.dumps({'duration': duration, 'scenes': timeline['scenes'], 'assets': screen_assets,
                       'soundEvents': timeline.get('sound_events', []), 'title': story['title']}, ensure_ascii=False)
    runtime = f"""import {{draw}} from './film.js';
const film = {data};
film.root = document.querySelector('#film');
const layout = film.root.querySelector('[data-shorts-layout]');
const title = layout?.querySelector('[data-shorts-title]');
const caption = layout?.querySelector('[data-shorts-caption] > span');
if (layout) {{
  const brand = document.createElement('header');
  brand.setAttribute('data-shorts-brand', '');
  brand.textContent = '승테크랩';
  layout.prepend(brand);
}}
if (title && !title.textContent.trim()) title.textContent = film.title;
const hook = title?.innerHTML;
const cues = film.scenes.flatMap(scene => scene.cues);
const widths = new Map();
const fontsReady = layout ? Promise.all([document.fonts.load('700 96px Pretendard'), document.fonts.load('600 67px Pretendard')])
  : document.fonts.ready;
async function renderFrame(time) {{
  await Promise.all([draw(time, film), fontsReady]);
  if (title && title.innerHTML !== hook) title.innerHTML = hook;
  if (!caption) return;
  const text = cues.find(cue => cue.start <= time && time < cue.end)?.text ?? '';
  caption.hidden = !text;
  if (!text || caption.textContent === text) return;
  caption.textContent = text;
  if (!widths.has(text)) {{
    caption.style.fontSize = '67px';
    const available = caption.parentElement.clientWidth - 90;
    const actual = caption.getBoundingClientRect().width;
    widths.set(text, Math.min(67, Math.floor(67 * (available - 84) / Math.max(1, actual - 84))));
  }}
  caption.style.fontSize = widths.get(text) + 'px';
}}
window.addEventListener('hf-seek', event => {{
  event.detail.waitUntil(renderFrame(event.detail.time));
}});
await renderFrame(0);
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
