import {chromium} from 'playwright';
const b=await chromium.launch({...(process.env.BRIEFING_CHROME_PATH?{executablePath:process.env.BRIEFING_CHROME_PATH}:{}),headless:true});
const p=await b.newPage();await p.setContent('<h1>Renderer ready</h1>');console.log(await p.title(),await p.locator('h1').innerText());await b.close();
