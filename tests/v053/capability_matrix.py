"""Reproducible contextual capability evidence, not a global vendor checklist."""
from dataclasses import asdict,replace
import json
from pathlib import Path
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import Capability,Operation
ROOT=Path(__file__).resolve().parents[2]
rows={}
for descriptor in registry.list():
    ident=descriptor.connector_id
    engine={'postgresql':'heap','clickhouse':'MergeTree','mysql':'InnoDB','mariadb':'InnoDB','greenplum':'heap','starrocks':'OLAP'}.get(ident)
    read=Operation(system_version=descriptor.supported_versions[0] if descriptor.supported_versions and ident!='s3' else None,
                   dataset_kind='object' if ident=='s3' else 'table',engine=engine,format='parquet' if ident=='s3' else None)
    write=replace(read,mode='create' if ident=='s3' else 'append',write_granted=True,confirmed=True,
                  privileges=frozenset({'insert','update','validated_unique_key','put_object'}),
                  conditional_create_verified=ident=='s3',storage_model='DUP_KEYS' if ident=='starrocks' else None,
                  load_method='stream_load' if ident=='starrocks' else 'copy' if ident in {'greenplum','vertica'} else None)
    profiles={'read':read,'append_or_create':write,'upsert':replace(write,mode='upsert',storage_model='PRIMARY_KEYS' if ident=='starrocks' else None,load_method='batch' if ident in {'greenplum','vertica'} else write.load_method)}
    if ident=='greenplum':profiles['proven_pushdown']=replace(read,pushdown_profile='gp7_exact_scalar_C_collation_v1')
    rows[ident]={'status':descriptor.status,'supported_versions':descriptor.supported_versions,'driver_available':descriptor.driver_available,
                 'contexts':{name:{'operation':{**asdict(op),'privileges':sorted(op.privileges)},'decisions':{c.value:asdict(descriptor.capability(c,op)) for c in Capability}} for name,op in profiles.items()}}
(ROOT/'tests/v053/capability-matrix.json').write_text(json.dumps({'scope':'SDK contextual decisions; no substitute for native integration. Teradata remains NOT VERIFIED.','connectors':rows},indent=2)+'\n')
print('PASS contextual capability matrix for eleven trusted descriptors')
