# Daily Briefing UI v2 구현 및 검증

검증일: 2026-12-03, Asia/Seoul. 운영 데이터는 기존 13:36 KST 검증 스냅샷이며 새로운 08:30 시세를 재현한 자료가 아니다.

## 결과물

- Figma 원본: https://www.figma.com/design/OFx8LFiSbbIHuu81kGxXrE?node-id=3-171
- PNG: outputs/infographics/2026-12-03/market.png (780 × 11402px, 390px CSS 폭의 2배 해상도)
- 모바일 첫 화면: outputs/infographics/2026-12-03/mobile-preview.png
- 재사용 HTML: outputs/infographics/2026-12-03/market.html
- 수정 Excel: outputs/01a23a0a-2689-7a10-ba19-f89d7000587e/daily_briefing.xlsx
- 개선 전 백업: outputs/backups/pre-ui-daily_briefing.xlsx
- 변경 메시지 예시: outputs/infographics/2026-12-03/{research,market,news}-message-preview.txt
- 새 Skill: skills/market-infographic/SKILL.md (사용자 ~/.codex/skills에 연결됨)

실제 Slack 이미지: https://dailybriefing-hq.slack.com/files/U0CNVQC8N4D/F0CPW0EN7KJ/daily-market-2026-12-03-ui-v2.png

## 디자인 및 코드

390px 세로형을 선택했다. 가로형에서 7개 증시와 5개 환율 열을 한 화면에 넣으면 모바일 숫자가 작아지므로 세로 패널을 사용했다. Figma는 편집 가능한 Auto Layout, KPI Card/Market Row 컴포넌트, 색상 Variables로 구성했다. 초기 구조 감사는 TEXT 107개, INSTANCE 23개, FRAME 6개, 이미지 노드 0개였다. 이후 실제 증시 등락률 막대를 추가하고 하락 색상을 보정했다. 최종 구성 스크린샷을 확인했다.

Figma 서버에 Pretendard가 없어 Noto Sans KR을 사용했다. 실제 HTML/PNG와 Excel은 로컬 Pretendard를 사용한다. 원본의 레이아웃·컴포넌트·토큰을 구조화해 읽고 코드로 옮겼다. 설치된 figma-use SKILL.md가 get_design_context 사용을 금지하므로 해당 자동 코드 추출 도구는 실행하지 않았다. 이를 자동 Design-to-Code export 성공으로 보고하지 않는다. 원본과 코드 연결 정보는 design/README.md에 있다.

주요 코드:
- briefing/infographic.py: 동일 JSON의 숫자, 등락, bp, 시간 cutoff, 유효 과거 관측, digest.
- templates/market/style.css, render.js: 다크 터미널형 패널, KPI, 0% 중심 막대, 환율 정밀도, 미국 정책금리 범위, 사실/AI 해석 구분.
- scripts/render_market.mjs: Playwright PNG, 모바일 미리보기, 수치·폰트·넘침 감사.
- briefing/excel_ui.py: Pretendard 18pt+, 명시적 행 높이/열 너비, KPI, 선택 날짜 막대 및 축적 KOSPI 추이.
- briefing/presentation_schema.py: 기존 컬럼 위치를 보존하는 선택 필드 확장.
- briefing/slack_layout.py, notify.py: 세 메시지 구조, 이미지/텍스트 대체, 기존 sent 원장 보존, 스레드 연결 문맥.
- scripts/upload_slack_bytes.py: 플러그인이 반환한 임시 URL에 정확한 PNG 바이너리 전송.
- skills/slack-notification/SKILL.md, automation_prompt.txt: 실제 업로드 및 재개 절차.

## 실제 검증

