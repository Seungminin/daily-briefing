import copy,json,tempfile,unittest
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.chart.data_source import AxDataSource, StrRef
from briefing.infographic import model
from briefing.excel import ingest,table_rows
from test_pipeline import fixture
from briefing import notify
from unittest.mock import patch

class PresentationTests(unittest.TestCase):
 def test_single_source_numeric_model(self):
  p=fixture();m=model(p);r=m['market'][0]
  self.assertEqual(r['value'],4.25);self.assertAlmostEqual(r['change_bp'],25)
  self.assertEqual(r['history'],[]);self.assertEqual(r['direction'],'up')
  p['market'][0]['previous_value']=4.5
  self.assertEqual(model(p)['market'][0]['direction'],'down')
 def test_new_date_preserves_data_and_readable_style(self):
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'test.xlsx';p=fixture();ingest(p,path)
   w=load_workbook(path);old=table_rows(w,'Research');oldformula=w['Dashboard']['C11'].value
   w['Dashboard']['AD2'] = '=B19'
   w['Dashboard']['D5'].number_format = r'yyyy\-mm\-dd'
   w['Dashboard'].data_validations.dataValidation[0].formula1 = 'BriefingDates'
   w['Dashboard']._charts[0].series[0].cat = AxDataSource(strRef=StrRef(f='Dashboard!$AD$2:$AD$8'))
   w.save(path)
   p['briefing_date']='2026-12-04';p['as_of']='2026-12-04T08:30:00+09:00';p['calendar'][0]['event_time']='2026-12-04T22:30:00+09:00';ingest(p,path)
   w=load_workbook(path)
   self.assertEqual(table_rows(w,'Research'),old);self.assertEqual(w['Dashboard']['C11'].value,oldformula)
   self.assertEqual(w['Dashboard']['AD2'].value, '=B19')
   self.assertEqual(w['Dashboard']['D5'].number_format, r'yyyy\-mm\-dd')
   self.assertEqual(w['Dashboard'].data_validations.dataValidation[0].formula1, 'BriefingDates')
   self.assertEqual(w['Dashboard']._charts[0].series[0].cat.strRef.f, 'Dashboard!$AD$2:$AD$8')
   self.assertTrue(all(c.font.sz>=18 for s in w for row in s for c in row if c.value is not None))
   self.assertEqual(w['Dashboard']['D5'].font.sz,20)
   self.assertEqual(len(w['Dashboard']._charts),2)
   self.assertIn('$AB$7',w.defined_names['BriefingDates'].attr_text)
 def test_layout_upgrade_does_not_add_historical_news(self):
  with tempfile.TemporaryDirectory() as temp,patch.object(notify,'ROOT',Path(temp)),patch.object(notify,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}):
   with notify.connect() as db:
    db.execute('INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?)',('2026-12-03','market','N','sent','Old combined','d','https://app.slack.com/archives/N/p1','t'))
   notify.prepare(fixture())
   self.assertNotIn('news',[r['kind'] for r in notify.status('2026-12-03')])
 def test_structured_three_messages(self):
  result=notify.messages(fixture())
  self.assertEqual(set(result),{'research','market','news'})
  self.assertIn('연구 연결',result['research']);self.assertIn('Financial News',result['news'])
  self.assertNotIn('**시장 데이터**',result['market'])
