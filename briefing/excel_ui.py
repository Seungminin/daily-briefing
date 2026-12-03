"""Readable 18pt presentation and date-driven charts; source values stay intact."""
import math,unicodedata,datetime as dt
from copy import copy
from openpyxl.styles import Font,Alignment,PatternFill
from openpyxl.chart import BarChart,LineChart,Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.series import SeriesLabel

def apply(wb,table_rows):
    for ws in wb:
        for row in ws:
            for cell in row:
                if cell.value is None:continue
                font=copy(cell.font);font.name='Pretendard';font.sz=18
                if cell.row==2:font.sz=26;font.bold=True
                elif ws.title=='Dashboard' and cell.column==2 and cell.row in (8,16,42,50,76):font.sz=22;font.bold=True
                elif cell.row==(6 if ws.title!='Dashboard' else -1):font.bold=True
                cell.font=font
                a=copy(cell.alignment);a.wrap_text=True;a.vertical='center';cell.alignment=a
        ws.sheet_view.zoomScale=85
        ws.sheet_format.defaultRowHeight=32
        ws.sheet_format.defaultColWidth=24
        for dim in ws.column_dimensions.values():
            if not dim.hidden and dim.min!=1:dim.width=max(25,min(55,dim.width*1.6))
        # Formula text length is irrelevant to its displayed value. Dashboard
        # rows reserve room for the longest stored prose across selected dates.
        for row in ws:
            sizes=[]
            for c in row:
                if c.value is None or c.data_type=='f':continue
                width=ws.column_dimensions[c.column_letter].width or 24
                length=sum(2 if unicodedata.east_asian_width(x) in ('W','F') else 1 for x in str(c.value))
                sizes.append(math.ceil(length/max(8,width*.65))*25+14)
            if sizes:ws.row_dimensions[row[0].row].height=min(409,max(36,max(sizes)))
        ws.row_dimensions[2].height=50
        if ws.title!='Dashboard':ws.row_dimensions[6].height=64
    # Normal and default styles also apply when users add new cells.
    for style in wb._named_styles:
        f=copy(style.font);f.name='Pretendard';f.sz=18;style.font=f
    wb._cell_styles[0].fontId=wb._fonts.add(Font(name='Pretendard',size=18))
    ws=wb['Dashboard'];ws['D5'].font=Font(name='Pretendard',size=20,bold=True,color='233B50')
    for r in (10,18,44,52):ws.row_dimensions[r].height=72
    # Prose stays at its established formula coordinates, with explicit room.
    for r in (11,12,13,45,46,47):ws.row_dimensions[r].height=180
    for r in (60,61,64,65,68,69,72,73):ws.row_dimensions[r].height=180
    for r in range(19,40):ws.row_dimensions[r].height=72
    for r in range(53,58):ws.row_dimensions[r].height=80
    for r in range(78,88):ws.row_dimensions[r].height=76 if r<87 else 160
    ws.row_dimensions[3].height=36;ws.row_dimensions[4].height=40
    ws.row_dimensions[5].height=40;ws.row_dimensions[6].height=80
    ws['F3']='시장 KPI·차트 → (이름 상자 K3)'
    ws['F3'].hyperlink="#'Dashboard'!K3"
    ws['F3'].font=Font(name='Pretendard',size=18,color='0563C1',underline='single')
    for c in ('K','L','M','N','O','P','Q','R'):ws.column_dimensions[c].width=18
    for start,end,source,label in [('K','L',19,'KOSPI'),('M','N',21,'S&P 500'),('O','P',22,'NASDAQ'),('Q','R',26,'USD/KRW')]:
        for rr,formula in [(3,label),(4,f'=C{source}'),(5,f'=E{source}')]:
            rng=f'{start}{rr}:{end}{rr}'
            if rng not in [str(m) for m in ws.merged_cells.ranges]:ws.merge_cells(rng)
            c=ws[f'{start}{rr}'];c.value=formula;c.fill=PatternFill('solid',fgColor='E8F0F5');c.font=Font(name='Pretendard',size=20,bold=rr==4,color='233B50');c.alignment=Alignment(horizontal='center',vertical='center')
            c.number_format='0.00%' if rr==5 else '#,##0.00' if rr==4 else 'General'
    ws['K7']='선택 날짜의 증시 등락률 · 0% 기준';ws['K7'].font=Font(name='Pretendard',size=18,bold=True)
    ws['AD1']='Indicator';ws['AE1']='상승';ws['AF1']='하락'
    for i,source in enumerate(range(19,26),2):
        label = ws.cell(i, 30)
        if label.value is None:
            label.value = f'=B{source}&IF(COUNT(C{source})=0," (N/A)","")'
        ws.cell(i, 31, f'=MAX(0,E{source})')
        ws.cell(i, 32, f'=MIN(0,E{source})')
    from openpyxl.chart.text import RichText
    from openpyxl.drawing.text import Paragraph,ParagraphProperties,CharacterProperties,Font as DrawingFont
    def chart_text():return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=CharacterProperties(latin=DrawingFont(typeface='Pretendard'),sz=1800)))])
    chart = next((existing for existing in ws._charts if isinstance(existing, BarChart)), None)
    ws._charts.clear()
    if chart is None:
        chart=BarChart();chart.type='bar';chart.grouping='stacked';chart.overlap=100;chart.title='국내외 증시 등락률';chart.x_axis.numFmt='0.0%';chart.x_axis.crosses='autoZero';chart.height=14;chart.width=25
        chart.add_data(Reference(ws,min_col=31,max_col=32,min_row=1,max_row=8),titles_from_data=True);chart.set_categories(Reference(ws,min_col=30,min_row=2,max_row=8))
        for series,color in zip(chart.series,['167044','B83B3B']):
            series.graphicalProperties.solidFill=color;series.invertIfNegative=False;series.graphicalProperties.line.solidFill=color
        chart.x_axis.delete=False;chart.y_axis.delete=False
        chart.x_axis.tickLblPos='low';chart.y_axis.tickLblPos='nextTo'
        chart.y_axis.numFmt='0.0%'
        chart.x_axis.txPr=chart_text();chart.y_axis.txPr=chart_text();chart.legend.txPr=chart_text()
        for paragraph in chart.title.tx.rich.p:
            paragraph.pPr=ParagraphProperties(defRPr=CharacterProperties(latin=DrawingFont(typeface='Pretendard'),sz=1800))
        chart.visible_cells_only=False
        chart.anchor = 'K9'
    ws.add_chart(chart)
    dates=sorted({r['Briefing Date'].date() if isinstance(r['Briefing Date'],dt.datetime) else r['Briefing Date'] for r in table_rows(wb,'Market')})
    ws['AH1']='Briefing Date';ws['AI1']='KOSPI'
    for i,day in enumerate(dates,2):
        ws.cell(i,34,day).number_format='yyyy-mm-dd'
        ws.cell(i,35,f'=IF(AH{i}>$D$5,"",IFERROR(INDEX(_xlfn._xlws.FILTER(tblMarket[Value],(tblMarket[Briefing Date]=AH{i})*(tblMarket[Indicator]="KOSPI"),""),1),""))')
    ws['K28']='축적된 KOSPI 관측값 (선택 날짜까지)';ws['K29']='관측 2개 미만이면 추세선 없음';
    if len(dates)>1:
        line=LineChart();line.title='누적 KOSPI 관측';line.height=13;line.width=25;line.display_blanks='gap';line.visible_cells_only=False
        line.add_data(Reference(ws,min_col=35,min_row=1,max_row=len(dates)+1),titles_from_data=True);line.set_categories(Reference(ws,min_col=34,min_row=2,max_row=len(dates)+1));line.series[0].marker.symbol='circle';ws.add_chart(line,'K31')
        line.x_axis.txPr=chart_text();line.y_axis.txPr=chart_text();line.legend.txPr=chart_text()
        for paragraph in line.title.tx.rich.p:paragraph.pPr=ParagraphProperties(defRPr=CharacterProperties(latin=DrawingFont(typeface='Pretendard'),sz=1800))
    else:ws['K31']='실제 관측 날짜가 1개여서 추이 차트를 생성하지 않았습니다.'
    for col in ('AD','AE','AF','AH','AI'):ws.column_dimensions[col].hidden=True
    for row in ws:
        for c in row:
            if c.value is not None and c.font.sz<18:
                f=copy(c.font);f.name='Pretendard';f.sz=18;c.font=f
