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
    report = {'python':sys.version.split()[0], 'platform':sys.platform,
              'node':bool(shutil.which('node')), 'codex':bool(shutil.which('codex')),
              'workbook_exists':path.is_file(), 'workbook_path':str(path),
              'drive_path_configured':bool(os.environ.get('BRIEFING_WORKBOOK_PATH')),
              'slack_env_set':{k:bool(os.environ.get(k)) for k in ('SLACK_BOT_TOKEN','SLACK_NEWS_ID','SLACK_PAPER_ID')},
              'ledger_exists':(ROOT/'state/deliveries.sqlite3').exists(),
              'fonts':all((ROOT/'assets/fonts'/p).is_file() for p in ('Pretendard-Regular.otf','Pretendard-Bold.otf'))}
    if report['codex']:
        from .runner import codex_environment
        # Direct read-only login check does not spend Codex usage.
        result=subprocess.run([shutil.which('codex'),'login','status'],capture_output=True,text=True,encoding='utf-8',errors='replace',env=codex_environment()) if os.name != 'nt' else None
        report['chatgpt_login'] = bool(result and result.returncode == 0 and 'chatgpt' in (result.stdout+result.stderr).lower()) if result else 'Run codex login status under task account'
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if all((report['node'],report['codex'],report['workbook_exists'],report['fonts'],all(report['slack_env_set'].values()))) else 1

if __name__ == '__main__': sys.exit(main())
