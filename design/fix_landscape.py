import json
from pathlib import Path
m=json.loads(Path('design/landscape-model.json').read_text());out={}
for r in m['market']:
 n=r['indicator'];d=4 if n in ['USD/CNY','EUR/USD'] else 3 if n=='USD/JPY' else 2
 f=lambda v,d=2:f'{v:,.{d}f}'
 hist=r['history'];svg=''
 if len(hist)>1:
  low=min(p['value'] for p in hist);span=max(p['value'] for p in hist)-low
  points=' '.join(f'{i*400/(len(hist)-1):.2f},{30-((p["value"]-low)/span if span else .5)*28:.2f}' for i,p in enumerate(hist))
  color='#FF6B7A' if r['direction']=='down' else '#3DDC97'
  svg=f'<svg width="400" height="32" viewBox="0 0 400 32" xmlns="http://www.w3.org/2000/svg"><polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/></svg>'
 out[n]={'value':f(r['value'],d)+('%' if r['unit']=='%' else ''),'pct':f'{r["change_pct"]:+.2f}%' if r['change_pct'] is not None else 'N/A','bp':f'{r["change_bp"]:+.0f}bp' if r['change_bp'] is not None else 'N/A','change':f'{"↓" if r["direction"]=="down" else "↑"} {r["change"]:+,.{d}f} ({r["change_pct"]:+.2f}%)' if r['change'] is not None and r['change_pct'] is not None else 'N/A','svg':svg}
Path('design/landscape-formatted.json').write_text(json.dumps(out,ensure_ascii=False))
