# AI Daily Briefing

매일 08:30 Asia/Seoul에 **기존 Codex 자동화 ID 3 하나**가 실행한다. 연구·기술 동향은 비공개 `#daily-paper`, 시장·금융 뉴스는 비공개 `#daily-news`로 보낸다. 새 스케줄은 만들지 않는다.

## 구성

- `briefing/collect.py`: Yahoo Finance 시세, FRED 국채·정책금리 수집. 실패한 값은 만들지 않는다.
- `skills/research-briefing`, `skills/market-briefing`: Codex가 웹 원문을 열어 연구·뉴스·일정·한국 기준금리를 확인하고 분석한다.
- `briefing/validate.py`: 필수 필드, URL, 날짜, 관측 cutoff, 중복과 유한 숫자를 검증한다.
- `briefing/excel.py`: openpyxl 누적 원본 Table과 날짜 선택 Dashboard. 원자적 파일 교체 및 쓰기 잠금.
- `briefing/notify.py`: Slack 메시지와 SQLite 전송 원장. 플러그인 우선, 환경변수 Webhook 대체.
- `skills/excel-reporting`, `skills/slack-notification`: 저장·전송·복구 절차.

Codex가 조사·해석을 담당하므로 별도 OpenAI API 키는 필요 없다. 수집기는 새 스케줄이나 백그라운드 프로세스를 설치하지 않는다. 로컬 자동화가 실행될 때 컴퓨터와 Codex 앱이 실행 중이어야 한다.

## 실행

프로젝트 디렉터리에서 Python 3.10+와 `requirements.txt`를 사용한다. 현재 확인된 Python은 아래 경로이며 openpyxl이 포함돼 있다.

```sh
/Users/seungmin/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -m briefing history
/Users/seungmin/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -m briefing collect-market
/Users/seungmin/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -m briefing ingest data/YYYY-MM-DD-verified.json
/Users/seungmin/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 -m briefing status --date YYYY-MM-DD
```

수집 JSON은 `data/raw/`에 저장된다. Codex는 원문을 확인한 연구·뉴스·일정과 한국 기준금리를 합쳐 `data/YYYY-MM-DD-verified.json`을 만든다. `scripts/prepare_initial.py`는 2026-12-03 최초 검증 자료 조립용이며 매일 실행하지 않는다.

## 입력 JSON

최상위: `briefing_date`(YYYY-MM-DD KST), `as_of`(시간대 포함 실제 cutoff), `started_at`(실제 시작), `research`, `market`, `news`, `calendar`, `collection_errors`.

- Research: `field`, `title`, `summary`, `difference`, `relevance`, `idea`, `source_url`, `github_url`(확인됐을 때), `published_date`, `institution`, `type`, `doi`(있을 때), `scores`.
- scores: `relevance`, `novelty`, `recency`, `applicability`, 각 0–100. 가중치는 35/25/20/20%. 실제 논문의 우열 측정값이 아닌 선정 판단이다.
- Market: `indicator`, `value`, `previous_value`, `unit`, `observed_at`, `previous_observed_at`, `source`, `source_url`, `instrument`, `status`. 날짜만 공개된 관측은 YYYY-MM-DD로 보존한다. 시각이 있으면 ISO 8601 시간대를 명시한다. 금리는 퍼센트 수준(예: 3.25), 상대 등락률은 Excel에서 계산한다.
- News: `field`, `title`, `summary`(사실), `market_impact`, `ai_analysis`(해석), `source_url`, `published_at`(날짜 또는 시간대 포함 시각), `institution`, `record_type`.
- record_type: `news`(뉴스 3건), `analysis`(시장 연결과 국내 영향), `risk`, `checkpoint`, `concept`.
- Calendar: `event_time`(시간대 포함), `region`, `event`, `importance`, `source_url`, `status`. KST 날짜가 Briefing Date와 같은 이벤트만 저장한다.
- collection_errors: `{ "indicator": "대상", "error": "확인되지 않은 이유" }` 목록. 미확인을 0이나 성공으로 바꾸지 않는다.

실제 최초 입력은 `data/2026-12-03-verified.json`에서 볼 수 있다. 연구는 24시간 우선, 7일→최대 30일로 확장하고 선정 수를 억지로 채우지 않는다. 뉴스는 확인된 최신 자료를 우선한다.

## Excel 사용

