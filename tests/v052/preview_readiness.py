"""Read-only smoke of the active managed preview; never runs/checks remote ETL."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener,ProxyHandler,Request

ROOT=Path(__file__).resolve().parents[2]


def check(reference=None):
    reference=reference or json.loads((ROOT/'tests/v052/preview-reference.json').read_text())
    url=reference['url'];parsed=urlsplit(url)
    if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or parsed.port is None or parsed.port==5432 or parsed.username or parsed.password or parsed.path not in ('','/') or parsed.query or parsed.fragment:
        raise RuntimeError('PREVIEW_URL_IDENTITY')
    opener=build_opener(ProxyHandler({}))
    def get(path):
        with opener.open(Request(url+path),timeout=10) as response:return json.load(response)
    if get('/health')!={'status':'ok'} or not get('/api/v1/execution/capabilities')['enabled']:raise RuntimeError('PREVIEW_NOT_READY')
    descriptors={item['connector_id']:item for item in get('/api/v1/connectors')}
    expected={'postgresql','clickhouse','s3',*reference['selected_relational_connectors']}
    if set(reference['sources'])!=expected:raise RuntimeError('PREVIEW_SOURCE_SET')
    sources=[]
    for ident,item in reference['sources'].items():
        if not descriptors[ident]['driver_available']:raise RuntimeError('PREVIEW_DRIVER_UNAVAILABLE')
        row=get('/api/v1/connections/'+item['id'])
        if row['connector_id']!=ident or not row['read_enabled']:raise RuntimeError('PREVIEW_SOURCE_IDENTITY')
        if any(name in row for name in ('credentials','password','password_encrypted','token','fernet_key')):raise RuntimeError('PREVIEW_PUBLIC_SECRET_FIELDS')
        snapshot=get('/api/v1/connector-snapshots/'+item['snapshot'])
        if snapshot['source_id']!=item['id']:raise RuntimeError('PREVIEW_SNAPSHOT_IDENTITY')
        sources.append({'connector':ident,'id':item['id'],'snapshot':item['snapshot'],'offline_metadata':True})
    pipelines=[]
    for ident,pipeline in reference['pipeline_ids'].items():
        draft=get('/api/v1/pipelines/'+pipeline);get('/api/v1/pipelines/'+pipeline+'/versions/2')
        pipelines.append({'connector':ident,'id':pipeline,'name':draft['name'],'saved_version':2})
    return {'status':'PASS','url':url,'profile':reference['profile'],'sources':sources,'pipelines':pipelines,
        'health':'ok','execution_enabled':True,'read_only_http_smoke':True,'synthetic_only':True,
        'owner_ui_acceptance_claimed':False,'protected_resources_touched':False}


if __name__=='__main__':
    try:
        result=check();(ROOT/'tests/v052/preview-readiness.json').write_text(json.dumps(result,indent=2)+'\n')
        print('PASS preview health / '+str(len(result['sources']))+' Source types / '+str(len(result['pipelines']))+' saved version2 demos')
    except Exception:
        print('PREVIEW_READINESS_FAILED');raise SystemExit(1)
