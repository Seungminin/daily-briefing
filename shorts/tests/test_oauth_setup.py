import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from shorts_agent.youtube_oauth import issue_token


INSTALLED = {'installed': {'client_id': 'test-id', 'client_secret': 'test-secret',
                           'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                           'token_uri': 'https://oauth2.googleapis.com/token'}}


class DesktopOAuthTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.client = self.root / 'client.json'
        self.client.write_text(json.dumps(INSTALLED), encoding='utf-8')
        self.output = self.root / 'youtube-upload.env'
        self.factory = Mock()

    def test_writes_only_workflow_credentials_after_desktop_consent(self):
        flow = self.factory.return_value
        flow.run_local_server.return_value = SimpleNamespace(refresh_token='test-refresh', token='access-token')
        issue_token(self.client, self.output, self.factory)
        self.factory.assert_called_once_with(INSTALLED, scopes=['https://www.googleapis.com/auth/youtube.upload'],
                                             autogenerate_code_verifier=True)
        options = flow.run_local_server.call_args.kwargs
        self.assertEqual(options['host'], '127.0.0.1')
        self.assertEqual(options['port'], 0)
        self.assertIn('consent', options['prompt'])
        self.assertEqual(options['access_type'], 'offline')
        self.assertIsNone(options['authorization_prompt_message'])
        self.assertEqual(self.output.read_text(encoding='utf-8'),
                         'YOUTUBE_CLIENT_ID=test-id\nYOUTUBE_CLIENT_SECRET=test-secret\n'
                         'YOUTUBE_REFRESH_TOKEN=test-refresh\n')

    def test_refuses_overwrite_and_does_not_write_without_token(self):
        self.factory.return_value.run_local_server.return_value = SimpleNamespace(refresh_token=None)
        with self.assertRaisesRegex(ValueError, 'refresh token'):
            issue_token(self.client, self.output, self.factory)
        self.assertFalse(self.output.exists())
        self.factory.reset_mock()
        self.output.write_text('old', encoding='utf-8')
        with self.assertRaises(FileExistsError):
            issue_token(self.client, self.output, self.factory)
        self.factory.assert_not_called()
        self.assertEqual(self.output.read_text(encoding='utf-8'), 'old')

    def test_web_client_cannot_start_this_flow(self):
        self.client.write_text(json.dumps({'web': INSTALLED['installed']}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Desktop app'):
            issue_token(self.client, self.output, self.factory)
        self.factory.assert_not_called()