출력은 `config.json`의 workbook 경로에 있는 `daily_briefing.xlsx`다. 첫 화면은 Dashboard이며 **D5의 날짜 목록**으로 조회한다. 새 브리핑 저장 시 기본 날짜를 최신으로 재설정하고, 선택 가능한 실제 날짜 목록도 갱신한다.

Dashboard는 Research / Market / News / Calendar / Automation Log의 Excel Table을 FILTER·INDEX·XLOOKUP 수식으로 조회한다. AA6의 SORT·UNIQUE 날짜 계산과 별도로, Data Validation은 저장 시 갱신하는 실제 날짜 범위를 참조해 Excel의 잘못된 spill 이름 복구 문제를 피한다. 동적 배열 함수를 지원하는 Excel 환경이 필요하다. 원본 시트는 필터와 헤더 고정을 제공한다. 링크는 원본의 네이티브 하이퍼링크 및 선택 날짜에 맞는 Dashboard HYPERLINK다.

기존 원본 행은 덮어쓰지 않는다. 같은 날짜 재실행 시 시장 지표별 첫 검증 스냅샷과 이미 저장한 연구·뉴스를 유지한다. 연구는 DOI/정규화 URL, 뉴스는 URL과 발표일 또는 뉴스 식별자로 중복을 막는다. 같은 공식 URL에서 새 발표가 나오는 경우도 보존한다. 시장은 날짜+지표, 일정은 날짜+시각+지역+이벤트로 식별한다. 매 시도는 Automation Log에 별도 기록한다. 데이터 정정은 별도 승인된 버전 정정으로 처리하며 전송 원장을 지워서 재발송하지 않는다.

**Excel 파일을 닫은 뒤 자동화를 실행한다.** 사용 중인 파일은 쓰지 않으며 기존 파일을 보존하고 실패를 기록한다. 사용자 편집용 노란 셀은 Automation Log의 Manual Minutes, Review Minutes, Time Use다. 직접 측정한 값만 입력한다. 0분은 유효한 측정값이며 빈칸은 미측정이다. Saved Minutes는 두 분 단위 값이 있을 때만 계산한다.

원유·금은 공급자가 제공하는 근월물 선물이며 현물로 표시하지 않는다. 금리 데이터의 관측일은 발표일과 다를 수 있다. 한국 기준금리 변화는 이전 금리 변경 결정 대비다. 일자만 제공되는 FRED 관측에 가상의 발표 시각을 붙이지 않는다. 과거 cutoff 재실행은 당시 보관한 스냅샷을 사용해야 하며, 최신 수정된 FRED 자료로 과거 시점 가용성을 주장하지 않는다.

## Slack 전송과 재실행

`ingest`는 두 개의 모바일용 요약을 `outbox/`와 SQLite 원장에 준비한다. 다음 절차를 Codex가 수행한다.

```sh
python -m briefing claim --date YYYY-MM-DD --kind research
# send:true일 때만 반환된 channel_id와 message를 Slack Plugin으로 전송
python -m briefing ack --date YYYY-MM-DD --kind research --receipt '실제 Slack 메시지 URL'
python -m briefing claim --date YYYY-MM-DD --kind market
# 두 번째 전송의 실제 응답 확인
python -m briefing ack --date YYYY-MM-DD --kind market --receipt '실제 Slack 메시지 URL'
```

날짜/유형별 `ready → inflight → sent` 상태를 사용한다. 성공한 메시지는 다시 보내지 않는다. 전송 도중 중단되면 `uncertain`으로 기록하고 채널에서 `DB-YYYY-MM-DD-research` / `DB-YYYY-MM-DD-market`을 확인한다. 이미 있으면 실제 permalink로 ack한다. 없다고 단정할 수 없는 상황에서 자동 재전송하지 않는다. SQLite와 Slack은 하나의 트랜잭션이 아니므로 응답 불명확 시 exactly-once를 보장한다고 주장하지 않는다.

플러그인을 사용할 수 없을 때만 `.env.example`의 두 Webhook 환경변수를 사용한다. 각 Webhook은 실제 대상 채널로 연결돼 있어야 한다. 실제 비밀 값은 코드·Git·채팅·로그에 넣지 않는다. `python -m briefing webhook --date ... --kind ...`도 같은 원장을 사용한다.

## 검증 및 로그

```sh
python -m unittest discover -s tests -v
```

