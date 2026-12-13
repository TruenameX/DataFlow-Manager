"""Pure routing contract of the owned StarRocks test ingress, not native evidence."""
import importlib.util
from pathlib import Path
import pytest
spec=importlib.util.spec_from_file_location('v053_gateway',Path(__file__).with_name('gateway.py'))
gateway=importlib.util.module_from_spec(spec);spec.loader.exec_module(gateway)


def test_fixed_upstreams_and_explicit_native_paths():
    assert gateway.route('/api/health','synthetic')==(8040,'/api/health','GET')
    assert gateway.route('/api/synthetic/a%20b/_stream_load','synthetic')==(8040,'/api/synthetic/a%20b/_stream_load','PUT')
    assert gateway.route('/api/synthetic/get_load_state?label=dfm_abc_1','synthetic')==(8030,'/api/synthetic/get_load_state?label=dfm_abc_1','GET')
    assert gateway.MAX_BODY==8*1024**2 and gateway.MAX_RESPONSE==65536


@pytest.mark.parametrize('path',['http://evil/api/health','//evil/api/health','/api/health?redirect=evil',
    '/api/userdata/t/_stream_load','/api/synthetic/%2f..%2fother/_stream_load',
    '/api/synthetic/%252f..%252fother/_stream_load','/api/synthetic/../_stream_load',
    '/api/synthetic/get_load_state?label=other','/api/synthetic/get_load_state?label=dfm_a&host=evil',
    '/api/synthetic/get_load_state?label=dfm_a&label=dfm_b','/api/synthetic/t/_stream_load?redirect=evil'])
def test_no_arbitrary_endpoint_path_query_or_label(path):
    with pytest.raises(ValueError):gateway.route(path,'synthetic')
