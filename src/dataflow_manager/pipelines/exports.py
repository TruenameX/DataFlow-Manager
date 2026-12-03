"""Non-executable definition/documentation exports; XML escaping is mandatory."""
from html import escape
import json
import re


def export_pipeline(value, format):
    if format == 'json':
        payload = {'format_version':1,'name':value['name'],'description':value['description'],
                   'definition':value['definition'],'layout':value['layout'],
                   'binding_policy':'Import requires explicit saved-metadata remapping'}
        return json.dumps(payload,ensure_ascii=False,indent=2), 'application/json', 'json'
    if format == 'markdown':
        def safe(text):
            return re.sub(r'([\\`*_{}\[\]()#!])', r'\\\1', escape(str(text))).replace('|','&#124;').replace('\n','<br>')
        lines = ['# '+safe(value['name']),'',safe(value['description']),'',
                 'Declarative specification only; ETL and SQL are not executed.','',
                 '| Node | Type | Label |','| --- | --- | --- |']
        lines += [f"| {safe(n['id'])} | {safe(n['type'])} | {safe(n['label'])} |" for n in value['definition']['nodes']]
        return '\n'.join(lines), 'text/markdown', 'md'
    # Deliberately static SVG: no scripts, embedded HTML, external links or fonts.
    nodes = value['definition']['nodes']
    positions = value.get('layout',{}).get('nodes',{})
    coords = {n['id']:(max(0,min(4000,positions.get(n['id'],{}).get('x',(i%5)*240))),
                       max(0,min(4000,positions.get(n['id'],{}).get('y',(i//5)*100)))) for i,n in enumerate(nodes)}
    width=max((x+220 for x,y in coords.values()),default=600)+20
    height=max((y+80 for x,y in coords.values()),default=200)+20
    lines=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img"><title>Pipeline graph</title>']
    for e in value['definition']['edges']:
        if e['source'] in coords and e['target'] in coords:
            x,y=coords[e['source']];a,b=coords[e['target']]
            lines.append(f'<path d="M {x+210} {y+35} L {a} {b+35}" stroke="#64748b" fill="none"/>')
    for n in nodes:
        x,y=coords[n['id']]
        label=escape(n['label'][:26])
        lines.append(f'<g><rect x="{x}" y="{y}" width="210" height="70" rx="6" fill="#f8fafc" stroke="#0d9488"/><text x="{x+12}" y="{y+28}" font-family="sans-serif" font-size="16" fill="#243447">{label}</text><text x="{x+12}" y="{y+52}" font-family="sans-serif" font-size="14" fill="#64748b">{escape(n["type"])}</text></g>')
    return ''.join(lines)+'</svg>', 'image/svg+xml', 'svg'


def compare_versions(left,right):
    result=[]
    for section,key in (('nodes','id'),('edges','id')):
        a={x[key]:x for x in left['definition'][section]}
        b={x[key]:x for x in right['definition'][section]}
        for identifier in sorted(a.keys()|b.keys()):
            status='added' if identifier not in a else 'removed' if identifier not in b else 'unchanged' if a[identifier]==b[identifier] else 'modified'
            result.append({'section':section,'id':identifier,'status':status})
    return {'left':left['number'],'right':right['number'],'items':result,
            'counts':{status:sum(i['status']==status for i in result) for status in ('added','removed','modified','unchanged')},
            'layout_changed':left['layout']!=right['layout']}
