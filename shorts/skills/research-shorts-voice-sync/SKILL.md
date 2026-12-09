---
name: research-shorts-voice-sync
description: Verify measured Supertonic speech and caption cues for a 45–60 second Korean research film.
---

# 음성 · 자막 싱크

Creative Director의 `speech.text`는 화면에 표시합니다. 숫자·기호의 발음이 필요하면 `speech.spoken`에 같은 문장의 읽는 법을 씁니다. Supertonic 3 M3를 합성기에서 1.1배로 설정하고, 장면별 문단을 연속 발화로 생성합니다. 문단 앞뒤와 문장 사이의 긴 무음을 다듬은 뒤 자막 시각을 측정합니다. 마지막 인사는 자연스러운 발화로 약 1~2초를 목표로 합니다.

`timing.json`은 구간, 자막, 인식된 단어의 시작 시각을 기록합니다. 같은 타임라인에서 `captions.vtt`, 화면 동작 및 `soundEvents`를 계산합니다. 단어 시각을 인식하지 못하면 음성 파형으로 추정한 자막 시점을 사용합니다. 마무리 발화 뒤 화면 여백을 총 1초 이내로 두어 45초를 채울 수 있으면 렌더러가 이를 적용합니다. 그 범위를 벗어나면 대본이나 의도한 여백을 조정해 45–60초에 맞추고 합성 속도와 음높이를 유지합니다.

최종 인코딩본의 음성 길이와 음량을 확인합니다. 인코딩된 음성을 합성 원본과 대조해 시간 지연을 검사하고, 대표 프레임의 자막은 측정한 타임라인과 맞춥니다.
