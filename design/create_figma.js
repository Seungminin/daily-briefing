const data=DATA;
const theme=$fig.varCollection({name:'Market Terminal',modes:['Dark']});
const tokens={};
for(const [name,color] of Object.entries({background:'#08111F',panel:'#101E30',border:'#263D55',text:'#F3F6FC',muted:'#9BAEC5',up:'#3DDC97',down:'#FF6B7A',accent:'#55A7FF'})) tokens[name]=theme.colorVar({name,values:{Dark:color},scopes:name==='text'||name==='muted'||name==='up'||name==='down'?['TEXT_FILL','SHAPE_FILL']:['FRAME_FILL','SHAPE_FILL','STROKE_COLOR']});
const fill=k=>[{type:'SOLID',color:tokens[k]}];
const tx=(text,size=16,color='text',bold=false)=>$fig.text({characters:text,fontName:{family:'Noto Sans KR',style:bold?'Bold':'Regular'},fontSize:size,fills:fill(color),textAutoResize:'HEIGHT',layoutSizingHorizontal:'FILL'});
const panel=(name,children)=>$fig.autoLayout({name,layoutMode:'VERTICAL',width:350,layoutSizingHorizontal:'FIXED',paddingTop:18,paddingBottom:18,paddingLeft:18,paddingRight:18,itemSpacing:14,cornerRadius:14,fills:fill('panel'),strokes:fill('border'),strokeWeight:1},children);
const row=$fig.component({name:'Market Row',x:500,y:0,layoutMode:'VERTICAL',width:314,layoutSizingHorizontal:'FIXED',itemSpacing:4,fills:[]},[tx('Market',16,'muted').textProp('Label'),tx('0.00',24,'text',true).textProp('Value'),tx('0.00%',16,'up').textProp('Change'),tx('Observation',12,'muted').textProp('Observed')]);
const card=$fig.component({name:'KPI Card',x:900,y:0,layoutMode:'VERTICAL',width:350,layoutSizingHorizontal:'FIXED',paddingTop:18,paddingBottom:18,paddingLeft:18,paddingRight:18,itemSpacing:6,cornerRadius:14,fills:fill('panel'),strokes:fill('border'),strokeWeight:1},[tx('KOSPI',18,'muted').textProp('Label'),tx('0.00',32,'text',true).textProp('Value'),tx('0.00%',18,'up').textProp('Change'),tx('과거 데이터 미확보 · 추이 생략',12,'muted').textProp('History')]);
const props=d=>({Label:d.label,Value:d.value,Change:d.change,Observed:d.stamp});
const sections=[tx('DAILY FINANCIAL\nMARKET BRIEFING',26,'text',true),tx('2026-12-03  ·  13:36 KST',16,'accent'),tx('관측 시점별 최신값 · 장중/지연 시세 혼재',14,'muted')];
for(const name of ['KOSPI','S&P 500','NASDAQ','USD/KRW']){const d=data.find(d=>d.label===name);sections.push($fig.instance(card,{props:{Label:d.label,Value:d.value,Change:d.change,History:'실제 과거 관측 확보 시 Sparkline 표시'}}));}
for(const [name,names] of [['GLOBAL EQUITY MARKETS',['KOSPI','KOSDAQ','S&P 500','NASDAQ','Dow Jones','Nikkei 225','Hang Seng']],['FOREIGN EXCHANGE',['USD/KRW','USD/JPY','USD/CNY','EUR/USD','Dollar Index']],['INTEREST RATES',['US Treasury 2Y','US Treasury 10Y','Korea Base Rate']],['COMMODITIES & VOLATILITY',['WTI','Brent','Gold','VIX']]]) sections.push(panel(name,[tx(name,18,'accent',true),...names.map(n=>$fig.instance(row,{props:props(data.find(d=>d.label===n))}))]));
const lo=data.find(d=>d.label==='US Policy Lower'),hi=data.find(d=>d.label==='US Policy Upper');
sections.push(panel('US Policy Range',[tx('US POLICY RATE',18,'accent',true),tx(lo.value+' – '+hi.value,28,'text',true),tx('관측일 '+lo.stamp+' · 일별 관측, 결정일 별도',14,'muted')]));
sections.push(panel('KEY MARKET DRIVERS',[tx('KEY MARKET DRIVERS',18,'accent',true),...DRIVERS.map(n=>tx(n,16))]));
sections.push(tx('출처: Yahoo Finance · FRED · 한국은행\n사실과 AI 해석 구분 · 원유/금은 근월물 선물',13,'muted'));
const root=$fig.autoLayout({name:'Daily Market / Mobile 390',layoutMode:'VERTICAL',width:390,layoutSizingHorizontal:'FIXED',paddingTop:28,paddingBottom:28,paddingLeft:20,paddingRight:20,itemSpacing:16,fills:fill('background')},sections);
await $fig.done();return {rootId:root.node.id,rowId:row.node.id,cardId:card.node.id,width:root.node.width,height:root.node.height,tokens:Object.keys(tokens)};
