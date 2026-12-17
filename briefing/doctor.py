"""Read-only deployment checks. No messages, uploads, or AI usage."""
import json
import os
import shutil
import subprocess
import sys
from .common import ROOT, config, load_env, workbook_path


def main():
    load_env()
    path = workbook_path()
    cli = os.environ.get('BRIEFING_CLAUDE_PATH') or shutil.which('claude')
    report = {'python':sys.version.split()[0], 'platform':sys.platform,
              'node':bool(shutil.which('node')), 'claude':bool(cli),
              'workbook_exists':path.is_file(), 'workbook_path':str(path),
              'drive_path_configured':bool(os.environ.get('BRIEFING_WORKBOOK_PATH')),
              'slack_env_set':{k:bool(os.environ.get(k)) for k in ('SLACK_BOT_TOKEN','SLACK_NEWS_ID','SLACK_PAPER_ID')},
              'ledger_exists':(ROOT/'state/deliveries.sqlite3').exists(),
              'fonts':all((ROOT/'assets/fonts'/p).is_file() for p in ('Pretendard-Regular.otf','Pretendard-Bold.otf'))}
    if cli:
        from .runner import claude_environment, engine_order
        # `claude auth status` only reads the stored login; it spends no usage.
        report['claude_accounts'] = {}
        for engine in engine_order():
            try:
                result = subprocess.run([cli,'auth','status'],capture_output=True,text=True,encoding='utf-8',errors='replace',env=claude_environment(engine),timeout=60)
                status = json.loads(result.stdout)
                report['claude_accounts'][engine] = {'logged_in':bool(status.get('loggedIn')),'email':status.get('email'),'subscription':status.get('subscriptionType')}
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
                report['claude_accounts'][engine] = {'logged_in':False,'error':str(exc)[:200]}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if all((report['node'],report['claude'],any(a['logged_in'] for a in report.get('claude_accounts',{}).values()),report['workbook_exists'],report['fonts'],all(report['slack_env_set'].values()))) else 1

if __name__ == '__main__': sys.exit(main())
