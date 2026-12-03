"""One validated editorial snapshot supplies every visual and Slack summary."""
import hashlib,json,subprocess,math,datetime as dt,os,shutil
from pathlib import Path
from .common import ROOT,atomic_json,now
from .validate import validate

def model(payload):
    validate(payload)
    history_path=ROOT/'data/visual-history'/(payload['briefing_date']+'.json')
    overlay=json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else {}
    rows=[]
    for item in payload.get('market',[]):
        r=dict(item);v=r['value'];prev=r.get('previous_value')
        r['change']=None if prev is None else v-prev
        r['change_pct']=None if prev in (None,0) else (v/prev-1)*100
        r['change_bp']=None if prev is None or r['unit']!='%' else (v-prev)*100
        r['direction']='muted' if prev is None or v==prev else 'up' if v>prev else 'down'
        history=[]
        cutoff=dt.datetime.fromisoformat(payload['as_of'])
        for point in r.get('history') or overlay.get(r['indicator'],{}).get('history',[]):
            try:
                stamp=dt.datetime.fromisoformat(point['observed_at'])
                if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=cutoff.tzinfo)
                if stamp<=cutoff and isinstance(point.get('value'),(int,float)) and math.isfinite(point['value']):history.append(point)
            except (KeyError,ValueError,TypeError):continue
        r['history']=sorted({p['observed_at']:p for p in history}.values(),key=lambda p:p['observed_at'])
        rows.append(r)
    digest=hashlib.sha256(json.dumps({'payload':payload,'visual_history':[{ 'indicator':r['indicator'],'history':r['history']} for r in rows]},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'briefing_date':payload['briefing_date'],'as_of':payload['as_of'],'digest':digest,'market':rows,
            'drivers':[n for n in payload.get('news',[]) if n.get('record_type','news')=='news'][:3],
            'errors':payload.get('collection_errors',[])}

def generate(payload):
    data=model(payload);folder=ROOT/'outputs/infographics'/payload['briefing_date'];folder.mkdir(parents=True,exist_ok=True)
    atomic_json(folder/'input.json',data)
    node=os.environ.get('BRIEFING_NODE_PATH') or shutil.which('node')
    if not node: raise RuntimeError('Node.js is not available on PATH')
    result=subprocess.run([node,str(ROOT/'scripts/render_market.mjs'),str(folder/'input.json')],cwd=ROOT,text=True,capture_output=True,timeout=90)
    if result.returncode:
        atomic_json(folder/'status.json',{'status':'Failed','time':now().isoformat(),'error':'Render failed; use text fallback'})
        raise RuntimeError('Infographic rendering failed; use existing text briefing fallback')
    result=json.loads(result.stdout)
    atomic_json(folder/'status.json',{'status':'Success','time':now().isoformat(),'digest':data['digest'],'image':result['image']})
    return result
