---
name: research-shorts-voice-sync
description: 연구 쇼츠 대본으로 Supertonic 음성을 만들고 45~60초 길이, 말하기 속도, 자막 싱크를 맞춘다. hfshorts.py prepare 실행과 timing.json 검증 규칙. 대본 검사 통과 뒤 두 번째 단계.
---

# 음성 · 속도 · 자막 싱크

작업 위치는 저장소의 `shorts/` 디렉터리입니다. 명령은 모두 `shorts/`에서 실행합니다.

## 1. 고정 설정 (shorts.json, tts.py)
| 항목 | 값 | 이유 |
|---|---|---|
| TTS | Supertonic (`supertonic-3`, 로컬·무료) | 유료 API 사용 안 함 |
| 목소리 | M1 | 채널 기본값. 바꾸면 모든 영상의 톤이 달라짐 |
| 속도 / steps | 1.08 / 10 | 실측 약 6.3자/초 |
| 문장 사이 쉼 | 0.22초 | 문장마다 따로 합성해 이어 붙임 |
| 장면 끝 여백 | 0.25초 | 장면 전환 숨 고르기 |
| 목표 길이 `TARGET` | **45~60초** | `hfshorts.py`에서 확인 (테크 쇼츠는 40~50) |
| 자동 속도 조절 | 0.88~1.15배 | 목표를 벗어날 때만 `atempo` 적용 |

설정값은 영상마다 바꾸지 않습니다. 길이가 안 맞으면 **대본을 고칩니다**.

## 2. 실행
```bash
python3 hfshorts.py prepare episodes/<name>/script.json build/<name>
```
결과물:
- `build/<name>/assets/voice.wav`: 장면 음성을 이어 붙인 것
- `timing.json`: 장면별 시작·길이와 자막 시각(`captions[].start/end/local`)
- `shorts.srt`

음성 모델(약 390MB)은 HuggingFace에서 받습니다. 실행 환경에서 `huggingface.co`에 접속할 수 있어야 하고, 처음 한 번만 받습니다.
`--tts preview`는 음성 없이 길이만 추정하는 화면 확인용입니다. **preview 결과물은 검수 요청이나 업로드에 쓰지 않습니다.**

## 3. timing.json 검증 (렌더 전에 반드시)
| 확인 | 기준 | 벗어나면 |
|---|---|---|
| `total` | 45~60초 | 대본 글자 수 조정(1초 ≈ 6자) |
| `tempo` | 0.95~1.05 권장, 최대 0.88~1.15 | 0.95 미만이면 느리게 늘어진 것: 대본 줄이기. 1.05 초과면 빨라진 것: 대본 늘리기 |
| 장면 `duration` | 장면당 7초 이하 | 장면 나누기 |
| 자막 하나의 길이 | 0.6초 이상 | 짧은 절을 앞뒤 절과 합치기 |
| 마지막 출처 장면 | 2.5초 이상 | 자동 보정됨 |

```bash
python3 - <<'E'
import json; m = json.load(open("build/<name>/timing.json"))
print("total", m["total"], "tempo", m["tempo"])
for s in m["scenes"]:
    short = [c["text"] for c in s["captions"] if c["end"] - c["start"] < 0.6]
    print(s["id"], s["duration"], "짧은 자막:", short)
E
```

## 4. 싱크가 맞는 원리 (어긋날 때 볼 곳)
- 문장(`. ? !`) 경계는 합성 단위라서 자막이 정확히 바뀝니다.
- 문장 안의 쉼표 경계는 실제 음성의 무음 구간(-35dB, 0.08초 이상)에 맞춥니다. 무음을 못 찾으면 글자 수 비율로 추정합니다.
- 그래서 **자막 수 = 절 수**가 깨지면 글자 수 비율로 나누게 되어 어긋납니다. 이때는 대본 검사 스크립트로 다시 확인합니다.
- 화면 동작은 `CUES[i]`(i번째 자막이 나오는 장면 내 시각)에 맞춥니다. 시간을 직접 숫자로 박지 않습니다.

## 5. 다시 만들 때
- 대본을 고친 뒤 `prepare`를 다시 실행해도 `scenes/*.js`는 보존됩니다. 바뀐 시각은 `CUES`로 자동 반영됩니다.
- 같은 문장은 `.cache/tts`에 저장돼서 다시 합성하지 않습니다.
