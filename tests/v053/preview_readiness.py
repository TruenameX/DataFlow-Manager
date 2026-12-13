"""Read-only installed preview manifest check, never starts ETL or refreshes metadata."""
import json
from urllib.request import urlopen


def check(reference):
    url=reference['url'];sources={};pipelines={}
    def get(path):
        with urlopen(url+path,timeout=10) as response:return json.load(response)
    assert get('/health')=={'status':'ok'}
    descriptors=get('/api/v1/connectors')
    # Route envelopes are checked without secrets or native query side effects.
    for ident,item in reference['sources'].items():
        source=get('/api/v1/connections/'+item['id'])
        assert source['connector_id']==ident
        assert not any(key in source for key in ('credentials','password','secret_key'))
        sources[ident]={'id':item['id'],'public_dto':'PASS'}
    for ident,pid in reference['pipeline_ids'].items():
        pipeline=get('/api/v1/pipelines/'+pid)
        assert pipeline.get('id')==pid
        pipelines[ident]={'id':pid,'saved_demo':'PASS'}
    return {'status':'PASS','sources':sources,'pipelines':pipelines,'synthetic_only':True,
            'native_refresh_performed':False,'etl_started':False,'protected_resources_touched':False}
