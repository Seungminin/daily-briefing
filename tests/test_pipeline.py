import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
from briefing.common import canonical_url, identity, safe_text
from briefing.validate import validate
from briefing.excel import ingest, table_rows
from briefing import notify, storage


def fixture():
    return {
        "briefing_date": "2026-12-03", "as_of": "2026-12-03T08:30:00+09:00",
        "research": [{"field":"검증용", "title":"TEST ONLY", "summary":"fixture", "difference":"fixture", "relevance":"fixture", "idea":"fixture", "institution":"Test", "type":"논문", "published_date":"2026-12-02", "source_url":"https://example.com/paper", "doi":"10.0000/test", "scores":{"relevance":100,"novelty":80,"recency":90,"applicability":70}}],
        "market": [{"indicator":"US Treasury 2Y", "value":4.25,"previous_value":4.0,"unit":"%", "observed_at":"2026-12-02", "previous_observed_at":"2026-12-01", "source":"Test", "source_url":"https://example.com/rate"}],
        "news": [{"field":"검증용", "title":"TEST ONLY", "summary":"fixture", "market_impact":"fixture", "ai_analysis":"fixture", "source_url":"https://example.com/news", "published_at":"2026-12-02T10:00:00+09:00"}],
        "calendar": [{"event":"TEST ONLY", "region":"US", "event_time":"2026-12-03T22:30:00+09:00", "importance":"High", "source_url":"https://example.com/calendar"}]
    }


