"""Structured mobile messages, plus a text-only fallback for the market image."""
def messages(payload,legacy):
    day=payload['briefing_date'];old=legacy(payload)
    research=old['research']
    for item in payload.get('research',[]):
        research=research.replace(item['type']+' | ',item['field']+' · '+item['type']+' | ',1)
    lines=[f'**{day} Financial Market Briefing**',f'수집 기준: {payload["as_of"]} (KST)']
    by={r['indicator']:r for r in payload.get('market',[])}
    for label,names in [('국내',['KOSPI','KOSDAQ']),('미국',['S&P 500','NASDAQ']),('환율',['USD/KRW'])]:
        values=[]
        for n in names:
            r=by.get(n)
            if not r:values.append(n+' 미확인');continue
            prev=r.get('previous_value');pct=None if prev in (None,0) else (r['value']/prev-1)*100
            values.append(n+' '+('변화 미확인' if pct is None else f'{pct:+.2f}%'))
        lines.append(label+': '+', '.join(values))
    lines+=['상세 수치는 첨부 인포그래픽을 확인하세요.',f'기록: DB-{day}-market']
    news='**'+day+' Financial News & Market Analysis**\n'+old['market'].split('**주요 금융 뉴스**',1)[-1]
    news=news.replace(f'기록: DB-{day}-market',f'기록: DB-{day}-news')
    return {'research':research,'market':'\n'.join(lines),'news':news}

def fallback(payload,legacy):
    return legacy(payload)['market'].split('**주요 금융 뉴스**')[0]+'\n이미지 생성/업로드 실패로 텍스트 대체. 뉴스·분석은 스레드 참조.'
