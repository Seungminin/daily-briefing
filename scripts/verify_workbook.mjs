import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {FileBlob, SpreadsheetFile} from '@oai/artifact-tool';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const config = JSON.parse(await fs.readFile(path.join(root,'config.json'),'utf8'));
const target = process.argv[2] || path.join(root,config.workbook);
const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(target));
wb.recalculate();
console.log((await wb.inspect({kind:'region',sheetId:'Dashboard',range:'B10:H13',maxChars:2200,tableMaxCellChars:70,include:'values,formulas'})).ndjson);
console.log((await wb.inspect({kind:'region',sheetId:'Dashboard',range:'B78:D87',maxChars:1800,include:'values,formulas'})).ndjson);
const errors = await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:20},maxChars:2200});
console.log('ERROR_SCAN',errors.ndjson);
const output = path.join(root,'outputs','verification');
await fs.mkdir(output,{recursive:true});
for (const [sheetName,range] of [['Dashboard','B2:I13'],['Research','B2:I9'],['Market','B2:P12'],['News','B2:H9'],['Economic Calendar','B2:I9'],['Automation Log','B2:O8']]) {
  const blob = await wb.render({sheetName,range,scale:1,format:'png'});
  await fs.writeFile(path.join(output,sheetName.replaceAll(' ','_')+'.png'),new Uint8Array(await blob.arrayBuffer()));
}
const dash=wb.worksheets.getItem('Dashboard');
dash.getRange('D5').values=[[new Date('2026-12-02T00:00:00Z')]];
wb.recalculate();
console.log('EMPTY_DATE',JSON.stringify(dash.getRange('C11:D11').values));
dash.getRange('D5').formulas=[['=MAX(tblLog[Briefing Date])']];
wb.recalculate();
console.log('LATEST_DATE',JSON.stringify(dash.getRange('C11:D11').values));
// The authoring engine only verifies a disposable in-memory import; it does not
// replace the openpyxl-authored file or stand in for native Excel validation.
