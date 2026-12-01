import copy, io, json, pathlib, tarfile, time, urllib.parse, uuid
import google.auth
from google.auth.transport.requests import AuthorizedSession
PROJECT='project-29f713e7-8db0-4fdd-a41'; REGION='us-central1'; BUCKET=f'{PROJECT}_cloudbuild'
IMAGE=f'{REGION}-docker.pkg.dev/{PROJECT}/deep-search-workflow/app:session-create-fix-v1'
credentials,_=google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
session=AuthorizedSession(credentials); session.headers.update({'User-Agent':'Codex agent-skills/1.0 (skill:gcloud; plugin:google-cloud-developer)'})
root=pathlib.Path.cwd(); archive=io.BytesIO()
with tarfile.open(fileobj=archive,mode='w:gz') as tar:
    for name in ('Dockerfile','pyproject.toml','uv.lock'): tar.add(root/name,arcname=name)
    for path in sorted((root/'app').rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts and path.name!='.env': tar.add(path,arcname=path.relative_to(root).as_posix())
archive_bytes=archive.getvalue(); object_name=f'session-create-fix/{uuid.uuid4().hex}.tar.gz'
upload_url='https://storage.googleapis.com/upload/storage/v1/b/'+urllib.parse.quote(BUCKET,safe='')+'/o'
upload=session.post(upload_url,params={'uploadType':'media','name':object_name},data=archive_bytes,headers={'Content-Type':'application/gzip'},timeout=120)
print('source upload',upload.status_code,'bytes',len(archive_bytes)); upload.raise_for_status()
build_url=f'https://cloudbuild.googleapis.com/v1/projects/{PROJECT}/locations/{REGION}/builds'
build_body={'source':{'storageSource':{'bucket':BUCKET,'object':object_name}},'steps':[{'name':'gcr.io/cloud-builders/docker','args':['build','-t',IMAGE,'.']},{'name':'gcr.io/cloud-builders/docker','args':['push',IMAGE]}],'images':[IMAGE],'options':{'logging':'CLOUD_LOGGING_ONLY'},'timeout':'1800s'}
created=session.post(build_url,json=build_body,timeout=60); print('build request',created.status_code); created.raise_for_status(); build=created.json(); build_id=build['id']; print('build id',build_id)
build_status_url=f'{build_url}/{build_id}'
while True:
    time.sleep(10); current=session.get(build_status_url,timeout=60); current.raise_for_status(); build=current.json(); status=build.get('status','UNKNOWN'); print('build status',status)
    if status in {'SUCCESS','FAILURE','CANCELLED','TIMEOUT','EXPIRED','INTERNAL_ERROR'}: break
if status!='SUCCESS': print('build failure detail',json.dumps(build.get('failureInfo',{}),ensure_ascii=False)); raise SystemExit('Cloud Build did not succeed')
service_url=f'https://{REGION}-run.googleapis.com/v2/projects/{PROJECT}/locations/{REGION}/services/deep-search-workflow'
current_response=session.get(service_url,timeout=60); current_response.raise_for_status(); service_data=current_response.json()
container=copy.deepcopy(service_data['template']['containers'][0]); container['image']=IMAGE
patch=session.patch(service_url,params={'updateMask':'template.containers'},json={'template':{'containers':[container]}},timeout=60); print('Cloud Run update',patch.status_code); patch.raise_for_status()
operation=patch.json(); operation_url=f'https://{REGION}-run.googleapis.com/v2/{operation["name"]}'
while True:
    time.sleep(5); op_response=session.get(operation_url,timeout=60); op_response.raise_for_status(); operation=op_response.json()
    if operation.get('done'):
        if 'error' in operation: raise RuntimeError(json.dumps(operation['error'],ensure_ascii=False))
        break
for _ in range(60):
    time.sleep(5); verify=session.get(service_url,timeout=60); verify.raise_for_status(); service_data=verify.json()
    if service_data.get('latestReadyRevision')==service_data.get('latestCreatedRevision'): break
else: raise TimeoutError('New Cloud Run revision did not become ready')
print('revision',service_data.get('latestReadyRevision')); print('traffic',json.dumps(service_data.get('traffic',[]))); print('deployed image',service_data.get('template',{}).get('containers',[{}])[0].get('image'))
if not any(t.get('type')=='TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST' and t.get('percent')==100 for t in service_data.get('traffic',[])): raise RuntimeError('Latest Cloud Run revision does not have 100% traffic')
app_url=service_data['uri'].rstrip('/'); user_id='session-fix-'+uuid.uuid4().hex[:12]; create_url=f'{app_url}/apps/app/users/{user_id}/sessions'
response=session.post(create_url,json={'state':{'__session_metadata__':{}}},timeout=60); print('session create HTTP',response.status_code)
if response.status_code!=200: print('session create response',response.text[:1500]); response.raise_for_status()
session_data=response.json(); session_id=session_data.get('id')
if not session_id: raise RuntimeError('Session API returned no session id')
print('created session id',session_id)
listed=session.get(f'{app_url}/apps/app/users/{user_id}/sessions',timeout=60); print('session list HTTP',listed.status_code); listed.raise_for_status()
if not any(item.get('id')==session_id for item in listed.json()): raise RuntimeError('Created session was not returned by the session list API')
deleted=session.delete(f'{create_url}/{session_id}',timeout=60); print('test session cleanup HTTP',deleted.status_code)
if deleted.status_code not in {200,204}: print('cleanup response',deleted.text[:1000]); deleted.raise_for_status()
print('session creation verification complete')
