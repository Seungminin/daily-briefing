# Windows 서버 이전·운영 가이드

이 문서는 사용자가 서버에서 직접 실행할 절차다. 이 Mac에서 Windows에 접속하지 않았으므로 서버 설치/스케줄 실행이 이미 성공한 것으로 취급하지 않는다.

## 1. 저장소와 실행 계정

항상 켜진 서버에서 운영할 Windows 계정으로 로그인한다. Git, Python3.11+, Node.js LTS, Codex CLI가 필요하다. 해당 계정으로 ChatGPT 로그인한다. 관리자/SYSTEM 계정의 다른 Codex 인증정보를 대신 사용하지 않는다.

```powershell
# 새 설치
Set-Location C:\
git clone https://github.com/Seungminin/daily-briefing.git C:\ai-daily-briefing
Set-Location C:\ai-daily-briefing
# 이미 clone했다면 위 clone 대신, 변경사항 확인 후:
# git status --short
# git pull --ff-only
.\scripts\windows\Setup.ps1
codex login --device-auth
codex login status
```

로컬 스크립트 실행 정책이 막히면 조직 정책을 확인하고 허용된 범위에서 CurrentUser RemoteSigned를 설정한다. 보안 정책을 전역 해제하지 않는다. 설치 스크립트는 venv/deps, npm ci, Chromium, bundled Pretendard 확인, .env ACL 및 스킬 설치·테스트까지만 실행하며 예약은 만들지 않는다.

## 2. 비밀정보와 기존 Excel

기존 Mac `.env`의 Slack 값은 안전한 별도 경로로 전달한다. 토큰을 채팅/Git/명령행에 붙여넣지 않는다. 서버에서 다음 파일을 로컬 편집한다.

```powershell
notepad .env
```

설정할 키:

```dotenv
SLACK_BOT_TOKEN=<로컬에서만 입력>
SLACK_NEWS_ID=<daily-news 실제 ID>
SLACK_PAPER_ID=<daily-paper 실제 ID>
SLACK_TEAM_ID=<선택: 실제 워크스페이스 ID>
BRIEFING_WORKBOOK_PATH=C:/Users/YOU/My Drive/daily-briefing/daily_briefing.xlsx
BRIEFING_CODEX_MODEL=<서버 계정에서 실제 exec 테스트에 성공한 모델>
```

Mac .env를 통째로 복사했다면 Mac 전용 BRIEFING_CHROME_PATH/BRIEFING_NODE_PATH는 비워서 Windows 기본 Chromium/PATH를 사용한다.

Google Drive for desktop을 로그인·설정하고 My Drive를 **미러링**한다. 위 경로는 예시이므로 탐색기에서 확인한 실제 파일 경로를 쓴다. 이미 업로드된 `My Drive/daily-briefing/daily_briefing.xlsx`가 완전히 내려온 뒤 사용한다. 기존 Excel을 새로 만들거나 Google Sheets로 변환하지 않는다. XLSX 수식 재계산은 열어 볼 때 Excel이 수행하며, 무인 누적 저장을 위해 Excel 앱을 켤 필요는 없다.

Drive 스트리밍 가상 드라이브는 Drive 앱/로그인 세션이 없으면 접근할 수 없다. 미러링 파일은 로컬 저장 가능하지만 Drive 프로세스가 멈추면 원격 반영은 대기한다. 동기화 자동 시작을 설정하고 잠금 상태·로그오프·재부팅 후의 요구 조건을 실제로 검증한다. 완전한 서비스 세션에서 Drive 자체가 실행되지 않는다면 본 구성은 로컬 누적만 가능하고 실시간 원격 동기화는 보장하지 않는다.

## 3. 운영 데이터 별도 이전

Mac에서 최신 상태를 아래 명령으로 묶는다. 서버 검증이 며칠 걸리면 전환 직전에 다시 export해야 한다.

```sh
python scripts/runtime_bundle.py export outputs/migration/runtime-FINAL.zip
```

zip에는 누적 data, SQLite 원장, outbox, 운영 로그, PNG 및 기존 Excel이 들어간다. .env·Codex 인증·Git·venv는 들어가지 않는다. 다른 기기에 공개 업로드하지 말고 안전한 저장매체 등으로 옮긴다. 서버에서:

```powershell
.\.venv\Scripts\python.exe scripts/runtime_bundle.py restore C:\secure-transfer\runtime-FINAL.zip
.\.venv\Scripts\python.exe -m briefing.doctor
.\.venv\Scripts\python.exe -m briefing bot-auth
```

복원 전 모든 파일의 manifest 체크섬과 기존 파일을 검증한다. 서버에 다른 원장/Excel이 있으면 덮어쓰지 않고 중단한다. 이미 다운로드된 Excel이 동일한 바이트면 허용한다. 데이터가 다르면 두 파일을 보존하고 병합/대조해야 하며 빈 파일로 초기화하지 않는다.

## 4. CLI와 파이프라인 실측

```powershell
.\.venv\Scripts\python.exe scripts/codex_smoke.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\scripts\windows\Run-Daily.ps1 -NoDelivery
# 첫 실행이 성공하고 결과의 기준일/관측시점/출처를 확인한 뒤:
.\scripts\windows\Run-Daily.ps1
.\.venv\Scripts\python.exe -m briefing status --date YYYY-MM-DD
```

