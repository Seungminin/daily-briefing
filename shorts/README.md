# AI Research Shorts

Windows에서 Drive의 연구 결과를 읽어 논문별 세로 영상을 만들고 `#daily-shorts`에서 검수받는 서비스다. Python과 Node 의존성, 작업 스케줄러, SQLite와 미디어 캐시는 모두 Shorts 전용이다. 오전 8시 30분 KST부터 Excel 저장 후 생성되는 `research_json/YYYY-MM-DD.json`을 매분 확인한다. 당일 JSON의 첫 번째 논문 한 편만 제작한다. 첫 논문이 중복이면 그날 제작을 건너뛴다. 오전 9시까지 파일을 읽지 못하거나 당일 연구 목록이 비어 있으면 `#daily-shorts`에 하루 한 번 알린다. 서비스가 오전 9시 이후 시작되고 당일 결과가 아직 처리되지 않았다면 시작할 때 한 번 확인한다. Codex는 기획, 실렌더 검수 및 수정에만 호출하며 논문 ID는 날짜를 넘겨 중복 제거한다.

## Windows 설치와 샘플

저장소 루트에서 Python 3.12 이상의 설치본과 Node.js 22.19 이상을 사용한다. 아래 `py`는 설치한 Python의 전체 경로로 대체할 수 있다.

```powershell
py -3.12 -m venv shorts/.venv
.\shorts\.venv\Scripts\python.exe -m pip install -r shorts/requirements.txt
npm.cmd ci --prefix shorts/media --ignore-scripts
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File shorts/media/setup.ps1
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File shorts/windows/Install-Skills.ps1
Copy-Item shorts/.env.example shorts/.env
```

`shorts/.env`는 현재 Windows 운영 계정과 SYSTEM만 읽을 수 있게 파일 권한을 설정한다. `SHORTS_WORKBOOK`에는 기존 Drive의 Excel 절대 경로를 넣는다. 예약 실행에서 Codex나 Node가 PATH에 없다면 `SHORTS_CODEX_PATH`와 `SHORTS_NODE`에 실제 실행 파일의 절대 경로를 넣는다. Windows 운영 계정의 `codex login status`로 ChatGPT 로그인 상태를 확인한다. CLI에 사용자 설정을 로드하지 않고 ChatGPT 로그인 방식을 강제한다.

```powershell
Set-Location shorts
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m shorts_agent sample --day 2026-12-04 --index 1
```

`sample`은 검증된 연구 항목을 `runtime/sample`에 저장한다. 새 대본은 [대본](skills/research-shorts-script/SKILL.md), [음성·자막](skills/research-shorts-voice-sync/SKILL.md), [장면](skills/research-shorts-visuals/SKILL.md), [검수](skills/research-shorts-render-qa/SKILL.md) 지침을 사용한다. 문장별 Supertonic M1 음성에서 절 사이의 쉼을 찾아 자막 시각을 정한다. 논문의 흐름에 따라 6~8개 장면을 구성하고 출처 카드를 덧붙인다. 성능 그래프, 데이터 구성, Three.js 구조도를 HyperFrames에서 CPU 기반으로 렌더링한다. 실제 MP4의 1080×1920, H.264/AAC, 45–60초 및 음량을 검사한 뒤 검수 대상으로 등록한다. 음성 합성과 렌더러는 각각 단일 작업자로 실행하며 서비스는 Windows에서 낮은 우선순위를 사용한다. [렌더러 설치](media/setup.ps1)

[아트 디렉션](skills/shorts-art-direction/SKILL.md)은 논문의 구체적인 입력 사례를 골라 논문의 핵심 원리에 따라 움직이고 달라지는 모습을 설계한다. 각 장면의 배치, 배경, 자막 높이, 움직임과 전환을 개별적으로 정한다. 깊이와 층이 의미 있는 경우 Three.js를 쓰고 시간 경계와 수치 비교에는 HyperFrames의 SVG와 2D 모션을 활용한다. `visual-review.json`에는 장면별 근거와 소재가 기록된다. 독립 검수는 실제 MP4의 장면 첫·중간·마지막 프레임을 내레이션과 대조하고, 판정과 영상 해시를 `visual-qa.json`에 기록한다. 시각 검수에서 받은 수정 사항은 한 번 반영해 다시 렌더한다.

