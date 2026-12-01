import copy,json,time,uuid
import google.auth
from google.auth.transport.requests import AuthorizedSession
PROJECT='project-29f713e7-8db0-4fdd-a41'; REGION='us-central1'; BUILD_ID='ed3e20c5-3e67-4c55-95d2-cb41cb56c216'
IMAGE=f'{REGION}-docker.pkg.dev/{PROJECT}/deep-search-workflow/app:session-create-fix-v1'
c,_=google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform']); s=AuthorizedSession(c); s.headers.update({'User-Agent':'Codex agent-skills/1.0 (skill:gcloud; plugin:google-cloud-developer)'})
build_url=f'https://cloudbuild.googleapis.com/v1/projects/{PROJECT}/locations/{REGION}/builds/{BUILD_ID}'
while True:
    r=s.get(build_url,timeout=60); r.raise_for_status(); b=r.json(); status=b.get('status','UNKNOWN'); print('build status',status)
    if status in {'SUCCESS','FAILURE','CANCELLED','TIMEOUT','EXPIRED','INTERNAL_ERROR'}: break
    time.sleep(10)
if status!='SUCCESS': print('failure',json.dumps(b.get('failureInfo',{}),ensure_ascii=False)); raise SystemExit('Cloud Build failed')
service_url=f'https://{REGION}-run.googleapis.com/v2/projects/{PROJECT}/locations/{REGION}/services/deep-search-workflow'
r=s.get(service_url,timeout=60); r.raise_for_status(); svc=r.json(); container=copy.deepcopy(svc['template']['containers'][0]); container['image']=IMAGE
r=s.patch(service_url,params={'updateMask':'template.containers'},json={'template':{'containers':[container]}},timeout=60); print('Cloud Run update',r.status_code); r.raise_for_status(); op=r.json(); op_url=f'https://{REGION}-run.googleapis.com/v2/{op["name"]}'
while True:
    time.sleep(5); r=s.get(op_url,timeout=60); r.raise_for_status(); op=r.json()
    if op.get('done'):
        if 'error' in op: raise RuntimeError(json.dumps(op['error'],ensure_ascii=False))
        break
for _ in range(60):
    time.sleep(5); r=s.get(service_url,timeout=60); r.raise_for_status(); svc=r.json()
    if svc.get('latestCreatedRevision')==svc.get('latestReadyRevision'): break
else: raise TimeoutError('revision not ready')
print('revision',svc.get('latestReadyRevision')); print('traffic',json.dumps(svc.get('traffic',[]))); print('image',svc['template']['containers'][0]['image'])
if not any(t.get('type')=='TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST' and t.get('percent')==100 for t in svc.get('traffic',[])): raise RuntimeError('latest revision not at 100 percent')
base=svc['uri'].rstrip('/'); user='session-fix-'+uuid.uuid4().hex[:12]; endpoint=f'{base}/apps/app/users/{user}/sessions'; sid=None
try:
    r=s.post(endpoint,json={'state':{'__session_metadata__':{}}},timeout=60); print('session create HTTP',r.status_code)
    if r.status_code!=200: print(r.text[:1500]); r.raise_for_status()
    data=r.json(); sid=data.get('id'); print('created session id',sid)
    if not sid: raise RuntimeError('no session id returned')
    r=s.get(endpoint,timeout=60); print('session list HTTP',r.status_code); r.raise_for_status()
    if not any(item.get('id')==sid for item in r.json()): raise RuntimeError('session missing from list')
finally:
    if sid:
        r=s.delete(endpoint+'/'+sid,timeout=60); print('test session cleanup HTTP',r.status_code)
        if r.status_code not in {200,204}: print(r.text[:1000])
print('session creation verification complete')
