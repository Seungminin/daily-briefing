import fs from 'node:fs/promises';import path from 'node:path';import {pathToFileURL} from 'node:url';import {chromium} from 'playwright';import {render} from '../templates/market/render.js';
const input=path.resolve(process.argv[2]),folder=path.dirname(input),data=JSON.parse(await fs.readFile(input));
const html=path.join(folder,'market.html');await fs.writeFile(html,render(data));
const b=await chromium.launch({executablePath:process.env.BRIEFING_CHROME_PATH||'/Applications/Google Chrome .app/Contents/MacOS/Google Chrome',headless:true});
try{
 const p=await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});await p.goto(pathToFileURL(html).href);await p.evaluate(()=>document.fonts.ready);
 const audit=await p.evaluate(()=>{
  const box=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}};
  const top=[...document.querySelector('.top').children].map(box),bottom=[...document.querySelector('.bottom').children].map(box);
  return {width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight,font:document.fonts.check('26px Pretendard'),
   layout:'landscape-4-1-4',top,bottom,middle:box(document.querySelector('.overview')),tableRows:document.querySelectorAll('tbody tr').length,
   overflow:[...document.querySelectorAll('main *')].filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+2).map(e=>({tag:e.tagName,cls:e.className,text:e.textContent.slice(0,50)})),
   clipped:[...document.querySelectorAll('.kpi,.panel')].filter(e=>e.scrollHeight>e.clientHeight+2).map(e=>e.className),
   values:[...document.querySelectorAll('[data-indicator]')].map(e=>({indicator:e.dataset.indicator,value:e.dataset.value===''?null:Number(e.dataset.value)})),
   titleSize:parseFloat(getComputedStyle(document.querySelector('h1')).fontSize),kpiSize:parseFloat(getComputedStyle(document.querySelector('.kpi .value')).fontSize),changeSize:parseFloat(getComputedStyle(document.querySelector('.change')).fontSize),
   miniCharts:document.querySelectorAll('.spark').length,invalidGraphs:[...document.querySelectorAll('polyline')].filter(e=>/NaN|Infinity/.test(e.getAttribute('points'))).length};
 });
 if(audit.width!==1920||audit.height!==1080||!audit.font||audit.overflow.length||audit.clipped.length||audit.top.length!==4||audit.bottom.length!==4||audit.tableRows!==3||audit.invalidGraphs||audit.titleSize<30||audit.kpiSize<42||audit.changeSize<24)throw Error(JSON.stringify(audit));
 if(new Set(audit.top.map(r=>r.y)).size!==1||new Set(audit.bottom.map(r=>r.y)).size!==1)throw Error('4-card row geometry changed');
 for(const r of audit.values){const source=data.market.find(s=>s.indicator===r.indicator);if(source&&r.value!==source.value)throw Error('Numeric binding mismatch: '+r.indicator);}
 await p.screenshot({path:path.join(folder,'market.png'),fullPage:false});
 await p.screenshot({path:path.join(folder,'preview.png'),fullPage:false});
 await fs.writeFile(path.join(folder,'audit.json'),JSON.stringify({...audit,digest:data.digest},null,2));
 console.log(JSON.stringify({status:'Success',image:path.join(folder,'market.png'),html,digest:data.digest,...audit}));
}finally{await b.close()}