class PipelineTests(unittest.TestCase):
    def setUp(self):
        storage_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, 'ROOT', Path(storage_root)))

    def test_market_observations_compare_at_the_precision_both_dates_support(self):
        for previous, current, valid in (
            ('2026-12-01', '2026-12-02T12:00:00+09:00', True),
            ('2026-12-01T23:59:00+09:00', '2026-12-02', True),
            ('2026-12-02', '2026-12-02T12:00:00+09:00', False),
            ('2026-12-02T00:15:00+00:00', '2026-12-02T09:30:00+09:00', True),
            ('2026-12-02T00:30:00+00:00', '2026-12-02T09:15:00+09:00', False),
        ):
            with self.subTest(previous=previous, current=current):
                data = fixture()
                data['market'][0].update(previous_observed_at=previous, observed_at=current)
                if valid:
                    self.assertEqual(validate(data), data)
                else:
                    with self.assertRaisesRegex(ValueError, 'must precede'):
                        validate(data)

    def test_url_and_doi_identity(self):
        self.assertEqual(canonical_url("https://arxiv.org/pdf/2612.00649v2.pdf?utm_source=x"), "https://arxiv.org/abs/2612.00649")
        self.assertEqual(identity({"doi":"https://doi.org/10.123/ABC"}), "doi:10.123/abc")
        self.assertEqual(safe_text("=HYPERLINK(\"https://evil.invalid\")")[:1], "'")

    def test_future_and_old_sources_rejected(self):
        for date in ("2026-12-04", "2026-10-01"):
            data = fixture()
            data["research"][0]["published_date"] = date
            with self.assertRaises(ValueError):
                validate(data)
        data = fixture()
        data["market"][0]["value"] = float("nan")
        with self.assertRaises(ValueError):
            validate(data)

    def test_canonical_rerun_and_cross_date_dedup(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.xlsx"
            data = validate(fixture())
            first = ingest(data, path)
            second = ingest(data, path)
            self.assertEqual(first["added"], {"Research":1,"Market":1,"News":1,"Economic Calendar":1})
            self.assertTrue(all(x==0 for x in second["added"].values()))
            wb = load_workbook(path)
            self.assertEqual(len(table_rows(wb,"Automation Log")),2)
            data = copy.deepcopy(data)
            data["briefing_date"] = "2026-12-04"
            data["as_of"] = "2026-12-04T08:30:00+09:00"
            data["calendar"][0]["event_time"] = "2026-12-04T22:30:00+09:00"
            third = ingest(validate(data),path)
            self.assertEqual(third["added"]["Research"],0)
            self.assertEqual(third["added"]["News"],0)
            self.assertEqual(third["added"]["Market"],1)
            self.assertEqual(len(table_rows(load_workbook(path),"Market")),2)

    def test_measurement_preserved_and_zero_is_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.xlsx"
            ingest(validate(fixture()),path)
            wb=load_workbook(path)
            self.assertIsNone(wb["Automation Log"]["J7"].value)
            wb["Automation Log"]["J7"]=45
            wb["Automation Log"]["K7"]=0
            wb["Automation Log"]["M7"]="직접 측정한 업무"
            wb.save(path)
            ingest(validate(fixture()),path)
            wb=load_workbook(path)
            self.assertEqual(wb["Automation Log"]["J8"].value,45)
            self.assertEqual(wb["Automation Log"]["K8"].value,0)
            self.assertEqual(wb["Automation Log"]["M8"].value,"직접 측정한 업무")
            self.assertEqual(wb["Automation Log"]["L8"].value,'=IF(OR(J8="",K8=""),"",J8-K8)')

    def test_new_release_at_same_provider_url_is_retained(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.xlsx"
            data = fixture()
            ingest(validate(data), path)
            data["news"][0]["published_at"] = "2026-12-03T07:00:00+09:00"
            data["news"][0]["title"] = "NEW RELEASE"
            self.assertEqual(ingest(validate(data), path)["added"]["News"], 1)
            self.assertEqual(ingest(validate(data), path)["added"]["News"], 0)

    def test_failure_audit_is_idempotent_and_unknown_time_is_blank(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.xlsx"
            failures = [{"time":"2026-12-03T08:31:00+09:00", "phase":"ingest", "type":"PermissionError", "message":"Workbook open"}]
            ingest(validate(fixture()), path, failures=failures)
            ingest(validate(fixture()), path, failures=failures)
            logs = table_rows(load_workbook(path), "Automation Log")
            errors = [r for r in logs if r["Run ID"].startswith("error-")]
            self.assertEqual(len(errors), 1)
            self.assertIsNone(errors[0]["Started At"])
            self.assertIsNone(errors[0]["Runtime Seconds"])
            self.assertEqual(errors[0]["Excel Status"], "Failed")

    def test_saved_native_features_and_bp_formula(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"test.xlsx"
            ingest(validate(fixture()),path)
            wb=load_workbook(path)
            self.assertEqual(wb.active.title,"Dashboard")
            self.assertEqual(len(wb.sheetnames),6)
            self.assertEqual(wb["Dashboard"]["D5"].value,"=MAX(tblLog[Briefing Date])")
            self.assertEqual(len(wb["Dashboard"].data_validations.dataValidation),1)
            self.assertIn("FILTER",wb["Dashboard"]["C11"].value)
            self.assertIn("UNIQUE",wb["Dashboard"]["AA6"].value)
            self.assertEqual(wb["Research"]["I7"].hyperlink.target,"https://example.com/paper")
            self.assertIn("*100",wb["Market"]["H7"].value)
            self.assertIsNone(wb["Market"].freeze_panes)
            self.assertIn("tblMarket",wb["Market"].tables)

    def test_delivery_claim_is_not_repeatable_and_ambiguous_stops(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(notify,"ROOT",Path(temp)), patch.object(notify,"config",return_value={"slack_channels":{"research":{"id":"C_TEST_P"},"market":{"id":"C_TEST_N"}}}):
            payload=fixture()
            notify.prepare(payload)
            self.assertTrue(notify.claim("2026-12-03","research")["send"])
            self.assertFalse(notify.claim("2026-12-03","research")["send"])
            notify.uncertain("2026-12-03","research")
            self.assertFalse(notify.claim("2026-12-03","research")["send"])
            notify.acknowledge("2026-12-03","research","https://app.slack.com/archives/C_TEST_P/p123")
            self.assertFalse(notify.claim("2026-12-03","research")["send"])
            self.assertTrue(notify.claim("2026-12-03","market")["send"])
            notify.prepare(payload)
            self.assertEqual([x for x in notify.status("2026-12-03") if x["kind"]=="research"][0]["status"],"sent")


if __name__=="__main__":
    unittest.main()
