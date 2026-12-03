"""Pure comparison, safe exports and explicitly reconstructed DDL."""
import copy
import csv
import io
import json


def key(obj):
    return (obj['schema'],obj['kind'],obj['name'])


def compare_objects(left, right):
    if left.get('columns_complete') is False or right.get('columns_complete') is False:
        return {'status':'unknown','changed_fields':[],'reason':'partial_attributes'}
    fields = ['kind','columns','constraints','indexes','sequence','category',
              'base_type','not_null','default','enum_labels','comment','definition','partition_key']
    changed = [f for f in fields if left.get(f)!=right.get(f)]
    return {'status':'modified' if changed else 'unchanged','changed_fields':changed}


def compare_snapshots(left, right):
    a = {key(o):o for o in left['objects']}
    b = {key(o):o for o in right['objects']}
    result = []
    for k in sorted(a.keys() | b.keys()):
        value = {'schema':k[0],'kind':k[1],'name':k[2]}
        if k not in a or k not in b:
            missing = left if k not in a else right
            proof = {'schema':k[0],'kind':k[1]} in missing.get('absence_proof',[])
            if (proof or missing['completeness']=='complete') and k[0] in missing['scope']:
                value.update(status='added' if k not in a else 'removed',changed_fields=[])
            else:
                value.update(status='unknown',changed_fields=[],reason='scope_or_visibility')
        else:
            value.update(compare_objects(a[k],b[k]))
        result.append(value)
    return result


SENSITIVE = {'comment','default','definition','partition_key','enum_labels'}


def without_sensitive(value):
    if isinstance(value,dict):
        return {k:without_sensitive(v) for k,v in value.items() if k not in SENSITIVE}
    if isinstance(value,list):
        return [without_sensitive(v) for v in value]
    return value


def csv_cell(value):
    value = '' if value is None else str(value)
    if value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')):
        return "'"+value
    return value


def export(payload, format, include_sensitive=False):
    value = copy.deepcopy(payload) if include_sensitive else without_sensitive(payload)
    if format=='json':
        return json.dumps(value,ensure_ascii=False,indent=2), 'application/json'
    rows = []
    for obj in value['objects']:
        columns = obj.get('columns') or [{}]
        for column in columns:
            row = [obj['schema'],obj['name'],obj['kind'],column.get('ordinal',''),
                   column.get('name',''),column.get('data_type',''),column.get('nullable','')]
            if include_sensitive:
                row += [column.get('default',''),column.get('comment',obj.get('comment',''))]
            rows.append(row)
    header = ['schema','object','kind','ordinal','column','data_type','nullable']
    if include_sensitive:
        header += ['default','comment']
    if format=='csv':
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows([[csv_cell(c) for c in r] for r in rows])
        return stream.getvalue(), 'text/csv; charset=utf-8'
    if format=='markdown':
        def escape(v):
            return str('' if v is None else v).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;').replace('|','\\|').replace('`','\\`').replace('\r',' ').replace('\n',' ')
        lines = ['# Metadata snapshot','',
                 'Catalog structure only. Definitions may be reconstructed; visibility is limited.',
                 '', '| '+' | '.join(header)+' |','| '+' | '.join(['---']*len(header))+' |']
        lines += ['| '+' | '.join(escape(c) for c in r)+' |' for r in rows]
        return '\n'.join(lines)+'\n','text/markdown; charset=utf-8'
    raise ValueError('unsupported_export')


def quote(name):
    return '"'+name.replace('"','""')+'"'


def ddl(obj):
    path = quote(obj['schema'])+'.'+quote(obj['name'])
    prefix = '-- Generated from available catalog metadata; incomplete reconstruction, not the original CREATE script.\n'
    if obj['kind'] in ('view','materialized_view') and obj.get('definition'):
        kind = 'MATERIALIZED VIEW' if obj['kind']=='materialized_view' else 'VIEW'
        return prefix+f'CREATE {kind} {path} AS\n'+obj['definition'].rstrip(';')+';'
    if obj['kind'] in ('table','partitioned_table'):
        values = []
        for c in obj.get('columns',[]):
            line = quote(c['name'])+' '+c['data_type']
            if c.get('identity'):
                line += ' GENERATED '+('ALWAYS' if c['identity']=='a' else 'BY DEFAULT')+' AS IDENTITY'
            elif c.get('generated'):
                line += ' GENERATED ALWAYS AS ('+str(c.get('default') or '')+') '+('VIRTUAL' if c['generated']=='v' else 'STORED')
            elif c.get('default') is not None:
                line += ' DEFAULT '+c['default']
            if not c.get('nullable',True):
                line += ' NOT NULL'
            values.append(line)
        for constraint in obj.get('constraints',[]):
            values.append('CONSTRAINT '+quote(constraint['name'])+' '+constraint['definition'])
        return prefix+'CREATE TABLE '+path+' (\n  '+',\n  '.join(values)+'\n);\n-- Partitioning, storage, ownership, privileges and other details may be omitted.'
    return prefix+'-- No complete CREATE definition available for this object.'
