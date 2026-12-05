"""One-time Desktop OAuth consent for the YouTube upload scope."""
import json
import os
import sys
from pathlib import Path


UPLOAD_SCOPE = 'https://www.googleapis.com/auth/youtube.upload'


def issue_token(client_file, output_file, make_flow):
    if output_file.exists():
        raise FileExistsError('The private credential file already exists')
    document = json.loads(client_file.read_text(encoding='utf-8-sig'))
    client = document.get('installed')
    if not isinstance(client, dict) or 'web' in document:
        raise ValueError('Use a Google Desktop app OAuth client')
    if (client.get('auth_uri') not in ('https://accounts.google.com/o/oauth2/auth',
                                      'https://accounts.google.com/o/oauth2/v2/auth')
            or client.get('token_uri') != 'https://oauth2.googleapis.com/token'):
        raise ValueError('Unexpected Google OAuth endpoint')
    flow = make_flow(document, scopes=[UPLOAD_SCOPE], autogenerate_code_verifier=True)
    credentials = flow.run_local_server(
        host='127.0.0.1', port=0, open_browser=True, timeout_seconds=300,
        authorization_prompt_message=None,
        success_message='OAuth response received. You can return to the server terminal.',
        access_type='offline', prompt='consent select_account',
    )
    if not credentials.refresh_token:
        raise ValueError('Google did not return a refresh token')
    values = {'YOUTUBE_CLIENT_ID': client.get('client_id'),
              'YOUTUBE_CLIENT_SECRET': client.get('client_secret'),
              'YOUTUBE_REFRESH_TOKEN': credentials.refresh_token}
    if any(not isinstance(value, str) or not value or '\n' in value or '\r' in value
           for value in values.values()):
        raise ValueError('OAuth response does not contain the expected credentials')
    with output_file.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(''.join(f'{key}={value}\n' for key, value in values.items()))
        stream.flush()
        os.fsync(stream.fileno())


def main():
    private = Path(os.environ['LOCALAPPDATA']) / 'AI-Research-Shorts' / 'secrets'
    source = private / 'youtube-oauth-client.json'
    output = private / 'youtube-upload.env'
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not source.is_file():
            raise FileNotFoundError
        print('Opening Google OAuth in the browser. Approve using the intended YouTube channel account.',
              flush=True)
        issue_token(source, output, InstalledAppFlow.from_client_config)
    except FileExistsError:
        print('The private OAuth output already exists.', file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError, ImportError) as error:
        print(f'OAuth setup did not finish ({type(error).__name__}).', file=sys.stderr)
        return 1
    except Exception as error:
        code = getattr(error, 'error', '')
        if code in {'access_denied', 'invalid_grant', 'invalid_client', 'redirect_uri_mismatch'}:
            print(f'Google OAuth returned {code}.', file=sys.stderr)
        else:
            print(f'Google OAuth did not finish ({type(error).__name__}).', file=sys.stderr)
        return 1
    print(f'YouTube refresh credentials saved to {output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
