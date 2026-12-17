import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from openpyxl import load_workbook
from test_pipeline import fixture
from briefing import common, storage, notify, bot, runner
from briefing.excel import ingest, _load


class OperationsTests(unittest.TestCase):
    def test_literal_env_and_native_path(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True):
            env=Path(temp)/'.env';env.write_text('SLACK_PAPER_ID=C_TEST\nBRIEFING_WORKBOOK_PATH="'+temp+'/My Drive/daily.xlsx"\nLITERAL=$(do_not_run)\n',encoding='utf-8')
            common.load_env(env)
            self.assertEqual(os.environ['LITERAL'],'$(do_not_run)')
            self.assertEqual(common.workbook_path(),Path(temp)/'My Drive/daily.xlsx')
            self.assertEqual(common.config()['slack_channels']['research']['id'],'C_TEST')

    def test_lock_rejects_overlapping_process(self):
        import subprocess,sys
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'operation.lock'
            with common.file_lock(p):
                result=subprocess.run([sys.executable,'-c','from briefing.common import file_lock\nimport sys\nwith file_lock(sys.argv[1]): pass',str(p)],capture_output=True)
                self.assertNotEqual(result.returncode,0)
            with common.file_lock(p):pass

    def test_drive_missing_never_creates_empty_workbook(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{'BRIEFING_WORKBOOK_PATH':str(Path(temp)/'Drive/daily.xlsx')}):
            with self.assertRaisesRegex(RuntimeError,'unavailable'):
                ingest(fixture())
            self.assertFalse((Path(temp)/'Drive/daily.xlsx').exists())

    def test_save_detects_concurrent_edit_and_retains_bytes(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(storage,'ROOT',Path(temp)),patch.dict(os.environ,{'BRIEFING_WORKBOOK_PATH':''}):
            path=Path(temp)/'workbook.xlsx';ingest(fixture(),path)
            wb=_load(path)
            path.write_bytes(b'Concurrent editor data')
            with self.assertRaisesRegex(RuntimeError,'changed since read'):storage.save(wb,path)
            self.assertEqual(path.read_bytes(),b'Concurrent editor data')

    def test_backup_and_formula_history_preserved(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(storage,'ROOT',Path(temp)),patch.dict(os.environ,{'BRIEFING_WORKBOOK_PATH':''}):
            path=Path(temp)/'workbook.xlsx';ingest(fixture(),path);old=path.read_bytes();digest=storage.fingerprint(path)
            p=fixture();p['briefing_date']='2026-12-04';p['as_of']='2026-12-04T08:30:00+09:00';p['calendar']=[];ingest(p,path)
            self.assertEqual((Path(temp)/'outputs/backups'/(digest+'.xlsx')).read_bytes(),old)
            wb=load_workbook(path)
            self.assertEqual(wb.sheetnames,['Dashboard','Research','Market','News','Economic Calendar','Automation Log'])
            self.assertTrue(all(c.font.sz>=18 for s in wb for row in s for c in row if c.value is not None))
            self.assertEqual(json.loads((Path(temp)/'state/workbook-sync.json').read_text())['cloud_sync'],'Unverified')

    def test_excel_lock_and_sync_conflict_refuse_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'daily.xlsx';lock=path.parent/'~$daily.xlsx';lock.touch()
            with self.assertRaisesRegex(RuntimeError,'open in Excel'):storage.preflight(path)
            lock.unlink();(path.parent/'daily (conflicted copy).xlsx').touch()
            with self.assertRaisesRegex(RuntimeError,'sync conflict'):storage.preflight(path)

    def test_bot_success_and_timeout_never_resend(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(notify,'ROOT',Path(temp)),patch.object(bot,'ROOT',Path(temp)),patch.object(notify,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}),patch.object(bot,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}),patch.object(bot,'Client') as client:
            notify.prepare(fixture());api=client.return_value
            api.verify.return_value={'bot_id':'B_TEST'}
            api.post.return_value={'api':'chat.postMessage','channel':'P','ts':'1.0001','receipt':'slack-api:chat.postMessage:1.0001'}
            api.call.return_value={'permalink':'https://app.slack.com/archives/P/p10001'}
            self.assertTrue(bot.send('2026-12-03','research')['sent'])
            self.assertEqual(bot.send('2026-12-03','research')['status'],'sent')
            self.assertEqual(api.post.call_count,1)
            api.post.side_effect=bot.SlackError('chat.postMessage: transport failure (TimeoutError)')
            with self.assertRaises(bot.SlackError):bot.send('2026-12-03','market')
            self.assertEqual(bot.send('2026-12-03','market')['status'],'uncertain')
            self.assertEqual(api.post.call_count,2)

    def test_bot_destination_change_stops_before_post(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(notify,'ROOT',Path(temp)),patch.object(bot,'ROOT',Path(temp)),patch.object(notify,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}),patch.object(bot,'config',return_value={'slack_channels':{'research':{'id':'DIFFERENT'}}}),patch.object(bot,'Client') as client:
            notify.prepare(fixture());client.return_value.verify.return_value={}
            with self.assertRaisesRegex(bot.SlackError,'destination'):bot.send('2026-12-03','research')
            client.return_value.post.assert_not_called()
            self.assertEqual(notify.claim('2026-12-03','research')['status'],'uncertain')

    def test_ai_never_receives_tokens_and_cannot_rewrite_market(self):
        with patch.dict(os.environ,{'SLACK_BOT_TOKEN':'hidden','ANTHROPIC_API_KEY':'hidden','PATH':'path'}):
            env=runner.claude_environment();self.assertNotIn('SLACK_BOT_TOKEN',env);self.assertNotIn('ANTHROPIC_API_KEY',env)
        raw={'briefing_date':fixture()['briefing_date'],'as_of':fixture()['as_of'],'market':fixture()['market'],'collection_errors':[]}
        ed={k:fixture()[k] for k in ('research','news','calendar')};ed['market']=[{'value':999}]
        self.assertEqual(runner.assemble(raw,ed,raw['as_of'])['market'],raw['market'])

    def test_bot_api_form_endpoints_and_secret_redaction(self):
        with patch.dict(os.environ,{'SLACK_BOT_TOKEN':'xoxb-test-secret'}),patch('urllib.request.urlopen') as urlopen:
            response=urlopen.return_value.__enter__.return_value
            response.read.return_value=b'{"ok":true}'
            bot.Client().call('files.getUploadURLExternal',filename='test.png',length=4)
            req=urlopen.call_args.args[0]
            self.assertIn(b'filename=test.png',req.data)
            urlopen.side_effect=TimeoutError('xoxb-test-secret')
            with self.assertRaises(bot.SlackError) as raised:bot.Client().call('chat.postMessage')
            self.assertNotIn('secret',str(raised.exception))

if __name__=='__main__':unittest.main()

class MigrationTests(unittest.TestCase):
    def test_bundle_checksums_secret_exclusion_and_existing_data_guard(self):
        from scripts import runtime_bundle
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            root=Path(source);dest=Path(target);workbook=root/'original.xlsx';ingest(fixture(),workbook)
            (root/'.env').write_text('SLACK_BOT_TOKEN=NEVER_EXPORT')
            (root/'data/briefings').mkdir(parents=True);(root/'data/briefings/date.json').write_text('{"sample":1}')
            payload = fixture()
            day = payload['briefing_date']
            channels = {'research': {'id': 'P'}, 'market': {'id': 'N'}}
            with patch.object(notify, 'ROOT', root), patch.object(notify, 'config', return_value={'slack_channels': channels}):
                notify.prepare(payload)
                notify.claim(day, 'research')
                notify.acknowledge(day, 'research', 'https://example.slack.com/archives/P/p1')
                original_deliveries = notify.status(day)
            bundle=root/'runtime.zip'
            with patch.object(common,'ROOT',root),patch.object(runtime_bundle,'ROOT',root),patch.object(runtime_bundle,'workbook_path',return_value=workbook):
                report=runtime_bundle.export(bundle)
            self.assertFalse(report['secrets_included'])
            import zipfile
            with zipfile.ZipFile(bundle) as z:
                self.assertFalse(any('.env' in n for n in z.namelist()))
                self.assertNotIn(b'NEVER_EXPORT',b''.join(z.read(n) for n in z.namelist()))
            with patch.object(common,'ROOT',dest),patch.object(runtime_bundle,'ROOT',dest),patch.object(runtime_bundle,'workbook_path',return_value=dest/'daily.xlsx'):
                runtime_bundle.restore(bundle);runtime_bundle.restore(bundle)
                self.assertEqual(workbook.read_bytes(),(dest/'daily.xlsx').read_bytes())
                with patch.object(notify, 'ROOT', dest):
                    self.assertEqual(notify.status(day), original_deliveries)
                    self.assertFalse(notify.claim(day, 'research')['send'])
                (dest/'daily.xlsx').write_bytes(b'Do not overwrite')
                with self.assertRaisesRegex(RuntimeError,'differs'):runtime_bundle.restore(bundle)
                self.assertEqual((dest/'daily.xlsx').read_bytes(),b'Do not overwrite')

    def test_usage_and_login_failures_are_distinct(self):
        self.assertEqual(runner.claude_error('Usage limit reached'),'usage_limit')
        self.assertEqual(runner.claude_error('x',401),'authentication')
        self.assertEqual(runner.claude_error('Please log in'),'authentication')
        self.assertEqual(runner.claude_error('boom'),'claude_exec_failed')

    def test_frozen_snapshot_pipeline_then_duplicate_skip(self):
        from briefing import excel,infographic
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            root=Path(temp);p=fixture()
            (root/'data/briefings').mkdir(parents=True)
            (root/'data/briefings/2026-12-03.json').write_text(json.dumps(p),encoding='utf-8')
            path=root/'daily.xlsx';ingest(p,path)
            for module in (runner,notify,bot,infographic,common):stack.enter_context(patch.object(module,'ROOT',root))
            stack.enter_context(patch.dict(os.environ,{'BRIEFING_WORKBOOK_PATH':''}))
            stack.enter_context(patch.object(common,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}))
            stack.enter_context(patch.object(notify,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}))
            stack.enter_context(patch.object(bot,'config',return_value={'slack_channels':{'research':{'id':'P'},'market':{'id':'N'}}}))
            stack.enter_context(patch.object(runner,'workbook_path',return_value=path))
            stack.enter_context(patch.object(excel,'workbook_path',return_value=path))
            stack.enter_context(patch.object(runner,'now',return_value=common.dt.datetime.fromisoformat(p['as_of'])))
            client=stack.enter_context(patch.object(bot,'Client')).return_value
            client.verify.return_value={'bot_id':'B_TEST'}
            client.post.return_value={'api':'chat.postMessage','channel':'P','ts':'1','receipt':'slack-api:chat.postMessage:1'}
            client.upload.return_value={'api':'files.completeUploadExternal','channel':'N','file_id':'F1','receipt':'https://app.slack.com/files/U/F1','ts':None}
            client.call.return_value={'permalink':'https://app.slack.com/archives/P/p1'}
            ai=stack.enter_context(patch.object(runner,'editorial',side_effect=AssertionError('Frozen day must not spend AI usage')))
            def render(payload):
                folder=root/'outputs/infographics/2026-12-03';folder.mkdir(parents=True)
                (folder/'market.png').write_bytes(b'PNG test only')
                common.atomic_json(folder/'audit.json',{'digest':infographic.model(payload)['digest']})
            stack.enter_context(patch.object(infographic,'generate',side_effect=render))
            result=runner.run(deliver=True)
            self.assertEqual(result['slack'],'Success');self.assertEqual(result['added']['Research'],0)
            self.assertEqual(client.upload.call_count,1)
            result=runner.run(deliver=True)
            self.assertIn('Already sent',result['result']);self.assertEqual(client.upload.call_count,1);ai.assert_not_called()
