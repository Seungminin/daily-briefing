# AI Daily Briefing

한국 시간 매일 08:30에 연구 동향과 금융시장 브리핑을 생성한다. Windows 작업 스케줄러가 Python runner를 실행하고, runner가 조사·해석에만 구독 로그인 기반 Claude CLI(`claude -p`)를 사용한다. 시세 수집, 검증, Excel 누적 저장, 1920×1080 PNG 생성과 Slack Bot API 전송은 코드가 처리한다. Slack·Excel·Figma 데스크톱 앱은 필요하지 않다.

현재 이전 단계에서는 기존 Mac 예약을 유지한다. Windows 실제 실행과 중복 방지 검증 후 Mac 예약을 정지하고 Windows 작업 하나를 활성화한다. **두 컴퓨터를 동시에 운영하지 않는다.** 서버 설치·전환 절차는 [Windows 가이드](docs/WINDOWS_DEPLOYMENT.md), 검증 상태는 [이전 테스트 보고서](docs/MIGRATION_TEST_REPORT.md)를 따른다.

## 실행 구조

| 모듈 | 역할 |
|---|---|
| `briefing/runner.py` | 실행 잠금, 단계별 로그, Claude 조사 호출(계정 간 대체), 중단 지점 재개 |
| `briefing/collect.py` | Yahoo Finance/FRED 시세·관측일·실제 history 수집 |
| `automation_prompt.txt`, `config/editorial.schema.json` | 조사 기준과 AI의 JSON 출력 스키마 |
| `briefing/validate.py` | 필수값·URL·날짜·숫자·중복 검증 |
| `briefing/storage.py` | 기존 파일 보호, 동시 편집 감지, 백업, 원자적 저장 |
| `briefing/excel.py`, `excel_ui.py` | 기존 Table·날짜 선택형 Dashboard·18pt 이상 디자인 |
| `briefing/infographic.py`, `templates/market/` | Figma 기반 고정 가로형 4/1/4 금융 터미널 PNG |
| `briefing/notify.py`, `bot.py` | 영속 outbox와 봇 메시지·이미지 전송 |
| `scripts/runtime_bundle.py` | 운영 데이터 체크섬 백업·이전 (인증정보 제외) |

Plugin 연결은 서버 실행의 전제 조건이 아니다. 연구·시장은 네이티브 웹 검색을 쓰고 Slack은 Bot API를 사용한다. Figma는 디자인 변경 시에만 필요하다. `skills/`의 5개 스킬은 저장소 내에 참고용으로 유지한다.

## 설치와 설정

