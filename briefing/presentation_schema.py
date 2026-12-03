"""Append optional fields without moving existing columns or formula references."""
EXTRA={
 'Market':['Market Category'],
 'News':['Market Drivers','Checkpoints'],
 'Economic Calendar':['Previous Value','Forecast Value','Actual Value','Market Impact'],
 'Automation Log':['Collection Status','Research Status','Market Status','Infographic Status','Processing Result']}
def category(name):
 if name in ['KOSPI','KOSDAQ','S&P 500','NASDAQ','Dow Jones','Nikkei 225','Hang Seng']:return 'Equity'
 if name in ['US Treasury 2Y','US Treasury 10Y','US Policy Lower','US Policy Upper','Korea Base Rate']:return 'Interest Rate'
 if '/' in name or name=='Dollar Index':return 'Foreign Exchange'
 return 'Volatility' if name=='VIX' else 'Commodity Futures'
def migrate(wb,schemas,tables):
 from openpyxl.worksheet.table import TableColumn
 for name,columns in schemas.items():
  ws=wb[name]
  table=ws.tables[tables[name]]
  for i,col in enumerate(columns,2):ws.cell(6,i,col)
  table.ref=f'B6:{__import__("openpyxl").utils.get_column_letter(len(columns)+1)}{max(7,ws.max_row)}'
  table.tableColumns=[TableColumn(id=i,name=col) for i,col in enumerate(columns,1)]
  if table.autoFilter:table.autoFilter.ref=table.ref
  if name=='Market':
   for row in range(7,ws.max_row+1):
    if ws.cell(row,2).value:ws.cell(row,len(columns)+1,category(ws.cell(row,3).value))
