---
name: research-shorts-voice-sync
description: Verify measured Supertonic speech and caption cues for a 45–60 second Korean research film.
---

# 음성 · 자막 싱크

Creative Director의 `speech.text`는 대본과 자막에 사용합니다. 숫자·기호의 발음이 필요하면 `speech.spoken`에 같은 문장의 읽는 법을 씁니다. Supertonic M1으로 항목별 음성을 만든 뒤 앞뒤 무음을 정리합니다. 실제 음성 길이와 기획에 정한 `hold`로 자막 시각과 영상 길이를 계산합니다. 마지막 인사는 자연스러운 발화로 약 1~2초를 목표로 합니다.

`timing.json`은 구간과 자막의 실측 시작과 끝을 기록합니다. 같은 시각을 화면 동작과 `captions.vtt`에서 사용합니다. 속도 보정 범위로 완성 길이를 맞추기 어려우면 대본과 의도한 여백을 조정합니다.

최종 인코딩본의 음성 길이와 음량을 확인합니다. 인코딩된 음성을 합성 원본과 대조해 시간 지연을 검사하고, 대표 프레임의 자막은 측정한 타임라인과 맞춥니다.