NoDelivery는 실제 조사·Excel 누적·PNG 렌더까지 수행하고 Slack을 보내지 않는다. 그 뒤 일반 실행은 frozen JSON으로 재개하여 이미 저장한 자료를 추가하지 않고 봇 전송을 진행한다. 오늘 원장이 모두 sent면 둘 다 즉시 건너뛴다. 이 경우 다음 신규 날짜에 실제 전체 조사를 검증한다. 성공을 만들기 위해 sent를 ready로 바꾸지 않는다. 명시적인 전송 테스트가 필요하면 `python -m briefing bot-test --id SERVER-UNIQUE-KEY`를 한 번 사용한다.

Mac의 CLI 0.135.0은 ChatGPT 로그인은 확인됐으나 실제 exec가 model_access 오류를 반환했다. 캐시 목록에 있는 모델도 해당 클라이언트 호출에서 거절됐다. 서버에서 `codex update`(지원 버전에서) 또는 공식 설치 방법으로 CLI를 갱신하고 `codex`의 `/model`에서 선택한 뒤 위 smoke가 성공하는지 확인해야 한다. 성공 전 예약을 활성화하지 않는다. API 키로 우회하지 않는다. 실패 분류는 state/codex-smoke.json과 logs/runner.jsonl에 기록된다.

## 5. 매일 08:30 작업 하나 등록

현재 확인한 CLI에는 독립적인 반복 스케줄 명령이 없다. `codex exec`는 한 번 실행 후 종료하므로 OS 작업 스케줄러가 재호출한다. 서버의 시간대를 한국으로 설정한다(아래 명령은 관리자 PowerShell에서 한 번).

```powershell
Set-TimeZone -Id 'Korea Standard Time'
```

같은 운영 계정의 PowerShell에서:

```powershell
.\scripts\windows\Register-DailyTask.ps1
Get-ScheduledTask -TaskName AI-Daily-Briefing
```

기본은 Windows 계정 암호를 안전한 Credential 창에서 한 번 받아 Windows 작업 스케줄러에 저장하므로 로그오프 상태에서도 실행한다. 암호 없는 계정/조직 정책에서 허용하지 않으면 `-InteractiveSession`을 사용하되 Windows 로그인 세션을 유지해야 한다(화면 잠금은 가능). Drive 미러링 경로와 Codex 인증은 해당 실행 계정에서 접근돼야 한다. 기본 등록은 **비활성 상태**이며 기존 동일 이름을 갱신하므로 중복 작업을 만들지 않는다. 실행 중복 IgnoreNew + 커널 잠금, 놓친 실행 재개, 절전 해제 요청, 2시간 제한을 적용한다. 하드웨어 절전 해제 지원·인터넷·전원은 서버에서 확인한다.

## 6. 전환과 인수 기준

- 봇 명의 Research/시장 PNG/뉴스·분석이 두 채널의 올바른 위치에 있고 휴대폰 알림이 온다.
- PNG audit가1920×1080, 상단4/중단1/하단4, KPI56px, overflow/clipped0, 실제 숫자 일치다.
- 기존 Excel 원본 행·수식·Dashboard·18pt+ 및 날짜 목록이 보존되고 신규 날짜가 추가된다.
- 같은 날 재실행에서 원본 행·채널 메시지가 중복되지 않고 uncertain은 멈춘다.
- usage_limit/model_access, Drive 오프라인/잠금 실패가 로그에 남고 기존 데이터가 보호된다.
- 실제 작업 계정/세션에서 `Start-ScheduledTask` 결과, 로그 및 다음 실행 시각을 확인한다. 로그인 콘솔에서만 성공한 것으로 대체하지 않는다.

Windows 수동 테스트와 최종 운영 데이터 대조를 마친 뒤, Mac 예약 ID3을 Codex Automations 화면에서 비활성화한다(또는 이 채팅에 서버 검증 결과를 알려 전환을 요청한다). 그 후 **기존 Windows 작업 하나**를 활성화해 실제 스케줄러 경로를 시험한다.

```powershell
Enable-ScheduledTask -TaskName AI-Daily-Briefing
Start-ScheduledTask -TaskName AI-Daily-Briefing
Get-ScheduledTaskInfo -TaskName AI-Daily-Briefing | Format-List LastRunTime,LastTaskResult,NextRunTime
Get-Content .\state\last-run.json
```

LastTaskResult=0과 단계별 실제 결과를 함께 확인한다. 스케줄러 실행 실패면 Windows 작업을 즉시 비활성화한 뒤 오류를 고친다. 필요하면 Mac만 다시 활성화하며 두 writer를 병행하지 않는다. 전환 시 이미 발송된 날이라면 예약 경로의 중복 생략을 확인하고 다음 신규 날짜의 전체 실행까지 관찰한다. 원격 접속이 없는 현재 단계에서는 Mac 예약을 끄지 않는다.

## 공식 근거

- [Codex 비대화형 실행](https://learn.chatgpt.com/docs/non-interactive-mode)
- [ChatGPT 로그인과 API 인증 구분](https://learn.chatgpt.com/docs/auth)
- [지원 모델과 클라이언트별 제한](https://learn.chatgpt.com/docs/models)
- [Google Drive 미러링과 스트리밍](https://support.google.com/drive/answer/13401938?hl=en)
- [Google Drive 오프라인 접근 조건](https://support.google.com/drive/answer/16631477?hl=en-en)
- [Windows 작업 등록](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/register-scheduledtask)
- [중복 실행 정책](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasksettingsset)
