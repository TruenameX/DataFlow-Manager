"""One registry for ports, strict config fields, defaults and authoring hints."""
from copy import deepcopy

FUNCTIONS = {
    'COALESCE': {'min_args':2,'max_args':16,'signature':'compatible T… → T; nullable iff all arguments nullable'},
    'NULLIF': {'min_args':2,'max_args':2,'signature':'comparable T,T → T nullable'},
    'UPPER': {'min_args':1,'max_args':1,'signature':'text → text; strict NULL'},
    'LOWER': {'min_args':1,'max_args':1,'signature':'text → text; strict NULL'},
    'TRIM': {'min_args':1,'max_args':1,'signature':'text → text; strict NULL'},
    'CONCAT': {'min_args':2,'max_args':16,'signature':'text… → text not null; NULL ignored'},
    'SUBSTRING': {'min_args':2,'max_args':3,'signature':'text,integer[,nonnegative integer] → text; strict NULL'},
    'ROUND': {'min_args':1,'max_args':2,'signature':'numeric[,integer scale] → numeric; strict NULL'},
    'ABS': {'min_args':1,'max_args':1,'signature':'numeric → same numeric type; overflow requires runtime validation'},
    'LENGTH': {'min_args':1,'max_args':1,'signature':'text → integer; strict NULL'},
    'DATE_ADD_DAYS': {'min_args':2,'max_args':2,'signature':'date,integer → date; strict NULL'},
    'DATE_DIFF_DAYS': {'min_args':2,'max_args':2,'signature':'date,date → integer; strict NULL'},
    'EXTRACT_YEAR': {'min_args':1,'max_args':1,'signature':'date/timestamp → integer; strict NULL'},
}

# field names are the executable authoring contract, not arbitrary SQL settings.
_SPECS = [
 ('Source',[],{'binding':None,'columns':[]},'Read selected attributes of a saved table/view; no live query'),
 ('Filter',['in'],{'condition':None},'Keep rows where a boolean condition is TRUE; NULL is not TRUE'),
 ('Select',['in'],{'fields':[]},'Project and explicitly rename attributes'),
 ('Transform',['in'],{'fields':[]},'Add computed fields or replace an explicitly selected attribute'),
 ('Cast',['in'],{'fields':[]},'Explicit type conversion; risk is retained as a runtime requirement'),
 ('Constant',['in'],{'fields':[]},'Append typed scalar constants'),
 ('Join',['left','right'],{'join_type':'inner','condition':None},'INNER/LEFT/RIGHT/FULL; duplicate names get left/right prefixes'),
 ('Union',['left','right'],{'mode':'all','fields':[]},'Explicit left/right mapping; ALL preserves duplicates, DISTINCT compares whole output rows'),
 ('Aggregate',['in'],{'group_by':[],'aggregates':[]},'GROUP BY plus COUNT/SUM/AVG/MIN/MAX'),
 ('Sort',['in'],{'fields':[]},'Lexicographic sort with explicit direction and NULL placement'),
 ('Distinct',['in'],{},'Remove duplicate whole rows; no order guarantee'),
 ('Mapping',['in'],{'binding':None,'fields':[]},'Map expressions to a saved target structure'),
 ('Target',['in'],{'binding':None,'mode':None,'conflict_keys':[],'update_columns':[]},'Declarative Append/Upsert intention only; no target statements'),
]
REGISTRY = {name:{'type':name,'label':name,'inputs':inputs,'outputs':[] if name=='Target' else ['out'],
                  'defaults':defaults,'description':description} for name,inputs,defaults,description in _SPECS}
FIELD_KEYS = {
 'Select': {'attribute','name'}, 'Transform':{'id','name','expression','replace'},
 'Cast':{'attribute','to','name'}, 'Constant':{'id','name','data_type','value'},
 'Union':{'id','name','left','right'}, 'Aggregate':{'id','name','function','attribute'},
 'Sort':{'attribute','direction','nulls'}, 'Mapping':{'target','expression'},
}


def registry_data():
    result=deepcopy(list(REGISTRY.values()))
    for node in result:
        properties={}
        for key,value in node['defaults'].items():
            schema={'description':key}
            if key=='binding':schema={'type':['object','null'],'description':'Server-canonical metadata binding'}
            elif key in ('condition',):schema={'type':['object','null'],'description':'Structured expression AST'}
            elif isinstance(value,list):schema={'type':'array','maxItems':1600,'items':{'type':'object'} if key in ('fields','aggregates') else {'type':'string'}}
            elif key=='mode':schema={'type':['string','null'],'enum':['append','upsert','create',None] if node['type']=='Target' else ['all','distinct']}
            elif key=='join_type':schema={'type':'string','enum':['inner','left','right','full']}
            properties[key]=schema
        if node['type']=='Target':properties['load_method']={'type':['string','null'],'enum':['batch','copy','stream_load',None],'description':'Verified native load mechanism; optional, historical defaults unchanged'}
        node['config_schema']={'type':'object','additionalProperties':False,'properties':properties}
    return result


def expression_functions():
    return [{'name':name,**spec} for name,spec in FUNCTIONS.items()]
