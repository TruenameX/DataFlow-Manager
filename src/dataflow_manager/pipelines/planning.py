"""Deterministic logical handoff. No physical runtime or optimizer is implied."""
from copy import deepcopy
from .definition import parse_definition


def logical_plan(definition,validation):
    graph=parse_definition(definition)
    if not validation['structural_valid']:return {'format_version':1,'ready':False,'operations':[],'runtime_checks':deepcopy(validation['runtime_checks']),'execution_supported':False}
    nodes={n['id']:n for n in graph['nodes']};operations=[]
    for ident in validation['order']:
        node=nodes[ident];edges=sorted((e for e in graph['edges'] if e['target']==ident),key=lambda e:(e['target_port'],e['source']))
        operations.append({'id':ident,'type':node['type'],'dependencies':[{'operation':e['source'],'output':e['source_port'],'input':e['target_port']} for e in edges],'input_schemas':{e['target_port']:deepcopy(validation['schemas'][e['source']]) for e in edges},'output_schema':deepcopy(validation['schemas'][ident]),'parameters':deepcopy(node['config'])})
    return {'format_version':1,'ready':True,'operations':operations,'runtime_checks':deepcopy(validation['runtime_checks']),'execution_supported':False,'semantics':'Structural specification; runtime value checks and a future execution engine are required.','ordering':'Sort applies at its operation; Join, Union, Aggregate and Distinct do not preserve input ordering.'}
