"""Outbound-only gateway control. Only operator-defined profiles are addressable."""

import http.client
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import time
import tomllib

from dataflow_manager.security.network_policy import resolve_destination, NetworkPolicyDenied, DnsResolutionError
from .domain import ExecutionError
from .backends import distributed_plan, resource_block

VERSION = '4.3.0'
PROTOCOL = 1
GATEWAY = '0.5.7-dev.0'
OPS = ['Source','Select','Mapping','Filter','Cast','Join','Aggregate']
METRICS = ('stages','tasks','executors','input_rows','output_rows','input_bytes','output_bytes',
           'shuffle_read','shuffle_write','spill','elapsed_ms')


def check(value, code='execution_unavailable'):
    if not value:
        raise ExecutionError(code)


def private_file(path):
    p = Path(path)
    st = p.lstat()
    check(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode)
          and st.st_uid==os.getuid() and st.st_nlink==1 and not st.st_mode & 0o077
          and 0<st.st_size<=65536)
    return p


def profiles():
    location = os.environ.get('DATAFLOW_SPARK_PROFILES')
    if not location:
        return {}
    try:
        table = tomllib.loads(private_file(location).read_text())['clusters']
        check(isinstance(table,dict) and len(table)<=16)
        for name,c in table.items():
            check(re.fullmatch('[a-z][a-z0-9_-]{0,47}',name))
            check(set(c)=={'host','port','revision','artifact','ca','certificate','key'})
            check(type(c['host']) is str and str(IPv4Address(c['host']))==c['host'] and c['port']==8443)
            check(type(c['revision']) is int and 0<c['revision']<2**31)
            check(re.fullmatch('[0-9a-f]{64}',c['artifact']))
        return table
    except Exception:
        raise ExecutionError('execution_unavailable') from None


def identity(name,c):
    return dict(cluster=name,protocol=PROTOCOL,spark=VERSION,gateway=GATEWAY,
                revision=c['revision'],artifact=c['artifact'],endpoint=f"https://{c['host']}:8443")


def observe(data,operation):
    check(data['operation']==operation and data['state'] in
          ('REGISTERED','ACCEPTED','RUNNING','CANCEL_REQUESTED','CANCELLED','FAILED','UNKNOWN','SUCCEEDED'))
    out = {'operation':operation,'state':data['state'],'observed_at':int(time.time())}
    cancelled=data.get('delivery_cancelled')
    check(cancelled is None or type(cancelled) is bool)
    out['delivery_cancelled']=cancelled
    for key in ('updated','revision'):
        value=data.get(key)
        check(value is None or type(value) is int and 0<=value<2**53)
        out[key]=value
    out['freshness']='unknown' if out['updated'] is None else (
        'current' if 0<=out['observed_at']-out['updated']<=15 else 'stale')
    if 'cleanup' in data:
        check(data['cleanup'] in ('CONFIRMED','PENDING'))
        check(data['cleanup']!='CONFIRMED' or data['state'] in ('SUCCEEDED','CANCELLED','FAILED'))
        out['cleanup']=data['cleanup']
    for key in ('application_id','job_id','spark_job_id','stage_id','executor_id','task_id'):
        value = data.get(key)
        check(value is None or re.fullmatch('[A-Za-z0-9_-]{1,96}',value))
        out[key] = value
    for key in METRICS:
        value = data.get(key)
        check(value is None or type(value) is int and 0<=value<2**63)
        out[key] = str(value) if value is not None else None
    return out


