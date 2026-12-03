"""Append-only source tables and a formula-driven, macro-free dashboard."""
import datetime as dt
import math
import json
import os
import tempfile
import uuid
from copy import copy
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.views import Selection
from openpyxl.formatting.rule import CellIsRule
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.workbook.properties import CalcProperties
from openpyxl.utils import get_column_letter
from .common import canonical_url, identity, local_datetime, observation, now, record_id, safe_text, workbook_path
from .collect import INDICATORS

SCHEMAS = {
    "Research": ["Briefing Date", "Field", "Title", "Summary", "Difference", "Relevance", "Idea", "Source URL", "GitHub URL", "Published Date", "Institution", "Type", "DOI", "Record ID", "Relevance Score", "Novelty Score", "Recency Score", "Applicability Score", "Weighted Score"],
    "Market": ["Briefing Date", "Indicator", "Value", "Previous Value", "Change", "Change %", "Change bp", "Unit", "Observed At", "Previous Observed At", "Source", "Source URL", "Instrument", "Data Status", "Record ID"],
    "News": ["Briefing Date", "Field", "Title", "Summary", "Market Impact", "AI Analysis", "Source URL", "Published At", "Institution", "Record ID", "Record Type"],
    "Economic Calendar": ["Briefing Date", "Event Time", "Region", "Event", "Importance", "Source URL", "Status", "Record ID"],
    "Automation Log": ["Briefing Date", "Run ID", "Started At", "Ended At", "Collected Count", "Briefing Status", "Excel Status", "Slack Status", "Manual Minutes", "Review Minutes", "Saved Minutes", "Time Use", "Error", "Runtime Seconds"],
}
TABLES = {"Research": "tblResearch", "Market": "tblMarket", "News": "tblNews", "Economic Calendar": "tblCalendar", "Automation Log": "tblLog"}
from .presentation_schema import EXTRA, migrate
for _sheet, _extra in EXTRA.items():
    SCHEMAS[_sheet] += _extra
NAVY, BLUE, PALE, GRAY = "233B50", "336B87", "E8F0F5", "F2F2F2"
FONT = "Helvetica Neue"
GREEN, RED = "167044", "B83B3B"


def market_format(indicator):
    return "#,##0.0000" if indicator in ("USD/CNY", "EUR/USD") else "#,##0.000" if indicator == "USD/JPY" else "#,##0.00"


def base_sheet(ws, title, last_col):
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 80
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    for attr in ("left", "right", "top", "bottom"):
        setattr(ws.page_margins, attr, 0.25)
    ws.column_dimensions["A"].width = 2.83203125
    ws["B2"] = title
    ws["B3"] = ws.title
    for col in range(2, last_col + 1):
        cell = ws.cell(2, col)
        cell.font = Font(name=FONT, size=14, color=NAVY)
        cell.border = Border(bottom=Side(style="thin", color="B5C8D6"))
    ws["B3"].font = Font(name=FONT, size=10, color="687B8D")
    ws.row_dimensions[2].height = 23
    ws.row_dimensions[3].height = 16
    ws.row_dimensions[4].height = 8


