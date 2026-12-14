"""공통 Azure 음성(TTS). Claude·Codex 어느 엔진이 대본을 쓰든 같은 목소리·속도로 합성한다.

설정은 공통 환경 파일(SHORTS_COMMON_ENV)에서 읽는다. 키는 출력하지 않는다.
- AZURE_SPEECH_KEY, AZURE_SPEECH_REGION
- SHORTS_TTS_VOICE_POOL  기본 "ko-KR-InJoonNeural@1.1,ko-KR-SunHiNeural@1.1,ko-KR-JiMinNeural@1.1"
목소리는 영상 제목 해시로 고른다 (같은 영상은 재제작·수정 때도 같은 목소리). shorts-studio EXP-011~013 채택안.
"""
from __future__ import annotations

import hashlib
import io
import os
import urllib.error
import urllib.request
import wave
from pathlib import Path
from xml.sax.saxutils import escape

DEFAULT_POOL = 'ko-KR-InJoonNeural@1.1,ko-KR-SunHiNeural@1.1,ko-KR-JiMinNeural@1.1'
FORMAT = 'riff-44100hz-16bit-mono-pcm'


def pick_voice(key: str, pool: str | None = None) -> tuple[str, float]:
    entries = [item.strip().partition('@') for item in (pool or os.environ.get('SHORTS_TTS_VOICE_POOL')
                                                        or DEFAULT_POOL).split(',') if item.strip()]
    voice, _, speed = entries[int(hashlib.sha256(key.encode('utf-8')).hexdigest(), 16) % len(entries)]
    return voice, float(speed or 1.0)


class AzureTTS:
    sample_rate = 44100

    def __init__(self, cache: Path):
        self.key = os.environ.get('AZURE_SPEECH_KEY', '')
        self.region = os.environ.get('AZURE_SPEECH_REGION', '')
        if not self.key or not self.region:
            raise RuntimeError('AZURE_SPEECH_KEY and AZURE_SPEECH_REGION are required in the common environment file.')
        self.cache = cache

    def get_voice_style(self, voice: str) -> str:
        if not voice.startswith('ko-KR-'):
            raise RuntimeError(f'Not an Azure Korean voice: {voice}')
        return voice

    @staticmethod
    def ssml(text: str, voice: str, speed: float) -> str:
        return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="ko-KR">'
                f'<voice name="{voice}"><prosody rate="{round((speed - 1) * 100):+d}%">{escape(text)}'
                '</prosody></voice></speak>')

    def fetch(self, ssml: str) -> bytes:
        self.cache.mkdir(parents=True, exist_ok=True)
        path = self.cache / (hashlib.sha256((FORMAT + ssml).encode('utf-8')).hexdigest()[:24] + '.wav')
        if path.is_file():
            return path.read_bytes()
        request = urllib.request.Request(
            f'https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1',
            data=ssml.encode('utf-8'), method='POST',
            headers={'Ocp-Apim-Subscription-Key': self.key, 'Content-Type': 'application/ssml+xml',
                     'X-Microsoft-OutputFormat': FORMAT, 'User-Agent': 'research-shorts'})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'Azure TTS request failed: HTTP {error.code}') from None
        except urllib.error.URLError as error:
            raise RuntimeError(f'Azure TTS is unreachable: {error.reason}') from None
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(data)
        os.replace(temporary, path)
        return data

    def synthesize(self, text, voice, *, speed=1.0, **_):
        import numpy as np

        with wave.open(io.BytesIO(self.fetch(self.ssml(text, voice, speed))), 'rb') as wav:
            if wav.getframerate() != self.sample_rate or wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise RuntimeError('Azure TTS did not return 44.1 kHz mono 16-bit audio.')
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2')
        return pcm.astype(np.float32) / 32768, None