단위 테스트는 임시 디렉터리의 명시적 검증용 자료만 사용한다. 실제 출력에 검증용 데이터를 넣지 않는다. 테스트 범위는 미래·오래된 자료/NaN 거절, DOI·URL 정규화, 날짜를 넘는 중복 방지, 시도별 실행 로그, 측정값 보존과 유효한 0, Excel Table·필터·링크·bp 수식, 전송 예약·성공·응답 불확실 시 재발송 방지다. Excel 저장 파일의 수식·스타일 검사 및 실제 Excel 테스트 결과는 `TEST_REPORT.md`에 기록한다.

실행 오류는 `logs/errors.jsonl`, 전송 상태는 `state/deliveries.sqlite3`, 보관된 일별 JSON은 `data/briefings/`에 있다. 이 파일들을 삭제하면 실행/중복 이력을 잃는다. 현재 실행은 공식 일정 확인이 부족한 항목을 누락 사유와 함께 남기는 부분 성공일 수 있다.

## UI v2 — 금융시장 이미지와 18pt Excel

채널은 사용자 재확인에 따라 기존 두 개를 유지한다. 새 날짜는 Research / 시장 PNG와 3줄 요약 / 뉴스·분석 3개 메시지를 준비하며 뉴스는 시장 메시지 스레드에 게시한다. 기존 날짜에 이미 보낸 결합 메시지는 소급 분리하거나 재전송하지 않는다. Slack 플러그인이 이미지 업로드를 지원하므로 별도 Token은 필요하지 않다.

검증 JSON → `python -m briefing render <JSON>` → `python -m briefing ingest <JSON>` → 종류별 claim → Plugin 업로드/메시지 → ack 순서다. 렌더 오류면 기록 후 ingest와 텍스트 대체를 진행한다. Figma는 초기 디자인/수정에만 쓰고 일별 실행에서는 호출하지 않는다. 새로운 스킬은 `skills/market-infographic/SKILL.md`다.

Figma 원본, 컴포넌트/프레임 식별자, 폰트 대체 사유와 코드 전환 방식은 `design/README.md`에 있다. 코드 템플릿은 `templates/market/`, 렌더러는 `scripts/render_market.mjs`, Python 단일 원본 모델은 `briefing/infographic.py`다. 렌더 산출물/수치 감사는 `outputs/infographics/YYYY-MM-DD/`에 저장한다. 실제 과거 history가 2개 미만이면 sparkline을 생성하지 않는다.

Excel은 전체 콘텐츠 18pt 이상 Pretendard, 메인 제목 26pt, 섹션 22pt, 날짜 선택 20pt다. Dashboard 기존 조회 수식과 원본 위치를 유지하고 우측 K3부터 KPI/차트를 추가했다. 상단 시장 KPI 링크나 이름 상자의 K3로 이동할 수 있다. 축적 관측 날짜가 2개 이상이면 KOSPI 추이 차트를 생성한다. 기간은 선택 날짜까지다. 없는 과거 관측을 만들어 채우지 않는다.

Market의 분류, News의 시장 요인·체크포인트, Calendar의 이전/예상/실제/시장 영향, Automation Log의 수집·연구·시장·이미지 단계 상태는 기존 컬럼 뒤에 추가된다. 이전 데이터의 미확인 값은 공란이다. `outputs/backups/pre-ui-daily_briefing.xlsx`는 개선 전 백업이다. 이전 10pt 스타일 검증 결과는 과거 버전의 기록이며 UI v2 결과는 `UI_TEST_REPORT.md`를 따른다.

추가 환경변수는 선택 사항이다. `BRIEFING_CHROME_PATH`는 다른 환경의 Chrome 경로, `BRIEFING_UPLOAD_URL`은 Plugin이 반환한 일회성 signed URL 전달용이다. 비밀 Token을 생성·저장하지 않는다. Webhook은 기존 두 환경변수를 유지하며 이미지 대신 텍스트로 대체한다. 설치된 Playwright와 Chrome 외에 유료 서비스나 CDN은 없다.


## 고정 가로형 출력 (최신 사용자 지시)

금융시장 이미지는 참고 이미지의 상단4카드 / 중단1테이블(3행) / 하단4패널 구성을 따른 **1920×1080 PNG 한 장**이다. 기존 세로형은 사용하지 않는다. 제목42px, KPI56px, 변화28px이며 데이터가 많아도 폰트를 줄이거나 패널을 쌓지 않는다. Figma 원본은 design/README.md, 실제 템플릿은 templates/market/render.js와 style.css다. 스케줄과 두 Slack 채널, Excel 누적 구조는 유지한다. 매일 데이터와 실제 과거 그래프 점만 바뀌며 패널 위치는 고정이다.
