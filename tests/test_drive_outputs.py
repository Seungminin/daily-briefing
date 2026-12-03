import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from briefing import common, excel, infographic, notify, runner, storage
from test_pipeline import fixture


class DriveOutputsTests(unittest.TestCase):
    def test_ingest_removes_frozen_panes_from_existing_workbook(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(storage, 'ROOT', Path(tmp)):
            path = Path(tmp) / 'daily.xlsx'
            payload = fixture()
            excel.ingest(payload, path)
            before = load_workbook(path)
            for sheet in before:
                sheet.freeze_panes = 'D8' if sheet.title == 'Dashboard' else 'D7'
            before.save(path)

            excel.ingest(payload, path)
            after = load_workbook(path)
            for sheet in after:
                self.assertIsNone(sheet.freeze_panes, sheet.title)
                self.assertTrue(all(selection.pane is None for selection in sheet.sheet_view.selection))
            self.assertEqual(after['Dashboard']['D5'].font.sz, 20)
            self.assertEqual(after['Dashboard'].data_validations, before['Dashboard'].data_validations)
            self.assertEqual(after['Dashboard']['C11'].value, before['Dashboard']['C11'].value)
            self.assertEqual(excel.table_rows(after, 'Research'), excel.table_rows(before, 'Research'))

    def test_runner_exports_after_excel_and_recovers_after_delivery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(storage, 'ROOT', Path(tmp)):
            root = Path(tmp)
            path = root / 'daily.xlsx'
            payload = fixture()
            excel.ingest(payload, path)
            day = payload['briefing_date']
            common.atomic_json(root / 'data/briefings' / f'{day}.json', payload)
            destination = root / 'research_json'
            with (
                patch.object(runner, 'ROOT', root),
                patch.object(common, 'ROOT', root),
                patch.object(runner, 'workbook_path', return_value=path),
                patch.object(runner, 'now', return_value=datetime.fromisoformat(payload['as_of'])),
                patch.object(runner, 'load_env'),
                patch.object(infographic, 'generate'),
                patch.object(notify, 'status', return_value=[]) as status,
                patch.object(notify, 'prepare') as prepare,
                patch.object(excel, 'ingest') as ingest,
            ):
                ingest.side_effect = OSError('Workbook save failed')
                with self.assertRaisesRegex(OSError, 'Workbook save failed'):
                    runner.run(existing_only=True)
                self.assertFalse(destination.exists())

                ingest.side_effect = None
                ingest.return_value = {'path': str(path), 'added': {}}
                actual_replace = common.os.replace

                def fail_latest(source, target):
                    if Path(target).name == 'latest.json':
                        raise OSError('Sync destination unavailable')
                    return actual_replace(source, target)

                with patch.object(common.os, 'replace', side_effect=fail_latest):
                    self.assertEqual(runner.run(existing_only=True)['research_json'], 'Failed')
                prepare.assert_called_once()
                self.assertTrue((destination / f'{day}.json').is_file())
                self.assertFalse((destination / 'latest.json').exists())

                status.return_value = [{'status': 'sent'}, {'status': 'sent'}]
                ingest.reset_mock()
                result = runner.run(deliver=True)
                self.assertIn('Already sent', result['result'])
                self.assertEqual(result['research_json'], 'Success')
                ingest.assert_not_called()
                prepare.assert_called_once()

            dated = json.loads((destination / f'{day}.json').read_text(encoding='utf-8'))
            latest = json.loads((destination / 'latest.json').read_text(encoding='utf-8'))
            fields = {'title', 'field', 'published_date', 'institution', 'summary',
                      'difference', 'relevance', 'idea', 'source_url'}
            self.assertEqual(dated, {'briefing_date': day, 'research': [
                {key: payload['research'][0][key] for key in fields}]})
            self.assertEqual(latest, dated)

    def test_older_export_does_not_replace_latest(self):
        from briefing.research_export import publish

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'daily.xlsx'
            path.touch()
            oldest = fixture()
            latest = dict(oldest, briefing_date='2026-12-04', research=[])
            publish(latest, path)
            publish(oldest, path)
            folder = path.parent / 'research_json'
            self.assertEqual(json.loads((folder / 'latest.json').read_text(encoding='utf-8')),
                             {'briefing_date': latest['briefing_date'], 'research': []})
            self.assertTrue((folder / '2026-12-03.json').is_file())
