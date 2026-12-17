"""One tiny real Claude call per account (subscription login only; never an API key).

python scripts/claude_smoke.py                  # every account in BRIEFING_ENGINE_ORDER
python scripts/claude_smoke.py claude-seungmin  # one account
"""
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from briefing.common import ROOT, atomic_json, load_env, now
from briefing.runner import ENGINES, claude_command, claude_environment, claude_error, engine_order

load_env()
work=ROOT/'outputs/cli-smoke';work.mkdir(parents=True,exist_ok=True)
schema=work/'schema.json'
atomic_json(schema,{'type':'object','additionalProperties':False,'properties':{'status':{'type':'string'}},'required':['status']})
names=sys.argv[1:] or engine_order()
if unknown:=[name for name in names if name not in ENGINES]:
    sys.exit('Unknown account: '+', '.join(unknown)+'. Choose from '+', '.join(ENGINES))
report={'time':now().isoformat(),'authentication':'Claude subscription login required','accounts':{}}
for engine in names:
    try:
        result=subprocess.run(claude_command(schema),input='Return JSON with status equal to ok. Do not call tools or read files.',text=True,encoding='utf-8',errors='replace',capture_output=True,env=claude_environment(engine),cwd=work,timeout=180)
        try:answer=json.loads(result.stdout)
        except ValueError:answer={}
        success=result.returncode==0 and (answer.get('structured_output') or {}).get('status')=='ok'
        entry={'success':success,'exit_code':result.returncode,'error_category':None if success else claude_error(str(answer.get('result',''))+result.stderr,answer.get('api_error_status'))}
    except subprocess.TimeoutExpired:
        entry={'success':False,'error_category':'timeout'}
    except RuntimeError as exc:
        entry={'success':False,'error_category':str(exc).split(':')[0],'detail':str(exc)}
    report['accounts'][engine]=entry
atomic_json(ROOT/'state/claude-smoke.json',report)
print(json.dumps(report,ensure_ascii=False,indent=2))
sys.exit(0 if all(entry['success'] for entry in report['accounts'].values()) else 1)