def headers(ws, row, names, start=2):
    for col, name in enumerate(names, start):
        cell = ws.cell(row, col, name)
        cell.fill = PatternFill("solid", fgColor=GRAY)
        cell.font = Font(name=FONT, size=10, bold=True, color=NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 30 if any(len(x) > 14 for x in names) else 18


def section(ws, row, title, end=9):
    ws.cell(row, 1, "x").font = Font(name=FONT, size=10, color="D5DDE3")
    for col in range(2, end + 1):
        cell = ws.cell(row, col)
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center")
    ws.cell(row, 2, title)
    ws.row_dimensions[row].height = 23


def create_workbook():
    wb = Workbook()
    wb.remove(wb.active)
    dashboard = wb.create_sheet("Dashboard")
    base_sheet(dashboard, "AI Daily Briefing", 9)
    for name, columns in SCHEMAS.items():
        ws = wb.create_sheet(name)
        base_sheet(ws, name, len(columns) + 1)
        headers(ws, 6, columns)
        for col, title in enumerate(columns, 2):
            letter = get_column_letter(col)
            ws.column_dimensions[letter].width = 20 if title in ("Briefing Date", "Published Date") else 27
            if title in ("Summary", "Difference", "Relevance", "Idea", "AI Analysis", "Market Impact", "Error", "Time Use"):
                ws.column_dimensions[letter].width = 46
            if "URL" in title:
                ws.column_dimensions[letter].width = 35
        # A structural blank row keeps empty source tables valid. It is never a
        # record and is removed when the first actual record is appended.
        for col in range(2, len(columns) + 2):
            ws.cell(7, col, None)
        table = Table(displayName=TABLES[name], ref=f"B6:{get_column_letter(len(columns)+1)}7")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(table)
        ws.print_area = "A1"
    dashboard.tabColor = NAVY
    wb.active = 0
    return wb


def table_rows(wb, sheet):
    ws = wb[sheet]
    columns = SCHEMAS[sheet]
    result = []
    for row in ws.iter_rows(min_row=7, min_col=2, max_col=len(columns) + 1, values_only=True):
        if row[0] is not None:
            result.append(dict(zip(columns, row)))
    return result


def append_row(wb, sheet, values):
    ws = wb[sheet]
    row = 7 if ws["B7"].value is None else ws.max_row + 1
    for index, (name, value) in enumerate(zip(SCHEMAS[sheet], values), 2):
        cell = ws.cell(row, index, safe_text(value))
        cell.font = Font(name=FONT, size=10, color="0000FF" if isinstance(value, (int, float)) else "243746")
        cell.alignment = Alignment(vertical="center", horizontal="right" if isinstance(value, (float, int, dt.date)) else "left", wrap_text=True)
        if isinstance(value, dt.datetime):
            cell.number_format = "yyyy-mm-dd hh:mm"
        elif isinstance(value, dt.date):
            cell.number_format = "yyyy-mm-dd"
        elif isinstance(value, (int, float)):
            cell.number_format = "0.00%" if name == "Change %" else "#,##0.00"
        if "URL" in name and value:
            cell.hyperlink = str(value)
            cell.font = Font(name=FONT, size=10, underline="single", color="0563C1")
        if sheet == "Automation Log" and name in ("Manual Minutes", "Review Minutes", "Time Use"):
            cell.fill = PatternFill("solid", fgColor="FFF2CC")
    ws.row_dimensions[row].height = 95 if sheet in ("Research", "News", "Automation Log") else 45 if sheet == "Market" else 30
    table = ws.tables[TABLES[sheet]]
    table.ref = f"B6:{get_column_letter(len(SCHEMAS[sheet])+1)}{row}"
    return row


def select_formula(table, field, rank, condition=None, link=False):
    condition = condition or f"{table}[Briefing Date]=$D$5"
    filtered = f'_xlfn._xlws.FILTER({table}[{field}],{condition},"")'
    count = f"SUMPRODUCT(--({condition}))"
    value = f"INDEX({filtered},{rank})"
    if link:
        value = f'HYPERLINK({value},"원문")'
    return f'=IF({count}<{rank},"",{value})'


def setup_dashboard(wb):
    migrate(wb, SCHEMAS, TABLES)
    ws = wb["Dashboard"]
    date_validation = next((rule for rule in ws.data_validations.dataValidation
                            if rule.type == "list" and (rule.formula1 or "").lstrip("=") == "BriefingDates"
                            and "D5" in rule), None)
    date_style = copy(ws["D5"]._style) if date_validation is not None else None
    for source in wb:
        source.column_dimensions["A"].width = 2.83203125
        view = source.sheet_view
        if view.pane is not None and view.pane.state in ("frozen", "frozenSplit"):
            view.pane = None
            active = "D5" if source is ws else "A1"
            view.selection = [Selection(activeCell=active, sqref=active)]
    # Refresh presentation formats on prior observations without changing data.
    for row in range(7, wb["Market"].max_row + 1):
        indicator = wb["Market"].cell(row, 3).value
        for col in (4, 5, 6):
            wb["Market"].cell(row, col).number_format = market_format(indicator)
    widths = {"B": 23, "C": 32, "D": 38, "E": 31, "F": 31, "G": 31, "H": 18, "I": 15}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=5, max_row=91, min_col=2, max_col=9):
        for cell in row:
            cell.font = Font(name=FONT, size=10, color="243746")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws["B5"] = "Briefing Date"
    ws["D5"] = "=MAX(tblLog[Briefing Date])"
    ws["D5"].number_format = "yyyy-mm-dd"
    ws["D5"].fill = PatternFill("solid", fgColor="FFF2CC")
    ws["D5"].alignment = Alignment(horizontal="center", vertical="center")
    ws["F5"] = "Asia/Seoul"
    ws["F5"].font = Font(name=FONT, size=10, italic=True, color="687B8D")
    ws["B6"] = "발표일과 시세 관측 시점은 각 원본 시트에서 별도 관리합니다."
    ws.row_dimensions[6].height = 25
    # Dynamic helper list is outside the presentation area, with an inspectable
    # static fallback populated by the writer for legacy validation consumers.
    ws["AA5"] = "Available briefing dates"
    ws["AA6"] = '=_xlfn._xlws.SORT(_xlfn.UNIQUE(tblLog[Briefing Date]),1,-1)'
    ws["AA6"].number_format = "yyyy-mm-dd"
    dates = sorted({r["Briefing Date"].date() if isinstance(r["Briefing Date"], dt.datetime) else r["Briefing Date"] for r in table_rows(wb, "Automation Log")}, reverse=True)
    for index, date in enumerate(dates, 6):
        ws.cell(index, 28, date).number_format = "yyyy-mm-dd"
    # Excel's OOXML defined-name parser can repair/remove a bare spill '#'
    # reference. Point validation at the writer-maintained unique date range.
    # It grows on every saved briefing and contains real typed dates.
    wb.defined_names.add(DefinedName("BriefingDates", attr_text=f"'Dashboard'!$AB$6:$AB${max(6,5+len(dates))}"))
    ws.column_dimensions["AA"].hidden = True
    ws.column_dimensions["AB"].hidden = True
    if date_validation is None:
        ws.data_validations.dataValidation.clear()
        validation = DataValidation(type="list", formula1="=BriefingDates", allow_blank=False)
        validation.errorTitle = "브리핑 날짜 선택"
        validation.error = "목록에 있는 실제 날짜를 선택하세요."
        validation.showErrorMessage = True
        validation.errorStyle = "stop"
        ws.add_data_validation(validation)
        validation.add(ws["D5"])
    section(ws, 8, "Research Briefing")
    headers(ws, 10, ["분야", "제목", "핵심 내용", "기존 기술과의 차별점", "연구 관련성", "연구 적용 아이디어", "원문 링크"])
    for rank, row in enumerate(range(11, 14), 1):
        for col, field in enumerate(["Field", "Title", "Summary", "Difference", "Relevance", "Idea", "Source URL"], 2):
            ws.cell(row, col, select_formula("tblResearch", field, rank, link=field == "Source URL"))
        ws.row_dimensions[row].height = 150
    section(ws, 16, "Financial Market")
    headers(ws, 18, ["시장 지표", "최근 관측값", "변화량", "등락률", "금리 변화 (bp)", "관측 시점 (시각은 KST)", "단위", "출처"])
    for row, indicator in enumerate(INDICATORS, 19):
        ws.cell(row, 2, indicator)
        condition = f'(tblMarket[Briefing Date]=$D$5)*(tblMarket[Indicator]=$B{row})'
        for col, field in enumerate(["Value", "Change", "Change %", "Change bp", "Observed At", "Unit", "Source URL"], 3):
            f = select_formula("tblMarket", field, 1, condition, link=field == "Source URL")
            # Missing observation is visible. Valid zeros remain numeric.
            if field == "Value":
                f = f.replace(f'IF(SUMPRODUCT(--({condition}))<1,"",', f'IF(SUMPRODUCT(--({condition}))<1,"미확인",')
            elif field == "Observed At":
                lookup = f'INDEX(_xlfn._xlws.FILTER(tblMarket[Observed At],{condition},""),1)'
                f = f.replace(lookup, f'TEXT({lookup},IF($H{row}="%","yyyy-mm-dd","yyyy-mm-dd hh:mm"))')
            elif field in ("Change", "Change %", "Change bp"):
                f = f.replace(f'INDEX(_xlfn._xlws.FILTER(tblMarket[{field}],{condition},""),1)', f'IF(INDEX(_xlfn._xlws.FILTER(tblMarket[{field}],{condition},""),1)="","",INDEX(_xlfn._xlws.FILTER(tblMarket[{field}],{condition},""),1))')
            ws.cell(row, col, f)
            ws.cell(row, col).alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
            ws.cell(row, col).number_format = "0.00%" if field == "Change %" else "yyyy-mm-dd hh:mm" if field == "Observed At" else "#,##0.00"
            if field in ("Value", "Change"):
                ws.cell(row, col).number_format = market_format(indicator)
        ws.row_dimensions[row].height = 30
    ws.conditional_formatting._cf_rules.clear()
    for area in ("D19:F39",):
        ws.conditional_formatting.add(area, CellIsRule(operator="greaterThan", formula=["0"], font=Font(color=GREEN), fill=PatternFill("solid", fgColor="EAF5EE")))
        ws.conditional_formatting.add(area, CellIsRule(operator="lessThan", formula=["0"], font=Font(color=RED), fill=PatternFill("solid", fgColor="FCECEC")))
    section(ws, 42, "Financial News")
    headers(ws, 44, ["분야", "제목", "확인된 핵심 내용", "시장에 미치는 영향", "AI 분석", "원문 링크"])
    condition = '(tblNews[Briefing Date]=$D$5)*(tblNews[Record Type]="news")'
    for rank, row in enumerate(range(45, 48), 1):
        for col, field in enumerate(["Field", "Title", "Summary", "Market Impact", "AI Analysis", "Source URL"], 2):
            ws.cell(row, col, select_formula("tblNews", field, rank, condition, link=field == "Source URL"))
        ws.row_dimensions[row].height = 130
    section(ws, 50, "Today's Checkpoints")
    headers(ws, 52, ["주요 경제 일정", "지역", "발표 시각 (KST)", "중요도", "상태", "출처"])
    for rank, row in enumerate(range(53, 58), 1):
        for col, field in enumerate(["Event", "Region", "Event Time", "Importance", "Status", "Source URL"], 2):
            ws.cell(row, col, select_formula("tblCalendar", field, rank, link=field == "Source URL"))
            if field == "Event Time":
                ws.cell(row, col).number_format = "yyyy-mm-dd hh:mm"
        ws.row_dimensions[row].height = 34
    for row, label, category in [(59, "시장 위험 요인", "risk"), (63, "추가 확인 사항", "checkpoint"), (67, "오늘의 금융 개념", "concept"), (71, "시장 간 연관성과 국내 영향", "analysis")]:
        ws.cell(row, 2, label).font = Font(name=FONT, size=10, bold=True, color=NAVY)
        cond = f'(tblNews[Briefing Date]=$D$5)*(tblNews[Record Type]="{category}")'
        for rank in (1, 2):
            rr = row + rank
            ws.cell(rr, 2, select_formula("tblNews", "Title", rank, cond))
            ws.cell(rr, 3, select_formula("tblNews", "Summary", rank, cond))
            ws.cell(rr, 4, select_formula("tblNews", "AI Analysis", rank, cond))
            ws.cell(rr, 7, select_formula("tblNews", "Source URL", rank, cond, link=True))
            ws.row_dimensions[rr].height = 70
    section(ws, 76, "Automation Performance")
    labels = [("브리핑 생성", "Briefing Status"), ("Excel 저장", "Excel Status"), ("Slack 전송", "Slack Status"),
              ("기존 수작업 시간 (분)", "Manual Minutes"), ("실제 사용자 확인 시간 (분)", "Review Minutes"),
              ("실제 절감 시간 (분)", "Saved Minutes"), ("절감된 시간에 수행한 업무", "Time Use"), ("실행 종료 (KST)", "Ended At"), ("수집 건수", "Collected Count"), ("오류 및 미확인 자료", "Error")]
    for row, (label, field) in enumerate(labels, 78):
        ws.cell(row, 2, label)
        # Last matching run, preserving chronological attempt history.
        val = f'_xlfn.XLOOKUP($D$5,tblLog[Briefing Date],tblLog[{field}],"",0,-1)'
        if field in ("Manual Minutes", "Review Minutes", "Saved Minutes", "Time Use"):
            if field == "Saved Minutes":
                missing = 'OR(COUNTIFS(tblLog[Briefing Date],$D$5,tblLog[Manual Minutes],"<>")=0,COUNTIFS(tblLog[Briefing Date],$D$5,tblLog[Review Minutes],"<>")=0)'
            else:
                missing = f'COUNTIFS(tblLog[Briefing Date],$D$5,tblLog[{field}],"<>")=0'
            ws.cell(row, 4, f'=IF({missing},"미측정",{val})')
        else:
            ws.cell(row, 4, "=" + val)
        ws.row_dimensions[row].height = 40 if field in ("Time Use", "Error") else 23
        if field == "Ended At":
            ws.cell(row, 4).number_format = "yyyy-mm-dd hh:mm"
    ws.print_area = "B2:I87"
    for row in (11, 12, 13, 45, 46, 47):
        link_col = 8 if row < 20 else 7
        ws.cell(row, link_col).font = Font(name=FONT, size=10, color="0563C1", underline="single")
    wb.active = 0
    ws.sheet_view.tabSelected = True
    wb.calculation = CalcProperties(calcMode="autoNoTable", fullCalcOnLoad=True, forceFullCalc=True,
                                    iterate=True, iterateCount=100, iterateDelta=0.001)
    from .excel_ui import apply
    apply(wb, table_rows)
    if date_style is not None:
        ws["D5"]._style = date_style