- 단위/통합 테스트 12개 통과. 기존 DOI/URL 중복·시간/NaN 검증·실패 기록·직접 측정 0 보존·전송 불확실 차단 외에 수치 모델, 새 날짜의 서식/차트/목록 갱신, 기존 결합 메시지의 소급 중복 방지를 검사했다.
- Playwright 390×844 CSS viewport, deviceScaleFactor 2에서 실제 JSON으로 PNG 생성. Pretendard 로딩 성공, 가로 넘침 0, 텍스트 요소 넘침 0. 모바일 첫 화면을 직접 확인했다.
- 저장 JSON, Excel의 실제 시장 21개 원본 수치를 모두 비교해 일치를 확인했다. 이미지의 일반 지표 수치 감사도 같은 JSON과 일치한다. 미국 정책금리 두 값은 하나의 범위로 렌더링한다.
- 이번 스냅샷에는 실제 과거 history가 없어 Sparkline을 생략했다. 이후 수집기가 실제 일별 관측을 포함하도록 수정했다. 기존 원본을 가상의 과거 값으로 보완하지 않았다.
- 원본 Research/Market/News/Calendar 모든 기존 필드와 수식 문자열을 개선 전 백업과 비교해 보존을 확인했다. 신규 컬럼은 뒤에 추가했다. 원본 건수는 3/21/7/0이다.
- 전체 6개 시트의 콘텐츠 셀 최소 글꼴 18pt, 메인 제목 26pt Bold, 섹션 22pt Bold, 날짜 20pt, 기본 Normal Pretendard 18pt를 확인했다. 신규 날짜 테스트에도 동일 서식이 유지됐다.
- 실제 Excel에서 수정본을 열고 Pretendard, 날짜 선택 영역, 본문 줄바꿈, KPI 수치와 증시 막대 색상·축 라벨을 확인하고 재계산·저장했다. 초기 KPI 행 높이와 숨긴 데이터 차트 미표시, Excel 음수 막대 반전 색상 문제를 수정했다. 마지막 메타데이터 보정으로 범주 라벨을 왼쪽에 배치해 음수 막대와 분리했다.
- 검증용 두 날짜 파일에서 2026-12-03과 2026-12-02가 드롭다운에 표시됐다. 이전 날짜를 클릭한 뒤 저장된 실제 Excel 캐시는 연구 December 2, 국채 4.25, 해당 뉴스, 12월 2일 22:30 일정으로 변경됐다. 검증 자료는 운영 파일·Slack에 넣지 않았다.
- 최종 운영 Excel 캐시는 12월 3일, 실제 연구 제목, KPI 5508.9/7401.26/24689.012/1318.71을 보존한다. 수식 검사와 6개 시트 구조/오류 캐시 검사 통과.
- 스타일 검사: Pretendard/18pt/세로 Middle, 1023개 셀과 차트 검사 통과. 사용자가 요청한 20pt KPI/날짜는 일반 18pt 숫자 검사 예외로 두고 별도 사용자 타이포그래피 검사를 수행했다. 기존 스킬 기본값인 10/14pt를 강제하지 않았다.
- Slack Plugin의 업로드 URL 발급 → PNG 바이너리 POST HTTP 200 → complete_file_upload 성공. 실제 파일 링크를 얻었고 기존 daily-news 브리핑 스레드에서 UI 시험 설명을 읽어 확인했다. signed URL은 일시 환경변수로 전달했고 파일·Git에 저장하지 않았다.
- 기존 연구·시장 claim은 모두 send:false, status sent다. 당일 기존 브리핑을 재전송하거나 news를 소급 추가하지 않았다. 별도 UI 시험 식별자와 파일 receipt만 기록했다.
- 자동화 ID 3, ACTIVE, 매일 08:30 KST 유지. 등록된 자동화는 1개다. 새 출력 절차와 market-infographic 스킬을 기존 prompt에 연결했다.

## 운영 구조 및 설정

검증 JSON → 로컬 이미지 렌더 → 기존 ingest/Excel 누적 → research/market/news 각각 claim → Slack 이미지 및 메시지 → 실제 receipt ack.

Research는 daily-paper, 이미지와 뉴스는 daily-news다. 뉴스는 실제 시장 메시지의 timestamp를 확인해 스레드에 게시하며 스레드 timestamp를 확인하지 못했을 때만 같은 채널에 한 번 보낸다. 이 제한은 실행 결과에 표시한다. Plugin은 구조화된 Markdown을 지원하며 raw Block Kit 전송 인자는 제공하지 않는다.

매일 Figma를 호출하지 않는다. 로컬 자동화이므로 컴퓨터와 Codex가 실행 중이어야 한다. Chrome/Playwright 렌더가 sandbox에서 제한되면 승인된 실행 경로를 사용하며, 렌더 실패는 로그와 텍스트 대체로 처리한다. Excel은 저장 시 닫혀 있어야 한다.

현재 Plugin이 파일 업로드를 지원하므로 Slack Token/추가 API 권한 설정은 필요하지 않았다. 선택 환경변수 BRIEFING_CHROME_PATH는 다른 환경의 Chrome 경로, BRIEFING_UPLOAD_URL은 일회성 서명 URL이다. Webhook 경로는 기존 두 채널 환경변수만 유지한다. 직접 Web API로 전환할 경우 files:write 권한이 필요하다: https://docs.slack.dev/reference/methods/files.completeUploadExternal . 렌더는 Playwright full-page PNG를 사용한다: https://playwright.dev/docs/screenshots .

## 미검증 및 데이터 제한

- 참고 이미지가 첨부되지 않아 원본 참고 이미지와의 비교는 수행하지 못했다.
- 실제 스마트폰 Slack 앱에서의 읽기/푸시 수신은 확인하지 않았다. 390px 렌더 및 미리보기 검증만 완료했다.
- 새로운 연구 구조화 메시지와 뉴스 분리 형식은 로컬 생성·검증했으며 오늘 이미 보낸 브리핑을 중복 전송하지 않았다. 이미지·설명·스레드 업로드만 실제 Slack에서 시험했다. 신규 날짜의 전체 무인 실행은 다음 예약 실행 때 관측된다.
- 이번 실제 데이터에는 과거 관측 1일만 축적돼 Excel 추이 선은 생략했다. 다일자 테스트에서는 차트 생성과 날짜 수식/기존 행 보존을 검사했다. 실제 시장 역사로 생성된 새 Sparkline의 원격 수집·PNG 통합은 아직 관측하지 않았다.
- 공식 경제 일정 확인 부족은 기존 Partial 상태를 유지한다. 예상·이전·실제 값과 사용자 확인/절감 시간은 확인 전까지 비워 둔다.
- Webhook/직접 Token 업로드는 실제 시험하지 않았다. 응답 불명확 시 자동 재발송하지 않는 원장 규칙을 유지한다.
