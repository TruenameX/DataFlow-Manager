"""Offline ST06 preflight. Synthetic schema, generated file set and control signals only."""
from pathlib import Path
import runpy
import tempfile
import sys
import time
import subprocess
from uuid import uuid4
from datetime import datetime,timezone

def main():
    here=Path(__file__).resolve().parent
    ctrl=runpy.run_path(str(here/'session.py'))
    p,tree,recovery,sources=ctrl['load']()
    compile(ctrl['BOOT'],'bootstrap','exec')
    demo=runpy.run_path(str(here/'demo.py'))
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        base=Path(tmp)
        p.validate(base/'runtime')
        tree.prepare(base,base/'runtime',p.SITE,p.DEPS,time.monotonic()+120,sources['tree'].encode())
        sys.path.extend([str(base/'runtime/src'),str(base/'runtime/deps')])
        from dataflow_manager.pipelines.bindings import excerpt
        from dataflow_manager.pipelines.validation import validate_definition
        from dataflow_manager.connectors.formats import write_batch,REGISTRY
        import pyarrow as pa
        batch=pa.record_batch({'id':[1,2,3],'name':['alpha','002',None]})
        for fmt in REGISTRY:write_batch(base/('people.'+fmt),batch,fmt)
        sid=uuid4()
        snap=uuid4()
        def binding(name,cols,index,target=False):
            obj=dict(kind='table',schema='etl',name=name,columns=[
                dict(name=k,data_type=t,ordinal=i+1,nullable=i>0) for i,(k,t) in enumerate(cols)])
            return excerpt(uuid4() if target else sid,datetime.now(timezone.utc),uuid4() if target else snap,index,obj)
        left=binding('orders',[('id','integer'),('qty','integer')],0)
        right=binding('groups_demo',[('id','integer'),('category','text')],1)
        out=binding('result',[('category','text'),('total','bigint'),('n','bigint')],0,True)
        graph=demo['all_nodes'](left,right,out)
        verdict=validate_definition(graph)
        assert verdict['structural_valid'] and not any(i['severity']=='ERROR' for i in verdict['issues']),verdict['issues']
        assert len(graph['nodes'])==14 and len({node['type'] for node in graph['nodes']})==13
        for cancel in (False,True):
            if cancel:
                (base/'open').touch(exist_ok=False)
            proc=subprocess.Popen([sys.executable,'-ISB','-c','import time;time.sleep(5)' if cancel else 'pass'],env={})
            try:
                tree.supervise(base,proc,time.monotonic()+10,lambda:cancel)
                assert not cancel
            except InterruptedError:
                assert cancel
            assert proc.poll() is not None and not (base/'open').exists()
    print('PASS: profile, isolated assets, seven file writers, 14 nodes / 13 component types, supervisor exit and cancellation')

if __name__=='__main__':main()
