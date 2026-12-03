# Windows 이전 구현 및 검증 결과

기준일: 2026-12-03 Asia/Seoul. 실제 작업 환경은 macOS이며 Windows 접속은 사용자가 직접 진행한다.

| 단계 | 실제 결과 |
|---|---|
| Slack Bot API | 실제 auth.test에서 봇 identity 확인. daily-paper 메시지 및 daily-news PNG 업로드·뉴스 분석 게시 성공. 사용자 휴대폰 알림 수신 확인 |
| 전송 중복 방지 | 운영일의 기존 sent 2개 보존. 별도 테스트 키로 미리보기, 반복 키에서는 성공 항목 재발송 없음. 타임아웃/목적지 변경은 uncertain |
| Drive 최초 이전 | 기존 daily_briefing.xlsx를 My Drive/daily-briefing에 Excel MIME 그대로 업로드하고 메타데이터 재조회. 45,890bytes와 MD5가 원본과 동일. 원본 보존 |
| Drive 일별 연동 | OS별 BRIEFING_WORKBOOK_PATH, 기존 파일 누락/잠금/동시 변경 거절, 원자적 저장과 SHA-256 백업 구현·테스트. 서버 실제 경로 설정 및 원격 자동 동기화 검증은 남음 |
| 수집 | 기존 스냅샷 변경 없이 임시 폴더에서 실제 Yahoo/FRED 20개 관측 수집 성공. 한국 기준금리는 기존과 같이 AI의 BOK 공식 검증 필요 |
| PNG | 실제 보관 스냅샷으로1920×1080 렌더 성공. 상단4/중단1테이블3행/하단4, KPI56px, 제목42px/변화28px, 잘림·넘침·잘못된 그래프0, 숫자 바인딩 일치 |
| Excel | 최초 이전은 바이트 동일. 추가 날짜 누적·기존 자료 중복 방지·18pt+·수식/Table/차트/목록/사용자 측정값 유지 테스트 통과. 이번 이전에서 디자인 변경 없음 |
| 자동 테스트 | Python unittest25개 통과, compileall 및 git diff --check 통과. frozen snapshot→렌더 단계→Excel 누적→outbox→모의 봇 전송→같은 날짜 중복 생략 통합 테스트 포함 |
| 의존성 | 깨끗한 임시 폴더에서 잠금 파일 기반 npm ci 성공·audit0. macOS의 추가 Playwright Chromium 다운로드는 진행이 멈춰 중단. 실제 PNG는 기존 Chrome으로 검증. Windows Chromium 설치는 서버에서 검증 필요 |
| Codex CLI | 0.135.0, ChatGPT login status 성공. 실제 비대화형 호출은 기본/카탈로그 모델 모두 HTTP400 model_access로 실패. 오류를 분류·기록했고 API 키로 전환하지 않음. 서버에서 CLI/계정/모델 실제 smoke 성공 필요 |
| Windows 스케줄 | 설치·실행·매일08:30 등록 스크립트 구현. 동일 작업 이름 갱신, 기본 비활성, 중복 실행 IgnoreNew/커널 잠금/실행 제한. Windows 실행은 미검증 |
| Mac 예약 | 기존 ID3 조회, 비활성화하지 않음. Windows 인수 후 전환해야 함 |

## Git 및 운영 데이터

.env, 인증정보, 가상환경, 원본 누적 data, 출력 Excel/PNG, outbox/state/logs, 개인정보가 있는 과거 로컬 테스트 증거는 새 커밋에서 추적하지 않는다. 기존 저장소 첫 커밋에 있던 data와 로컬 보고서는 로컬에 유지하고 현재 Git 추적에서 제외했다. 이전 커밋의 기록을 재작성하지 않는다. 이 작업으로 인증정보가 Git에 추가되지 않는지 정확한 현재 비밀 값 및 토큰 패턴을 대조 검사한다.

운영 이전은 scripts/runtime_bundle.py의 SQLite backup API·SHA-256 manifest를 사용한다. zip은 로컬0600, .env/CLI 인증 제외, 다른 운영 데이터 덮어쓰기 거절. Mac 예약이 계속 실행될 수 있으므로 실제 전환 직전 최종 zip을 다시 만들어 날짜/원장/Excel을 대조한다.

## 남은 인수 항목

Windows Setup/Chromium, 해당 작업 계정의 실제 Codex exec 성공, Drive 미러링 경로 및 동기화, 신규 날짜의 전체 조사 실행, 실제 Task Scheduler 실행과 다음08:30 시각 확인은 서버에서 수행해야 한다. 현재 단계에서 Windows 무인 운영 완료로 보고하지 않는다. 상세 절차는 WINDOWS_DEPLOYMENT.md, CLI 인수 프롬프트는 SERVER_HANDOFF_PROMPT.txt를 따른다.