class SparkBackend:
    def __init__(self,name,policy):
        c = profiles().get(name)
        check(c is not None,'network_policy_denied')
        self.name,self.c,self.policy = name,c,policy

    @classmethod
    def from_registered(cls,name,policy,configuration):
        client=cls.__new__(cls)
        client.name,client.c,client.policy=name,configuration,policy
        return client

    def identity(self):
        return identity(self.name,self.c)

    def call(self,path,method='GET',*,body=b'',headers='',binary=False):
        c = self.c
        try:
            dest = resolve_destination(self.policy,c['host'],c['port'])
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.load_verify_locations(cafile=str(private_file(c['ca'])))
            ctx.load_cert_chain(str(private_file(c['certificate'])),str(private_file(c['key'])),password=b'')
            with socket.create_connection((dest.hostaddr,dest.port),timeout=4) as raw:
                check(raw.getpeername()[0]==dest.hostaddr,'network_policy_denied')
                with ctx.wrap_socket(raw,server_hostname=dest.host) as tls:
                    tls.sendall(f'{method} /v1/{path} HTTP/1.1\r\nHost: {dest.host}:8443\r\nConnection: close\r\nContent-Length: {len(body)}\r\n{headers}\r\n'.encode('ascii'))
                    if body:tls.sendall(body)
                    with http.client.HTTPResponse(tls) as response:
                        response.begin()
                        check(response.status==200 and response.length is not None and 0<response.length<=(8388608 if binary else 1048576))
                        if binary:
                            check(response.getheader('X-Operation')==path.split('/')[1])
                            return response.read()
                        payload = json.loads(response.read())
                        check(payload['identity']==self.identity() and type(payload['identity']['protocol']) is int and type(payload['identity']['revision']) is int)
                        return payload
        except (ssl.SSLError,):
            raise ExecutionError('tls_error') from None
        except (NetworkPolicyDenied,DnsResolutionError):
            raise ExecutionError('network_policy_denied') from None
        except ExecutionError:
            raise
        except Exception:
            raise ExecutionError('execution_unavailable') from None

    def capabilities(self):
        response = self.call('capabilities')
        check(response.get('operations')==OPS and response.get('submission') is False,'unsupported_profile')
        return dict(identity=self.identity(),operations=OPS,submission=False,checked_at=int(time.time()),blocked=resource_block())

    def validate(self,frozen,limits=None):
        return distributed_plan(frozen,self.identity(),limits)

    def prepare(self,plan):
        check(plan['plan']['engine']==self.identity(),'source_changed')
        self.capabilities()
        check(not resource_block(plan['plan']['limits']),'resource_limit')

    def submit(self,operation,fingerprint):
        # Owner approved the engineering budget only. No infrastructure admission.
        raise ExecutionError('resource_limit')

    def status(self,operation):
        check(re.fullmatch('[0-9a-f]{32}',operation),'invalid_request')
        return observe(self.call('jobs/'+operation),operation)

    progress = metrics = status

    def close_missing(self,operation,expected):
        check(re.fullmatch('[0-9a-f]{32}',operation) and re.fullmatch('[0-9a-f]{64}',expected),'invalid_request')
        data=self.call('jobs/'+operation+'/close-missing/'+expected,'POST')
        check(data.get('digest')==expected,'source_changed')
        return observe(data,operation)

    def recover(self,operation,expected=None):
        check(re.fullmatch('[0-9a-f]{32}',operation),'invalid_request')
        data=self.call('jobs/'+operation)
        check(expected is None or data.get('digest')==expected,'source_changed')
        return observe(data,operation)

    def cancel(self,operation):
        check(re.fullmatch('[0-9a-f]{32}',operation),'invalid_request')
        return observe(self.call('jobs/'+operation+'/cancel','POST'),operation)

    def result(self,operation):
        # A status poll alone is never permission to fetch rows.
        check(self.status(operation)['state']=='SUCCEEDED','recovery_required')
        raise ExecutionError('resource_limit')

    def reconcile(self,operation):
        return self.status(operation)

    def classify_error(self,error):
        return error.code if isinstance(error,ExecutionError) else 'execution_unavailable'


class ContractTransport:
    """Wire codec used by the isolated contract harness. Not selectable via API or profile."""
    def __init__(self,client):
        self.client=client
        self.store=self
        self.digests={}

    def request(self,key,verb,**payload):
        check(re.fullmatch('[a-f0-9]{32}',key),'invalid_request')
        body=json.dumps(payload,allow_nan=False,separators=(',',':')).encode()
        check(len(body)<=1048576,'resource_limit')
        try:
            return self.client.call(f'jobs/{key}/{verb}','POST',body=body)['value']
        except ExecutionError as error:
            if error.code=='execution_unavailable' and verb=='submit':
                raise ConnectionError from None
            raise

    def register(self,key,plan,expected):
        row=self.request(key,'register',plan=plan,digest=expected)
        check(row['operation']==key and row['digest']==expected)
        self.digests[key]=expected
        return row

    def reserve(self,key,slot,manifest):
        self.request(key,'reserve',slot=slot,manifest=manifest)

    def put(self,key,slot,n,data):
        check(key in self.digests and re.fullmatch('in-[0-9]{1,2}',slot) and type(n) is int and 0<=n<4096)
        check(0<len(data)<=8388608)
        return self.client.call(f'jobs/{key}/put','POST',body=data,headers=f'X-Slot: {slot}\r\nX-Number: {n}\r\n')

    def submit(self,key,fp,intent):
        check(self.digests[key]==fp)
        return self.request(key,'submit',digest=fp,intent=intent)

    def status(self,key):
        check(key in self.digests)
        row=self.client.call('jobs/'+key)
        check(row['operation']==key and row['digest']==self.digests[key])
        return row

    def cancel(self,key):
        return self.client.cancel(key)

    def result(self,key,fp):
        return self.request(key,'result',digest=fp)

    def block(self,key,fp,n):
        check(self.digests[key]==fp)
        return self.get(key,'out',n)

    def get(self,key,slot,n):
        check(slot=='out' and key in self.digests)
        body=json.dumps(dict(number=n,digest=self.digests[key])).encode()
        return self.client.call(f'jobs/{key}/block','POST',body=body,binary=True)

    def claim_delivery(self,key,fp,seal):
        self.request(key,'claim',digest=fp,seal=seal)
