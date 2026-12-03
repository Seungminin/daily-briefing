"""One tiny real ChatGPT-authenticated Codex call; never falls back to an API key."""
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from briefing.common import ROOT, atomic_json, load_env, now
from briefing.runner import codex_command, codex_environment, codex_error

load_env()
work=ROOT/'outputs/cli-smoke';work.mkdir(parents=True,exist_ok=True)
schema=work/'schema.json';output=work/'result.json'
if output.exists():output.unlink()
atomic_json(schema,{'type':'object','additionalProperties':False,'properties':{'status':{'type':'string'}},'required':['status']})
try:
    result=subprocess.run(codex_command(work,output,schema),input='Return JSON with status equal to ok. Do not call tools or read files.',text=True,encoding='utf-8',errors='replace',capture_output=True,env=codex_environment(),timeout=120)
    success=result.returncode==0 and output.exists() and json.loads(output.read_text(encoding='utf-8')).get('status')=='ok'
    report={'time':now().isoformat(),'success':success,'exit_code':result.returncode,'authentication':'ChatGPT required','error_category':None if success else codex_error(result.stdout+result.stderr)}
except subprocess.TimeoutExpired:
    success=False;report={'time':now().isoformat(),'success':False,'error_category':'timeout'}
atomic_json(ROOT/'state/codex-smoke.json',report)
print(json.dumps(report,ensure_ascii=False,indent=2))
sys.exit(0 if success else 1)
