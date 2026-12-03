"""Upload a generated PNG to the exact temporary URL from Slack Plugin."""
import os,sys,urllib.request,urllib.parse
from pathlib import Path
url=os.environ.get('BRIEFING_UPLOAD_URL','')
p=urllib.parse.urlsplit(url)
if p.scheme!='https' or p.hostname!='files.slack.com' or not p.path.startswith('/upload/'):
 raise SystemExit('Expected exact Slack external upload URL in BRIEFING_UPLOAD_URL')
data=Path(sys.argv[1]).read_bytes()
request=urllib.request.Request(url,data=data,headers={'Content-Type':'image/png','Content-Length':str(len(data))},method='POST')
try:
 with urllib.request.urlopen(request,timeout=45) as response:
  print('Upload HTTP',response.status)
except Exception as exc:
 print('Upload response uncertain:',type(exc).__name__)
 raise SystemExit(1)
