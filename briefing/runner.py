"""One deterministic pipeline invocation; only editorial work invokes Codex."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from .common import ROOT, atomic_json, file_lock, load_env, now, project_lock, workbook_path
from . import notify


def redact(text):
    for key, value in os.environ.items():
        if value and any(word in key.upper() for word in ('TOKEN', 'SECRET', 'PASSWORD', 'WEBHOOK', 'API_KEY')):
            text = text.replace(value, '[REDACTED]')
    return re.sub(r'xox[baprs]-[\w-]+|https://hooks.slack.com/services/[^\s]+', '[REDACTED]', text)


def log(record):
    path = ROOT / 'logs/runner.jsonl'
    path.parent.mkdir(exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write(redact(json.dumps(record, ensure_ascii=False, default=str)) + '\n')


def codex_environment():
    # Do not give the AI Slack credentials or an API key. Codex auth is resolved
    # from its own local account store, not copied into our project/env bundle.
    allowed = {'PATH','HOME','USERPROFILE','APPDATA','LOCALAPPDATA','SYSTEMROOT','WINDIR',
               'TEMP','TMP','TMPDIR','COMSPEC','PATHEXT','CODEX_HOME','LANG','LC_ALL',
               'HTTP_PROXY','HTTPS_PROXY','NO_PROXY','SSL_CERT_FILE','NODE_EXTRA_CA_CERTS'}
    env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def codex_error(text):
    text = text.lower()
    if re.search(r'usage.limit|quota|limit.*reached|rate.limit|insufficient.*credit', text):
        return 'usage_limit'
    if re.search(r'model_not_found|model_not_in_accessible_catalog|model.*not supported', text):
        return 'model_access'
    if re.search(r'unauthorized|not logged in|token.*expired|authentication', text):
        return 'authentication'
    return 'codex_exec_failed'


def codex_command(folder, output, schema):
    cli = os.environ.get('BRIEFING_CODEX_PATH') or shutil.which('codex')
    if not cli:
        raise RuntimeError('Codex CLI not found on PATH')
    # npm's Windows shim is a .cmd; invoke the JS entry via node without cmd.exe
    # quoting or shell=True. Paths with spaces remain single argv elements.
    prefix = [cli]
    if os.name == 'nt' and Path(cli).suffix.lower() in ('.cmd', '.ps1'):
        entry = Path(cli).parent / 'node_modules/@openai/codex/bin/codex.js'
        node = shutil.which('node')
        if not entry.exists() or not node:
            raise RuntimeError('Set BRIEFING_CODEX_PATH to codex.exe or install npm @openai/codex with Node on PATH')
        prefix = [node, str(entry)]
    args = prefix + ['--search', '--disable', 'shell_tool', '-a', 'never', 'exec', '--ignore-user-config',
        '-c', 'forced_login_method="chatgpt"', '--sandbox', 'read-only', '--ephemeral',
        '--skip-git-repo-check', '--cd', str(folder), '--color', 'never',
        '--output-schema', str(schema), '--output-last-message', str(output), '-']
    from .common import config
    model = os.environ.get('BRIEFING_CODEX_MODEL') or config().get('codex_model', 'gpt-6.2-sol')
    args[len(prefix):len(prefix)] = ['-m', model]
    return args


def claude_environment():
    # Claude는 구독 로그인(사용자 프로필의 자격 증명)만 쓴다. API 키·Slack 토큰은 넘기지 않는다.
    env = codex_environment()
    for key in ('CLAUDE_CONFIG_DIR', 'USERNAME', 'HOMEDRIVE', 'HOMEPATH', 'PROGRAMDATA'):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def claude_command(schema):
    cli = os.environ.get('BRIEFING_CLAUDE_PATH') or shutil.which('claude')
    if not cli:
        raise RuntimeError('authentication: Claude CLI not found on PATH')
    document = {key: value for key, value in json.loads(schema.read_text(encoding='utf-8')).items() if key != '$schema'}
    args = [cli, '-p', '--output-format', 'json', '--json-schema', json.dumps(document, ensure_ascii=False),
            '--no-session-persistence', '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
            '--allowedTools', 'WebSearch WebFetch', '--disallowedTools', 'Bash Edit Write NotebookEdit Task']
    if model := os.environ.get('BRIEFING_CLAUDE_MODEL'):
        args += ['--model', model]
    return args


def claude_error(text, status=None):
    text = (text or '').lower()
    if status == 429 or re.search(r'usage limit|rate limit|limit reached|quota|overloaded', text):
        return 'usage_limit'
    if status in (401, 403) or re.search(r'auth|log ?in|credential|unauthori[sz]ed|expired', text):
        return 'authentication'
    return 'claude_exec_failed'


# validate.py가 실제로 검사하는 형식. Codex는 기존 프롬프트로 지켜 왔고, Claude에는 명시해 준다.
EDITORIAL_FORMATS = (
    '형식 규칙 (검증기가 그대로 검사한다): '
    'research[].published_date = YYYY-MM-DD. '
    'news[].published_at, korea_base_rate.observed_at, previous_observed_at = YYYY-MM-DD(날짜만 확인된 경우) '
    '또는 시간대 포함 ISO-8601 (예: 2026-12-14T08:00:00+09:00). '
    'calendar[].event_time = 반드시 시간대 포함 ISO-8601이며 브리핑 날짜(KST)여야 한다; 시각을 확인할 수 없으면 그 일정은 넣지 말고 collection_errors에 사유를 남긴다. '
    '날짜·시각 필드에는 값만 넣고 괄호 설명·메모를 붙이지 않는다.')


def claude_editorial(prompt, work, output, schema):
    prompt = prompt + '\n\n' + EDITORIAL_FORMATS
    try:
        result = subprocess.run(claude_command(schema), input=prompt, text=True, encoding='utf-8', errors='replace',
                                capture_output=True, env=claude_environment(), cwd=work, timeout=2100)
    except subprocess.TimeoutExpired:
        raise RuntimeError('timeout: claude exceeded 2100s') from None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError(claude_error(result.stderr) + ': exit ' + str(result.returncode)) from None
    if result.returncode or report.get('is_error') or report.get('subtype') != 'success':
        raise RuntimeError(claude_error(str(report.get('result', '')) + result.stderr,
                                        report.get('api_error_status')) + ': exit ' + str(result.returncode))
    if not isinstance(report.get('structured_output'), dict):
        raise RuntimeError('claude_exec_missing_editorial_output')
    atomic_json(output, report['structured_output'])
    return report['structured_output']


def engine_order():
    """기본 = 운영 (codex만). 연동 시 BRIEFING_ENGINE_ORDER=codex,claude."""
    order = [name.strip() for name in os.environ.get('BRIEFING_ENGINE_ORDER', 'codex').split(',')]
    return [name for name in order if name in ('codex', 'claude')] or ['codex']


def editorial(raw, history, work, check=None):
    """엔진 순서대로 편집 JSON을 만들고 check(=assemble·validate)까지 통과한 첫 결과를 쓴다.
    반환: (check 결과 또는 편집 JSON, 성공한 엔진)."""
    # Chart points are rendered by code; don't spend AI context on those arrays.
    compact = dict(raw, market=[{k:v for k,v in row.items() if k != 'history'} for row in raw['market']])
    source = {'market_collection': compact, 'previously_briefed': history}
    instructions = (ROOT / 'automation_prompt.txt').read_text(encoding='utf-8')
    # Work directory contains only non-secret briefing context; no project .env.
    work.mkdir(parents=True, exist_ok=True)
    output = work / 'editorial.json'
    provider_file = work / 'editorial.provider'
    check = check or (lambda ed: ed)
    if output.exists():
        provider = provider_file.read_text(encoding='utf-8').strip() if provider_file.exists() else 'codex'
        try:
            return check(json.loads(output.read_text(encoding='utf-8'))), provider
        except ValueError:
            output.unlink()  # 검증에 실패한 캐시는 버리고 다시 만든다.
    prompt = instructions + '\n\n현재 실행 입력(JSON):\n' + json.dumps(source, ensure_ascii=False)
    schema = ROOT / 'config/editorial.schema.json'
    failures = []
    for engine in engine_order():
        request = prompt
        for attempt in (1, 2):
            try:
                ed = (codex_editorial if engine == 'codex' else claude_editorial)(request, work, output, schema)
                result = check(ed)
            except (ValueError, TypeError, KeyError) as exc:
                # 형식 검증 실패: 같은 엔진에 오류를 알려 한 번만 고치게 한다 (수집·검색 결과는 같은 날 자료).
                if output.exists(): output.unlink()
                message = str(exc).split('\n')[0][:300]
                if attempt == 1:
                    request = (prompt + '\n\n이전 출력이 검증에 실패했습니다: ' + message +
                               '\n' + EDITORIAL_FORMATS + ' '
                               '같은 근거로 형식을 고친 JSON 전체를 다시 반환하세요.')
                    continue
                failures.append(f'{engine} validation {message[:200]}')
                break
            except (RuntimeError, OSError) as exc:
                if output.exists(): output.unlink()
                failures.append(engine + ' ' + str(exc).split('\n')[0][:200])
                break
            provider_file.write_text(engine, encoding='utf-8')
            return result, engine
    raise RuntimeError(' | '.join(failures))


def codex_editorial(prompt, work, output, schema):
    try:
        result = subprocess.run(codex_command(work, output, schema),
                            input=prompt, text=True, encoding='utf-8', errors='replace',
                            capture_output=True, env=codex_environment(), timeout=2100)
    except subprocess.TimeoutExpired:
        raise RuntimeError('timeout: codex exceeded 2100s') from None
    if result.returncode:
        reason = codex_error(result.stderr + result.stdout)
        # Keep no raw AI transcript/credentials in operational logs.
        if output.exists(): output.unlink()
        raise RuntimeError(reason + ': exit ' + str(result.returncode))
    if not output.exists():
        raise RuntimeError('codex_exec_missing_editorial_output')
    return json.loads(output.read_text(encoding='utf-8'))


def history_data():
    from openpyxl import load_workbook
    from .excel import table_rows
    path = workbook_path()
    if not path.exists():
        raise RuntimeError('Existing accumulated workbook must be migrated first')
    wb = load_workbook(path)
    return {name.lower(): [{k:r.get(k) for k in ('Title','Source URL','DOI','Record ID')}
                           for r in table_rows(wb, name) if name != 'News' or r.get('Record Type') == 'news'] for name in ('Research', 'News')}


def assemble(raw, ed, started):
    from .validate import validate
    payload = dict(raw, started_at=started)
    payload.update({key: ed[key] for key in ('research','news','calendar')})
    payload['collection_errors'] = list(raw.get('collection_errors', [])) + ed.get('collection_errors', [])
    bok = ed.get('korea_base_rate')
    if bok:
        if bok.get('indicator') != 'Korea Base Rate' or bok.get('unit') != '%':
            raise ValueError('Invalid Bank of Korea override')
        payload['market'] = [r for r in raw['market'] if r['indicator'] != 'Korea Base Rate'] + [bok]
        payload['collection_errors'] = [e for e in payload['collection_errors'] if e['indicator'] != 'Korea Base Rate']
    return validate(payload)


def publish_research(record, payload=None, *, snapshot=None):
    from .research_export import publish
    from .validate import validate
    try:
        if snapshot is not None:
            payload = validate(json.loads(snapshot.read_text(encoding='utf-8')))
        publish(payload, workbook_path())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        record.update(research_json='Failed', research_json_error=redact(str(exc)))
    else:
        record['research_json'] = 'Success'


def mark_done(record, day):
    """research_json/<날짜>.done.json — 당일 논문·뉴스 JSON이 확정됐다는 표시. 마지막에 원자적으로 쓴다."""
    if record.get('research_json') != 'Success':
        record['done_marker'] = 'Skipped: research JSON not published'
        return
    snapshot_provider = record.get('provider')
    if snapshot_provider is None:
        provider_file = ROOT / 'outputs/ai-work' / day / 'editorial.provider'
        snapshot_provider = provider_file.read_text(encoding='utf-8').strip() if provider_file.exists() else 'codex'
    try:
        atomic_json(workbook_path().parent / 'research_json' / f'{day}.done.json',
                    {'briefing_date': day, 'status': 'final', 'provider': snapshot_provider,
                     'run_id': record['run_id'], 'ended_at': now().isoformat()})
    except OSError as exc:
        record['done_marker'] = 'Failed: ' + redact(str(exc))
    else:
        record['done_marker'] = 'Success'


def run(deliver=False, existing_only=False):
    from .collect import collect_market
    from .validate import validate
    from .infographic import generate, model
    from .excel import ingest, update_delivery
    from .bot import send
    load_env()
    started = now().isoformat()
    day = now().date().isoformat()
    record = {'run_id': str(uuid.uuid4()), 'day':day, 'started_at':started,
              'collect':'Not run','briefing':'Not run','render':'Not run','excel':'Not run',
              'slack':'Disabled' if not deliver else 'Not run','cloud_sync':'Unverified',
              'manual_minutes':None,'review_minutes':None,'saved_minutes':None,'time_use':None}
    with file_lock(ROOT / 'state/runner.lock'):
        try:
            with project_lock():
                statuses = notify.status(day)
                snapshot = ROOT / 'data/briefings' / (day + '.json')
                if len(statuses) >= 2 and all(r['status']=='sent' for r in statuses):
                    if snapshot.is_file():
                        publish_research(record, snapshot=snapshot)
                        mark_done(record, day)
                    record['result'] = 'Already sent; no collection, AI or delivery repeated'
                    return record
                if snapshot.exists():
                    payload = validate(json.loads(snapshot.read_text(encoding='utf-8')))
                    record['collect'] = 'Archived snapshot'
                else:
                    if existing_only:
                        raise RuntimeError('No frozen snapshot for today; existing-only prevents AI collection')
                    # Verify the workbook is accessible before spending AI usage.
                    history = history_data()
                    record['collect'] = 'Running'
                    raw = collect_market(started)
                    record['collect'] = 'Success' if not raw.get('collection_errors') else 'Partial'
                    record['briefing'] = 'Running'
                    payload, provider = editorial(raw, history, ROOT / 'outputs/ai-work' / day,
                                                  check=lambda ed: assemble(raw, ed, started))
                    record['provider'] = provider
                    atomic_json(snapshot, payload)
                record['collected_count'] = sum(len(payload.get(k,[])) for k in ('research','market','news','calendar'))
                record['briefing'] = 'Success' if not payload.get('collection_errors') else 'Partial'
                folder = ROOT / 'outputs/infographics' / day
                audit = folder / 'audit.json'
                record['render'] = 'Running'
                if not (folder/'market.png').exists() or not audit.exists() or json.loads(audit.read_text(encoding='utf-8')).get('digest') != model(payload)['digest']:
                    generate(payload)
                record['render'] = 'Success'
                record['excel'] = 'Running'
                ingest_result = ingest(payload)
                record['excel'] = 'Success'
                record['added'] = ingest_result['added']
                publish_research(record, payload)
                # 쇼츠는 이 표시가 생긴 뒤에만 당일 자료를 쓴다 (자료 확정 시점. Slack 전송 성공 여부와 분리).
                mark_done(record, day)
                notify.prepare(payload)
                if deliver:
                    record['slack'] = 'Running'
                    for kind in ('research','market','news'):
                        items = {r['kind']: r for r in notify.status(day)}
                        if kind not in items: continue
                        if items[kind]['status'] in ('uncertain','inflight'):
                            raise RuntimeError('Delivery needs manual reconciliation: ' + kind)
                        outcome = send(day,kind)
                        if not outcome.get('sent') and outcome.get('status') != 'sent':
                            raise RuntimeError('Delivery not completed: ' + kind)
                    update_delivery(day, 'Success')
                    record['slack'] = 'Success'
                record['result'] = 'Success' if record['briefing']=='Success' else 'Partial: collection gaps retained'
                return record
        except Exception as exc:
            for phase in ('collect','briefing','render','excel','slack'):
                if record[phase] == 'Running': record[phase] = 'Failed'
            record.update(result='Failed', error_type=type(exc).__name__, error=redact(str(exc)))
            if record['slack'] == 'Not run': record['slack'] = 'Incomplete; inspect delivery ledger'
            raise
        finally:
            record['ended_at'] = now().isoformat()
            log(record)
            atomic_json(ROOT / 'state/last-run.json', record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deliver', action='store_true', help='Authorized actual Slack delivery')
    parser.add_argument('--existing-only', action='store_true', help='Never invoke AI or new collection')
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.deliver,args.existing_only), ensure_ascii=False, indent=2))
    except Exception as exc:
        print(redact(str(exc)), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
