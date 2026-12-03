"""Preserve Excel calculation caches while restoring print/calculation metadata."""
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile
import os
from briefing.common import workbook_path
HELPERS = Path('/Users/seungmin/.codex/plugins/cache/openai-primary-runtime/spreadsheets/26.1130.10127/skills/spreadsheets/container_tools')
h = run_path(str(HELPERS/'set_default_font.py'))
p = workbook_path()
with ZipFile(p) as src:
    changes = h['print_parts'](src, (), (), (), outputs=('Dashboard',), inputs=('Research','Market','News','Economic Calendar','Automation Log'))
    h['set_calculation_defaults'](src, changes)
    # Category labels belong to the left edge, clear of negative bars.
    from lxml import etree as ET
    theme_part='xl/theme/theme1.xml'
    if theme_part in src.namelist():
        theme=ET.fromstring(src.read(theme_part));h['theme_fonts'](theme,'Pretendard')
        changes[theme_part]=ET.tostring(theme,xml_declaration=True,encoding='UTF-8')
    # Equivalent MAX/MIN formulas ignore missing text references directly.
    sheet_part='xl/worksheets/sheet1.xml'
    sheet=ET.fromstring(changes.get(sheet_part,src.read(sheet_part)))
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    for row in range(2,9):
        for col,fn in [('AE','MAX'),('AF','MIN')]:
            cell=sheet.find('.//'+ns+'c[@r="'+col+str(row)+'"]')
            if cell is not None:
                formula=cell.find(ns+'f')
                if formula is not None:formula.text=f'{fn}(0,E{row+17})'
    changes[sheet_part]=ET.tostring(sheet,xml_declaration=True,encoding='UTF-8')
    for part in src.namelist():
        if part.startswith('xl/charts/chart') and part.endswith('.xml'):
            root=ET.fromstring(src.read(part))
            for node in root.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/chart}catAx/{http://schemas.openxmlformats.org/drawingml/2006/chart}tickLblPos'):
                node.set('val','low')
            changes[part]=ET.tostring(root,xml_declaration=True,encoding='UTF-8')
    with ZipFile(p.with_suffix('.tmp'), 'w') as dst:
        for info in src.infolist():
            dst.writestr(info, changes.get(info.filename, src.read(info.filename)))
os.replace(p.with_suffix('.tmp'), p)
print('Restored metadata; Excel formula caches preserved')