Python 3.11+, Node.js LTS, Git, Claude Code CLI가 필요하다. Windows는 `scripts/windows/Setup.ps1`을 실행한다. macOS 수동 설치 예:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci --ignore-scripts
npx playwright install chromium
cp .env.example .env
chmod 600 .env
```

`.env`에 `SLACK_BOT_TOKEN`, `SLACK_PAPER_ID`(daily-paper), `SLACK_NEWS_ID`(daily-news)를 로컬에서 설정한다. 선택적인 `SLACK_TEAM_ID`는 워크스페이스 검증용이다. 봇은 해당 두 비공개 채널에 참여해야 하며 `chat:write`, `files:write` 권한을 사용한다. 기존 개인 계정 Plugin 전송은 사용하지 않는다.

`BRIEFING_WORKBOOK_PATH`는 **기존** Google Drive 동기화 Excel의 OS별 절대경로다. 예: `G:/My Drive/daily-briefing/daily_briefing.xlsx`. 서비스/로그오프 운영에서는 실제 디스크의 **미러링된 경로**를 권장한다. 스트리밍 드라이브는 Drive 앱이 없으면 이용할 수 없다. 빈 값은 `config.json`의 프로젝트 상대경로 `outputs/daily_briefing.xlsx`를 쓴다. 저장소에 초기 Excel은 포함되지 않으므로 기존 운영 파일을 먼저 이전한다.

Claude 계정은 둘을 쓴다. `claude-saewon`은 CLI 기본 로그인(`~/.claude`), `claude-seungmin`은 별도 폴더(`~/.claude-seungmin`)에 로그인한다. `BRIEFING_ENGINE_ORDER`의 순서대로 시도하고 앞 계정이 실패(사용량 한도·인증·시간 초과·검증 실패)하면 다음 계정으로 넘어간다. 폴더는 `BRIEFING_CLAUDE_DIR_SEUNGMIN`, `BRIEFING_CLAUDE_DIR_SAEWON`으로 바꿀 수 있다. `scripts/claude_smoke.py`가 계정별 실제 호출을 확인한다. `BRIEFING_CLAUDE_PATH`, `BRIEFING_CLAUDE_MODEL`, `BRIEFING_NODE_PATH`, `BRIEFING_CHROME_PATH`는 선택 사항이며 보통 PATH와 Playwright Chromium을 사용한다. Pretendard는 `assets/fonts/`에 포함돼 렌더링 때 로컬 로드된다.

```sh
claude auth login                                              # claude-saewon (기본 폴더)
CLAUDE_CONFIG_DIR="$HOME/.claude-seungmin" claude auth login   # claude-seungmin
python -m briefing.doctor
python scripts/claude_smoke.py
python -m briefing bot-auth
python -m briefing.runner                 # 조사·저장·렌더, Slack 발송 안 함
python -m briefing.runner --deliver       # 같은 스냅샷으로 봇 전송까지
python -m briefing status --date YYYY-MM-DD
```

가상환경 Python을 사용한다. Windows의 실제 명령은 가이드에 있다. runner는 API 키를 AI 프로세스에 넘기지 않고 계정별 구독 로그인만 쓴다. 사용량 소진·인증 실패를 로그에 구분하고 유료 API로 전환하지 않는다. 계정 정책/사용량 한도는 여전히 적용된다.

## 연구와 시장 기준

연구는 P2P/Marketplace Lending, 신용·위험·사기탐지, tabular/foundation models, 합성 데이터, GAN/VAE/diffusion, 불균형·증강, Transformer/Mamba/MoE/Multi-task, feature/representation learning, 시계열·변동성, decision-focused learning·포트폴리오·금융 AX를 중심으로 인접 방법론과 기업 사례까지 확장한다. 최근24시간→7일→최대30일, 관련성35/참신성25/최신성20/적용성20%로 최대3개를 고른다. 중복 후보나 부족한 자료를 억지로 채우지 않는다.

시장 지표는 KOSPI/KOSDAQ, S&P500/NASDAQ/Dow, Nikkei/Hang Seng, USD/KRW·USD/JPY·USD/CNY·EUR/USD, VIX·Dollar Index, WTI·Brent·Gold 선물, US Treasury2Y/10Y, 미국 정책금리 하단·상단, 한국 기준금리다. 값·이전값·관측일·출처·지연/휴장 상태를 보존한다. 금리는 % 수준 및 bp 변화로 처리한다. 한국 기준금리는 매일 한국은행 공식 자료를 확인한다. 주요뉴스3개, 시장 연결/국내 영향, 위험요인, 체크포인트, 금융 개념 및 공식 KST 당일 경제 일정을 제공한다. 사실과 AI 해석을 구분한다. 확인되지 않은 값은 오류/미확인으로 남긴다.

## JSON과 재실행

AI는 스키마에 맞는 research, news, calendar, korea_base_rate, collection_errors만 반환한다. 원래 시세 숫자를 덮어쓸 수 없다. runner는 코드로 수집한 market과 합쳐 검증한 뒤 `data/briefings/YYYY-MM-DD.json`을 일별 고정 스냅샷으로 보관한다. Excel/Slack/이미지는 모두 이를 사용한다. 이후 재실행은 AI 조사 없이 고정 스냅샷에서 재개한다.

완성 입력은 briefing_date(YYYY-MM-DD), as_of(시간대 포함 cutoff), started_at, research, market, news, calendar, collection_errors를 가진다. 상세 필드와 점수는 `config/editorial.schema.json`, 원래 시세 필드는 `briefing/collect.py`, 전체 검증은 `briefing/validate.py`를 참조한다. 추가 뉴스 record_type은 news/analysis/risk/checkpoint/concept다. 뉴스·발표가 cutoff 이후면 거절한다.

```sh
python -m briefing collect-market
python -m briefing history
python -m briefing render data/briefings/YYYY-MM-DD.json
python -m briefing ingest data/briefings/YYYY-MM-DD.json
python -m briefing bot-send --date YYYY-MM-DD --kind research
python -m briefing bot-send --date YYYY-MM-DD --kind market
python -m briefing bot-send --date YYYY-MM-DD --kind news
```

전송 원장의 ready→inflight→sent와 uncertain을 유지한다. sent는 재발송하지 않고 inflight/uncertain은 자동 재시도하지 않는다. 실제 API 성공의 파일ID/메시지 timestamp와 제공된 permalink를 보관한다. 응답이 불확실하면 Slack 채널 기록과 대조한 뒤 수동 ack로 조정한다. SQLite와 Slack 간 exactly-once 트랜잭션을 보장한다고 주장하지 않는다. 전송 상태 파일을 삭제하지 않는다.

Research→daily-paper. 시장 PNG+요약→daily-news. 뉴스·분석은 업로드 응답에 실제 parent timestamp가 있으면 스레드로, 없으면 같은 채널에 한 번 게시하며 threaded=false를 남긴다. 기존 결합 market가 이미 sent인 날짜에는 news를 소급 추가하지 않는다. 간단한 테스트는 `python -m briefing bot-test --id UNIQUE_KEY`, 전체 아침 형식은 `python -m briefing bot-preview --id UNIQUE_KEY --snapshot data/briefings/YYYY-MM-DD.json`을 사용하며 같은 키로 반복해도 성공한 메시지는 다시 보내지 않는다. 알림은 휴대폰 수신 확인과 API 게시 성공을 구분한다.

## Excel 보호와 Google Drive

Dashboard, Research, Market, News, Economic Calendar, Automation Log의 기존 구조·수식·표·차트·18pt 이상 Pretendard를 유지한다. D5는 실제 날짜 선택, 신규 날짜 저장 시 최신 기본 날짜/목록을 갱신한다. 원본 Table은 누적하고 날짜+지표, DOI/정규화 URL, 뉴스 식별자, 일정 식별자로 중복을 방지한다. Manual Minutes/Review Minutes/Time Use는 사용자 실측값만 입력하며 공란은 미측정이다.

기존 파일을 다시 디자인하거나 초기화하지 않는다. 원본은 최초 이전 시 바이트 그대로 복사한다. 지정 파일이 없으면 새 빈 파일을 만들지 않는다. Excel 임시 잠금, 실행 중복, 동시 변경과 인식 가능한 충돌 사본을 검사한다. 변경 전 SHA-256 백업을 프로젝트 outputs/backups에 저장하고 검증한 임시 xlsx를 원자적으로 교체한다. 다른 컴퓨터의 Drive 동기화와 로컬 잠금은 분산 트랜잭션이 아니므로 **서버 단일 writer**, 다른 기기에서는 읽기 전용을 지킨다. Excel에서 열고 편집한 상태로 자동화하지 않는다.

`state/workbook-sync.json`은 로컬 저장 성공과 cloud_sync=Unverified를 구분한다. Drive 오류/오프라인은 기존 파일·로컬 백업을 보호하고 runner 오류에 기록한다. Drive 앱이 종료돼 미러링 파일의 로컬 저장만 성공한 경우 원격 동기화 완료를 확인할 수 없다. 동기화 누락/정지는 Drive 앱 상태에서 확인해야 하며, 코드가 원격 성공을 추정하지 않는다.

## 시각화와 로그

Figma 디자인을 코드 템플릿으로 유지한다: 상단4카드, 중단1개3행 테이블, 하단4패널. 1920×1080 한 장, 타이틀42px/KPI56px/등락28px. 실제 시각별 history만 sparkline에 사용하며 원본이 부족하면 생략한다. `audit.json`에서 기하구조, 폰트, 잘림/넘침0, 숫자 바인딩을 검사한다. 렌더 실패는 완료로 숨기지 않고 전송 전에 중단한다. [디자인](design/README.md)을 참고한다.

`logs/runner.jsonl`, `state/last-run.json`에 실제 시작/종료·수집수·단계 상태·오류를 기록한다. 실측하지 않은 시간 절감 항목은 null이다. CLI는 최대35분, 작업 스케줄러는 최대2시간으로 제한한다. 강제 중단 이후 inflight는 원장을 확인한 뒤 재개한다. 같은 날 모든 기존 항목이 sent면 조사·저장·전송을 모두 생략한다.

```sh
python -m unittest discover -s tests -v
python scripts/runtime_bundle.py export outputs/migration/runtime.zip
# 서버에서 .env를 별도로 준비하고, 기존 Excel을 동기화한 후:
python scripts/runtime_bundle.py restore C:/secure-transfer/runtime.zip
```

이전 zip은 Git에 올리지 않으며 인증정보를 포함하지 않는다. SHA-256 manifest와 SQLite backup API를 사용하고 기존 서버 파일이 다른 경우 덮어쓰기를 거절한다. 로그·누적 데이터는 개인정보를 포함할 수 있으므로 안전한 로컬 전송으로만 이전한다. `.env`, 데이터, outbox/state/logs, 출력, 가상환경은 Git 추적에서 제외한다.