def atomic_save(wb, path):
    from .storage import save
    save(wb, path)


def _load(path):
    from .storage import fingerprint
    before = fingerprint(path)
    wb = load_workbook(path) if path.exists() else create_workbook()
    if fingerprint(path) != before:
        raise RuntimeError('Workbook changed while loading')
    wb._briefing_source_hash = before
    return wb


def ingest(payload, path=None, failures=None):
    from .storage import transaction
    path = Path(path or workbook_path())
    with transaction(path):
        return _ingest(payload, path, failures)


def _ingest(payload, path=None, failures=None):
    attempt_start = now().replace(tzinfo=None)
    path = Path(path or workbook_path())
    wb = _load(path)
    day = dt.date.fromisoformat(payload["briefing_date"])
    added = {name: 0 for name in SCHEMAS if name != "Automation Log"}
    existing_research = table_rows(wb, "Research")
    research_keys = {record["Record ID"] for record in existing_research}
    research_urls = {canonical_url(record["Source URL"]) for record in existing_research}
    for item in payload.get("research", []):
        rid = record_id(identity(item))
        if rid in research_keys or canonical_url(item["source_url"]) in research_urls:
            continue
        scores = item["scores"]
        values = [day] + [item[x] for x in ("field", "title", "summary", "difference", "relevance", "idea", "source_url")]
        values += [item.get("github_url"), dt.date.fromisoformat(item["published_date"]), item["institution"], item["type"], item.get("doi"), rid]
        values += [scores[x] for x in ("relevance", "novelty", "recency", "applicability")]
        row = append_row(wb, "Research", values + [None])
        # Score formulas derive their column positions from the schema.
        cols = {name: get_column_letter(i) for i, name in enumerate(SCHEMAS["Research"], 2)}
        wb["Research"].cell(row, 20, "=" + "+".join(f"{cols[name]}{row}*{weight}%" for name, weight in [("Relevance Score",35),("Novelty Score",25),("Recency Score",20),("Applicability Score",20)]))
        research_keys.add(rid)
        research_urls.add(canonical_url(item["source_url"]))
        added["Research"] += 1
    market_keys = {(str(r["Briefing Date"])[:10], r["Indicator"]) for r in table_rows(wb, "Market")}
    for item in payload.get("market", []):
        key = (day.isoformat(), item["indicator"])
        if key in market_keys:
            continue
        value, previous = item["value"], item.get("previous_value")
        values = [day, item["indicator"], value, previous, None, None, None, item["unit"], observation(item["observed_at"]), observation(item.get("previous_observed_at")), item["source"], item["source_url"], item.get("instrument"), item.get("status"), record_id(*key)]
        row = append_row(wb, "Market", values)
        ws = wb["Market"]
        for col in (4,5):
            ws.cell(row,col).number_format = market_format(item["indicator"])
        ws.cell(row, 6, f'=IF(E{row}="","",D{row}-E{row})')
        ws.cell(row, 7, f'=IF(E{row}="","",IFERROR(F{row}/E{row},"n.a."))').number_format = "0.00%"
        ws.cell(row, 8, f'=IF(OR(I{row}<>"%",E{row}=""),"",F{row}*100)')
        for col in (6, 7, 8):
            ws.cell(row, col).number_format = "0.00%" if col == 7 else market_format(item["indicator"]) if col == 6 else "#,##0.00"
            ws.cell(row, col).alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
            ws.cell(row, col).font = Font(name=FONT, size=10, color="000000")
        market_keys.add(key)
        added["Market"] += 1
    stored_news = table_rows(wb, "News")
    news_keys = {r["Record ID"] for r in stored_news}
    news_events = {(canonical_url(r["Source URL"]), str(r["Published At"])[:10], r["Record Type"]) for r in stored_news}
    for item in payload.get("news", []):
        kind = item.get("record_type", "news")
        publication_day = str(observation(item["published_at"]))[:10]
        event_key = (canonical_url(item["source_url"]), publication_day, kind)
        # Mutable provider URLs (such as a 'latest release' page) need a
        # publication identifier so a genuinely new release is not lost.
        rid = record_id(identity(item), kind, item.get("news_id", publication_day)) if kind == "news" else record_id(day, identity(item), kind, item["title"])
        if rid in news_keys or (kind == "news" and event_key in news_events):
            continue
        append_row(wb, "News", [day] + [item[x] for x in ("field", "title", "summary", "market_impact", "ai_analysis", "source_url")] + [observation(item["published_at"]), item.get("institution"), rid, kind,item.get('market_drivers'),item.get('checkpoints')])
        news_keys.add(rid)
        news_events.add(event_key)
        added["News"] += 1
    calendar_keys = {r["Record ID"] for r in table_rows(wb, "Economic Calendar")}
    for item in payload.get("calendar", []):
        rid = record_id(day, item["event_time"], item["event"], item["region"])
        if rid in calendar_keys:
            continue
        append_row(wb, "Economic Calendar", [day, local_datetime(item["event_time"]), item["region"], item["event"], item["importance"], item["source_url"], item.get("status", "Scheduled"), rid]+[item.get(k) for k in ('previous_value','forecast_value','actual_value','market_impact')])
        calendar_keys.add(rid)
        added["Economic Calendar"] += 1
    log_ids = {r["Run ID"] for r in table_rows(wb, "Automation Log")}
    for error in failures or []:
        rid = "error-" + record_id(error["time"], error["phase"], error["type"])
        if rid in log_ids:
            continue
        stamp = local_datetime(error["time"])
        # Only the failure time was observed. Unknown start/duration/count are
        # left blank, rather than inventing a zero-length successful execution.
        append_row(wb, "Automation Log", [stamp.date(), rid, None, stamp, None,
                   "Failed: " + error["phase"], "Failed", "See delivery ledger", None, None, None, None,
                   error["type"] + ": " + error["message"], None])
        log_ids.add(rid)
    prior = [r for r in table_rows(wb, "Automation Log") if str(r["Briefing Date"])[:10] == day.isoformat() and not str(r["Run ID"]).startswith("error-")]
    manual = prior[-1] if prior else {}
    run_id = str(uuid.uuid4())
    end = now().replace(tzinfo=None)
    start = attempt_start if prior else local_datetime(payload.get("started_at", payload["as_of"]))
    errors = "; ".join(str(e.get("indicator", "")) + ": " + e.get("error", "") for e in payload.get("collection_errors", []))
    status = "Success" if payload.get("research") and any(n.get("record_type", "news") == "news" for n in payload.get("news", [])) and payload.get("market") and not payload.get("collection_errors") else "Partial"
    row = append_row(wb, "Automation Log", [day, run_id, start, end, sum(len(payload.get(k, [])) for k in ("research", "market", "news", "calendar")), status, "Success", "Pending", manual.get("Manual Minutes"), manual.get("Review Minutes"), None, manual.get("Time Use"), errors or None, max(0, (end-start).total_seconds())])
    log = wb["Automation Log"]
    log.cell(row, 12, f'=IF(OR(J{row}="",K{row}=""),"",J{row}-K{row})')
    visual_path=__import__('briefing.common',fromlist=['ROOT']).ROOT/'outputs/infographics'/day.isoformat()/'status.json'
    visual=json.loads(visual_path.read_text(encoding='utf-8')) if visual_path.exists() else {}
    extra=['Success' if not payload.get('collection_errors') else 'Partial',
           'Generated' if payload.get('research') else 'No eligible sources',
           'Generated' if payload.get('market') else 'Failed',visual.get('status','Not run'),
           'See Error and delivery ledger']
    for col,value in enumerate(extra,16):log.cell(row,col,value)
    setup_dashboard(wb)
    atomic_save(wb, path)
    return {"run_id": run_id, "added": added, "path": str(path), "briefing_status": status}


def update_delivery(day, status, error=None, path=None):
    from .storage import transaction
    path = Path(path or workbook_path())
    with transaction(path):
        return _update_delivery(day, status, error, path)


def _update_delivery(day, status, error=None, path=None):
    path = Path(path or workbook_path())
    wb = _load(path)
    ws = wb["Automation Log"]
    matching = [r for r in range(7, ws.max_row+1) if str(ws.cell(r, 2).value)[:10] == day]
    if not matching:
        raise ValueError("No run for this briefing date")
    row = matching[-1]
    ws.cell(row, 9, status)
    ws.cell(row, 5, now().replace(tzinfo=None)).number_format = "yyyy-mm-dd hh:mm"
    if error:
        ws.cell(row, 14, safe_text(error))
    start = ws.cell(row, 4).value
    if isinstance(start, dt.datetime):
        ws.cell(row, 15, max(0, (now().replace(tzinfo=None)-start).total_seconds()))
    wb.calculation.fullCalcOnLoad = True
    atomic_save(wb, path)
