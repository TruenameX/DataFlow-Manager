"""Disposable TLS PostgreSQL for migration, execution and preview. No default endpoint."""
import os
import sys
import json
from pathlib import Path
from time import sleep
from uuid import uuid4
import psycopg
from remote_stand import docker, HERE
sys.path.insert(0,str(HERE.parent/'v05'))
from tls import write_tls

BASE=HERE.parents[1]/'.secrets'/'pg-v054'
HOST='127.0.0.1'


class Stand:
    def __init__(self,uid):
        assert len(uid)==12 and uid.isalnum()
        self.private=BASE/uid
        self.state=json.loads((self.private/'registry.json').read_text())
        self.port=self.state['port']
        self.ca=str(self.private/'tls/ca.pem')
        self.admin='postgres'
        self.database='dfm054'
        self.version=18
        assert self.port!=5432 and docker('inspect','--format','{{index .Config.Labels "dfm.v054"}}',self.state['container'])==uid

    def connect(self,database,user=None,password=None):
        return psycopg.connect(host=HOST,port=self.port,dbname=database,user=user or self.admin,
            password=password or (self.private/'password').read_text(),autocommit=True,connect_timeout=3,
            sslmode='verify-full',sslrootcert=self.ca,sslcertmode='disable',gssencmode='disable',passfile=os.devnull)

    def env(self):
        return dict(DFM_DB_HOST=HOST,DFM_DB_PORT=str(self.port),DFM_DB_NAME=self.database,DFM_DB_USER='app054',
            DFM_DB_PASSWORD_FILE=str(self.private/'test_password'),DFM_DB_POOL_SIZE='3',DFM_DB_MAX_OVERFLOW='1',
            DFM_DB_POOL_TIMEOUT='5',DFM_DB_CONNECT_TIMEOUT='3',DFM_DB_POOL_PRE_PING='true',
            DFM_DB_POOL_RECYCLE='1800',DFM_DB_ISOLATION_LEVEL='READ COMMITTED')


def create():
    os.umask(0o077)
    uid=uuid4().hex[:12]
    private=BASE/uid
    private.mkdir(parents=True)
    write_tls(private/'tls')
    (private/'password').write_text(uuid4().hex)
    (private/'test_password').write_text(uuid4().hex)
    container=docker('run','-d','--name','dfm054-pg-'+uid,'--label','dfm.v054='+uid,'--memory','512m',
        '-v',str(private/'tls')+':/tls:ro','-v',str(private/'password')+':/password:ro',
        '-e','POSTGRES_PASSWORD_FILE=/password','-p','127.0.0.1::5432','--entrypoint','bash','postgres:18.6-bookworm',
        '-ec','cp /tls/server.* /tmp/ && chown postgres /tmp/server.* && chmod 600 /tmp/server.* && exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/server.pem -c ssl_key_file=/tmp/server.key')
    port=int(docker('port',container,'5432/tcp').split(':')[-1])
    (private/'registry.json').write_text(json.dumps(dict(container=container,port=port,run_id=uid)))
    print('stand',uid,port,flush=True)
    stand=Stand(uid)
    for _ in range(90):
        try:
            with stand.connect('postgres') as conn:
                assert conn.info.server_version//10000==18
                conn.execute("CREATE ROLE app054 LOGIN PASSWORD "+psycopg.sql.Literal((private/'test_password').read_text()).as_string(conn))
                conn.execute('CREATE DATABASE dfm054 OWNER app054')
                return
        except psycopg.OperationalError:sleep(1)
    raise RuntimeError('pg unavailable')


if __name__=='__main__':create()