실사 이미지나 영상은 장면을 직접 설명하는 경우에 검색한다. Pixabay API를 쓰려면 Shorts의 `.env`에 `SHORTS_PIXABAY_API_KEY`를 설정한다. 검색 결과는 24시간 캐시한다. 태그로 관련 후보를 고른 뒤 실제 이미지와 영상 프레임을 읽고, 계획한 세로 크롭의 해상도, 노출, 대비와 디테일을 비교한다. 화면에 출처를 표시하고 다른 논문에 같은 소재를 쓰지 않는다. 적합한 소재가 없으면 원문에 근거한 시각화를 사용한다. [Pixabay API](https://pixabay.com/api/docs/) · [Pixabay 라이선스](https://pixabay.com/service/license-summary/)

## Slack 앱과 승인자 등록

1. [Slack API 앱 관리](https://api.slack.com/apps)에서 **Create New App → From a manifest**를 누르고 [slack-manifest.yaml](slack-manifest.yaml)을 적용한다. OAuth & Permissions에서 워크스페이스에 설치하고 Bot User OAuth Token을 `SHORTS_SLACK_BOT_TOKEN`에 넣는다.
2. Basic Information → App-Level Tokens에서 `connections:write` 권한의 앱 토큰을 만들고 `SHORTS_SLACK_APP_TOKEN`에 넣는다. Socket Mode 및 Interactivity가 활성인지 확인한다. [Slack Socket Mode](https://docs.slack.dev/tools/bolt-python/concepts/socket-mode/)
3. `#daily-shorts`를 만들고 봇을 초대한다. 채널의 **Copy channel ID** 값을 `SHORTS_SLACK_CHANNEL_ID`에 넣고, 검수할 사람의 **Copy member ID** 값을 쉼표로 구분해 `SHORTS_APPROVERS`에 넣는다. 필요하면 `SHORTS_SLACK_TEAM_ID`에 워크스페이스 ID도 설정한다.
4. 새 영상 검수와 수정 영상 재검수는 채널의 새 메시지로 게시하며 지정된 검수자를 멘션한다. 모바일 푸시 시점은 각 검수자의 [Slack 알림 설정](https://slack.com/help/articles/201355156-Configure-Your-Slack-notifications)을 따른다. 업로드 버튼은 현재 검수 메시지의 영상 ID, 버전 및 해시를 묶어 승인한다. 수정 요청을 제출하면 기존 버전의 승인과 거절을 막고, 기존 메시지의 버튼을 제거해 `수정 진행 중`을 표시한다. 새 MP4에는 새 검수 버튼이 붙는다. 제작 취소는 승인 전 영상과 Slack 미리보기를 지우고 논문 ID는 중복 방지를 위해 기록한다.

## GitHub와 YouTube 업로드 연결

1. 비공개 업로드 저장소를 `SHORTS_QUEUE_REPOSITORY=owner/repo`로 지정한다. 해당 저장소의 기본 브랜치에 [업로드 워크플로](deploy/research-shorts-upload.yml)를 `.github/workflows/research-shorts-upload.yml`로 배치한다. Python 실행에는 `shorts/shorts_agent/__init__.py`, `github_queue.py`, `youtube_upload.py`가 필요하다. 승인된 파일과 원장은 같은 저장소의 `video-queue` 브랜치에 기록된다.
2. 그 비공개 저장소만 선택한 Fine-grained PAT를 만들어 `Contents`와 `Actions`에 각각 **Read and write**를 설정한다. 서버의 `shorts/.env`에는 그 토큰을 `SHORTS_QUEUE_TOKEN`으로 넣는다. Actions는 실행 시 자동 발급되는 자체 `GITHUB_TOKEN`으로 승인 내역을 읽고, 같은 저장소에 업로드 영수증을 기록한다. [GitHub 워크플로 인증](https://docs.github.com/en/actions/tutorials/authenticate-with-github_token)
3. Google Cloud Console에서 YouTube Data API v3를 켠다. Google Auth Platform에서 동의 화면과 시청자 설정을 완료하고 YouTube 채널 계정을 허용한다. **Desktop app** OAuth 클라이언트를 만든 뒤 다운로드한 JSON을 `%LOCALAPPDATA%\AI-Research-Shorts\secrets\youtube-oauth-client.json`에 보관한다. [Google 데스크톱 OAuth](https://developers.google.com/identity/protocols/oauth2/native-app)
4. `shorts` 폴더에서 `.\.venv\Scripts\python.exe -m pip install google-auth-oauthlib==1.5.0`을 한 번 실행하고, `.\.venv\Scripts\python.exe -B -m shorts_agent.youtube_oauth`를 실행한다. 열린 브라우저에서 업로드할 YouTube 채널을 관리하는 계정으로 로그인하고 업로드 권한을 승인한다. 같은 비공개 폴더의 `youtube-upload.env`에 GitHub Secrets에 넣을 세 값이 저장된다. 외부 앱의 동의 화면이 Testing 상태면 YouTube 범위의 Refresh Token은 7일 후 만료된다. [Google OAuth 토큰 수명](https://developers.google.com/identity/protocols/oauth2#expiration)
5. 비공개 업로드 저장소의 **Settings → Secrets and variables → Actions**에서 Repository Secrets `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `SHORTS_SLACK_BOT_TOKEN`을 등록한다. Repository Variables에는 `SHORTS_SLACK_CHANNEL_ID`를 넣는다. `SHORTS_QUEUE_BRANCH`는 기본값 `video-queue`를 바꿀 때만 설정한다. 서버 `.env`에도 같은 브랜치명을 사용한다. [GitHub Actions Secrets](https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions)
6. 새 제작본과 수정본은 Slack의 **공개 업로드 승인**을 받은 뒤 YouTube에 공개한다. 비공개로 승인된 기존 버전은 해당 범위로 업로드한다. `workflow_dispatch` 작업은 비공개 큐에서 승인 범위, 최신 버전, MP4의 SHA-256을 다시 확인하고 YouTube에서 공개 상태가 일치할 때 완료 링크를 보낸다. 설명은 첫 줄의 `#논문한컷 #연구쇼츠 #Shorts`, 한 문장 요약, 논문·저자·소속·발표일·원문, 결과 3~4줄, 한계, AI 고지 두 줄, 주제 태그 최대 두 개 순이다. 큐의 `research-shorts/<video_id>/receipt.json`이 `uploading`에 남으면 YouTube Studio에서 업로드 여부를 먼저 대조한다. `uploaded`에서 재실행하면 Slack 알림만 처리한다. `notifying`에 남으면 Slack 채널 이력을 확인한다. [YouTube `videos.insert`](https://developers.google.com/youtube/v3/docs/videos/insert)

## 상시 실행과 점검

Slack과 GitHub 환경 준비 및 샘플 확인이 끝난 뒤 저장소 루트에서 실행한다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File shorts/windows/Register-ShortsTask.ps1 -Enable
```

`AI-Research-Shorts` 작업은 Windows 로그인 시 아침 JSON 확인과 Slack Socket Mode를 시작하고 한 인스턴스만 허용한다. Slack은 언제든 검수 요청을 받을 수 있도록 연결을 유지한다. 기존 Drive 가상 드라이브를 읽을 수 있도록 Windows 로그인과 Drive 앱 실행을 유지한다. `shorts/runtime/service.log`에 수집과 작업 상태가 남는다. 사람 검수 전의 영상은 대기한다. 승인 후 처리에 실패했을 때는 `shorts/runtime/state.sqlite3`의 작업 상태와 GitHub Actions 실행을 확인한다.

비공개 연동 시험에서는 첫 영상의 수정 요청과 재검수, 별도 영상의 제작 취소, 현재 버전 승인과 비공개 YouTube 등록, Slack 완료 링크의 순서로 확인한다. 같은 버튼을 반복해도 승인이나 YouTube 등록은 한 번만 진행된다.

## 사용한 외부 도구

- K-Dense의 `paper-lookup`, `scientific-critical-thinking`, `scientific-visualization`은 MIT 라이선스다. 논문 확인과 과학적 검토 지침을 Shorts 전용 위치에 고정 버전으로 설치한다. `paper-lookup`의 Python 스크립트는 3.11 이상이며, 시각화 예제의 Matplotlib 등 선택 의존성은 현재 렌더링 경로에 필요하지 않다. [공식 저장소](https://github.com/K-Dense-AI/scientific-agent-skills)
- HyperFrames와 `hyperframes-cli` Skill은 Apache 2.0 프로젝트에서 가져온다. Windows에서 로컬 Node, Chromium, FFmpeg를 사용한다. [HyperFrames 도움말](https://hyperframes.heygen.com/help)
- Three.js는 MIT 라이선스이고 Supertonic SDK는 Apache 2.0, Supertonic 3 모델은 OpenRAIL-M 조건을 따른다. FFmpeg는 Windows Gyan 빌드를 사용하며 해당 바이너리의 라이선스는 `ffmpeg -L`로 확인할 수 있다. [Three.js 라이선스](https://github.com/mrdoob/three.js/blob/dev/LICENSE) · [Supertonic 모델](https://huggingface.co/Supertone/supertonic-3) · [Gyan FFmpeg 빌드](https://www.gyan.dev/ffmpeg/builds/)
