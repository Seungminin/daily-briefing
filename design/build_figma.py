import json
from pathlib import Path
p=json.loads(Path('data/briefings/2026-12-03.json').read_text())
rows=p['market']
def value(r):
 d=4 if r['indicator'] in ['USD/CNY','EUR/USD'] else 3 if r['indicator']=='USD/JPY' else 2
 return f"{r['value']:,.{d}f}"+('%' if r['unit']=='%' else '')
def change(r):
 v=r['value'];prev=r.get('previous_value')
 return '변화 미확인' if prev is None else f'{(v-prev)*100:+.0f} bp' if r['unit']=='%' else f'{v-prev:+.4f} · {(v/prev-1)*100:+.2f}%'
data=[dict(label=r['indicator'],value=value(r),change=change(r),stamp=r['observed_at'][:16],color='up' if r.get('previous_value') is not None and r['value']>r['previous_value'] else 'down' if r.get('previous_value') is not None and r['value']<r['previous_value'] else 'muted') for r in rows]
Path('design/figma-data.json').write_text(json.dumps(data,ensure_ascii=False))
