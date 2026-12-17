"""제작 엔진 실행기: Claude CLI 계정 둘이 서로를 대체한다 (구조화 JSON 출력).

- 엔진 = Claude 계정. claude-saewon은 CLI 기본 로그인 폴더(~/.claude), claude-seungmin은 ~/.claude-seungmin을 쓴다.
  폴더는 SHORTS_CLAUDE_DIR_<계정>으로 바꿀 수 있다. 계정마다 CLAUDE_CONFIG_DIR만 달리 넘긴다.
- 엔진 순서: SHORTS_ENGINE_ORDER (기본 "claude-saewon", 이중 계정은 "claude-saewon,claude-seungmin").
  수정 요청은 이전 버전을 만든 계정을 먼저 쓴다.
- Claude는 구독 로그인으로만 실행한다: ANTHROPIC_API_KEY 등 API 키는 넘기지 않는다 (유료 API 전환 방지).
- Claude는 개인 설정·플러그인·MCP를 읽지 않고, 허용한 도구(웹 검색·읽기 / 이미지 읽기)만 쓴다.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ENGINES = ('claude-saewon', 'claude-seungmin')
DEFAULT_ENGINE = 'claude-saewon'
LEGACY_ENGINES = {'claude': 'claude-saewon'}  # 계정 분리 전 설정·engine.json
# Claude에 넘기지 않는 변수: API 키로 과금 경로가 바뀌는 것을 막는다.
CLAUDE_BLOCKED_ENV = {'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX'}


class EngineError(RuntimeError):
    """엔진 하나가 실패했다. kind로 원인을 구분한다 (usage_limit, authentication, timeout, no_output, ...)."""

    def __init__(self, engine, kind, message):
        super().__init__(f'{engine}: {message}')
        self.engine, self.kind = engine, kind


def engine_order(preferred=None):
    names = [name.strip() for name in os.environ.get('SHORTS_ENGINE_ORDER', DEFAULT_ENGINE).split(',')]
    order = [LEGACY_ENGINES.get(name, name) for name in names]
    order = list(dict.fromkeys(name for name in order if name in ENGINES)) or [DEFAULT_ENGINE]
    preferred = LEGACY_ENGINES.get(preferred, preferred)
    if preferred in ENGINES:
        order = [preferred, *[name for name in order if name != preferred]]
    return order


def account_dir(engine):
    """계정의 로그인 폴더. None이면 Claude CLI 기본 폴더(~/.claude)."""
    label = engine.split('-', 1)[1]
    configured = os.environ.get('SHORTS_CLAUDE_DIR_' + label.upper())
    if configured:
        return Path(configured).expanduser()
    return None if engine == DEFAULT_ENGINE else Path.home() / f'.claude-{label}'


def claude_prefix():
    cli = os.environ.get('SHORTS_CLAUDE_PATH') or shutil.which('claude.exe') or shutil.which('claude')
    if not cli:
        raise EngineError('claude', 'unavailable', 'Claude CLI is unavailable. Set SHORTS_CLAUDE_PATH.')
    path = Path(cli).expanduser().resolve()
    if os.name == 'nt' and path.suffix.lower() in {'.cmd', '.ps1'}:
        entry = path.parent / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'cli.js'
        node = shutil.which('node.exe')
        if node and entry.is_file():
            return [node, str(entry)]
    return [str(path)]


def claude_environment(engine=DEFAULT_ENGINE):
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in CLAUDE_BLOCKED_ENV and key.upper() != 'CLAUDE_CONFIG_DIR'}
    folder = account_dir(engine)
    if folder is not None:
        # 폴더가 없으면 CLI가 빈 폴더를 만들고 로그인 오류를 내므로 미리 구분해 알린다.
        if not folder.is_dir():
            raise EngineError(engine, 'authentication', f'not logged in ({folder} is missing)')
        env['CLAUDE_CONFIG_DIR'] = str(folder)
    return env


def cli_schema(schema):
    """Claude CLI의 검증기는 draft 2020-12 식별자($schema)를 거부한다. 구조는 그대로 두고 식별자만 뺀다."""
    return {key: value for key, value in schema.items() if key != '$schema'}


def claude_command(schema, *, tools, add_dirs=()):
    # stream-json: 실제 도구 호출을 세기 위해 (CLI의 usage.server_tool_use는 WebSearch/WebFetch를 0으로 보고한다).
    command = [*claude_prefix(), '-p', '--output-format', 'stream-json', '--verbose',
               '--json-schema', json.dumps(cli_schema(schema)),
               '--no-session-persistence', '--setting-sources', '', '--strict-mcp-config',
               '--disable-slash-commands', '--allowedTools', ' '.join(tools),
               '--disallowedTools', 'Bash Edit Write NotebookEdit Task']
    for directory in add_dirs:
        command.extend(('--add-dir', str(directory)))
    if model := os.environ.get('SHORTS_CLAUDE_MODEL'):
        command.extend(('--model', model))
    return command


def classify_claude(text, status=None):
    lowered = (text or '').lower()
    if status == 429 or re.search(r'usage limit|rate limit|limit reached|quota|too many requests|overloaded', lowered):
        return 'usage_limit'
    if status in (401, 403) or re.search(r'auth|log ?in|credential|unauthori[sz]ed|forbidden|expired', lowered):
        return 'authentication'
    return 'failed'


def parse_stream(stdout):
    """stream-json 출력에서 최종 result 레코드와 도구별 호출 수를 꺼낸다."""
    report, used = None, {}
    for line in (stdout or '').splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get('type') == 'result':
            report = event
        elif event.get('type') == 'assistant':
            for block in (event.get('message') or {}).get('content') or []:
                if isinstance(block, dict) and block.get('type') in ('tool_use', 'server_tool_use'):
                    name = {'web_search': 'WebSearch', 'web_fetch': 'WebFetch'}.get(block.get('name'), block.get('name'))
                    used[name] = used.get(name, 0) + 1
    return report, used


def run_claude(prompt, schema, workspace, *, timeout, tools=('WebSearch', 'WebFetch'), require_search=False,
               add_dirs=(), engine=DEFAULT_ENGINE):
    """engine 계정의 claude -p 로 schema에 맞는 JSON 하나를 받는다. 실패는 EngineError로 분류해 올린다."""
    try:
        result = subprocess.run(claude_command(schema, tools=tools, add_dirs=add_dirs), input=prompt,
                                capture_output=True, text=True, encoding='utf-8', errors='replace',
                                cwd=workspace, env=claude_environment(engine), timeout=timeout,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as exc:
        raise EngineError(engine, 'timeout', f'timed out after {timeout:.0f}s') from exc
    except OSError as exc:
        raise EngineError(engine, 'unavailable', f'could not launch ({exc.__class__.__name__})') from exc
    report, used = parse_stream(result.stdout)
    if not isinstance(report, dict):
        kind = classify_claude(result.stderr + result.stdout)
        raise EngineError(engine, kind, f'exit {result.returncode}, unreadable output')
    if result.returncode or report.get('is_error') or report.get('subtype') != 'success':
        kind = classify_claude(str(report.get('result', '')) + result.stderr, report.get('api_error_status'))
        raise EngineError(engine, kind, f"exit {result.returncode}, {report.get('subtype')}")
    output = report.get('structured_output')
    if not isinstance(output, dict):
        raise EngineError(engine, 'no_output', 'no structured output')
    searched = used.get('WebSearch', 0) + used.get('WebFetch', 0)
    if require_search and not searched:
        raise EngineError(engine, 'no_search', 'did not search or fetch the primary paper')
    return output, {'engine': engine, 'searches': searched, 'tools': used, 'cost_usd': report.get('total_cost_usd'),
                    'duration_ms': report.get('duration_ms')}


def record_engine(directory, **fields):
    """v<n>/engine.json: 어떤 엔진이 대본·시각 검수를 맡았는지 (검수 카드·수정 요청에서 읽는다)."""
    path = Path(directory) / 'engine.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    data.update({key: value for key, value in fields.items() if value is not None})
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)
    return data


def read_engine(directory, field='story'):
    try:
        value = json.loads((Path(directory) / 'engine.json').read_text(encoding='utf-8')).get(field)
    except (OSError, ValueError, AttributeError):
        return None
    value = LEGACY_ENGINES.get(value, value)
    return value if value in ENGINES else None
