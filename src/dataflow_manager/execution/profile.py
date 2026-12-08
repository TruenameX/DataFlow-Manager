"""Fail-closed physical scalar profile; no approximate numeric fallback."""
from decimal import Decimal,InvalidOperation
from dataflow_manager.pipelines.types import parse_type,compatibility,INT_BITS
from .domain import ExecutionError

BASES={'boolean','smallint','integer','bigint','numeric','text','character varying','date','timestamp without time zone','timestamp with time zone'}


def supported(value,*,source=False):
    t=parse_type(value)
    if not t.known or t.base not in BASES:raise ExecutionError('unsupported_profile')
    if t.base=='numeric' and t.precision is not None:
        if not 0<=t.scale<=12 or t.precision>38:raise ExecutionError('unsupported_profile')
        if source and (t.precision>18 or t.scale>6):raise ExecutionError('unsupported_profile')
    if source and t.base=='numeric' and t.precision is None:raise ExecutionError('unsupported_profile')
    return t


def local_type(value,literal=None):
    t=supported(value)
    if t.base=='numeric':
        p,s=t.precision,t.scale
        if p is None:
            if literal is None:raise ExecutionError('unsupported_profile')
            try:
                d=Decimal(str(literal))
                if not d.is_finite():raise ValueError
                s=max(0,-d.as_tuple().exponent);p=max(1,len(d.as_tuple().digits)+max(0,d.as_tuple().exponent),s)
            except (InvalidOperation,ValueError):raise ExecutionError('unsupported_profile') from None
        if p>38 or s>12:raise ExecutionError('unsupported_profile')
        return f'DECIMAL({p},{s})'
    if t.base in ('text','character varying'):return 'VARCHAR'
    if t.base.startswith('timestamp'):return 'TIMESTAMP'
    return t.base.upper()


def check_cast(before,after,*,local=False):
    a,b=supported(before),supported(after)
    if a.base=='numeric' and b.base in INT_BITS:raise ExecutionError('unsupported_profile')
    if a.base in ('text','character varying') and b.precision is not None and (b.base=='numeric' or b.base.startswith('timestamp')):
        raise ExecutionError('unsupported_profile')
    checks=compatibility(before,after)['checks']
    # Unknown values must never be silently truncated/rounded by an implicit
    # mapping or a narrow typmod cast. Explicit ROUND remains available.
    forbidden={'STRING_LENGTH','NUMERIC_PRECISION_SCALE','TEMPORAL_PRECISION','TEMPORAL_TIMEZONE_OR_PRECISION','TRAILING_SPACE_SEMANTICS'}
    if set(checks)&forbidden:raise ExecutionError('unsupported_profile')
    if local and (a.base!=b.base and not (a.base in INT_BITS and b.base in INT_BITS)):
        raise ExecutionError('unsupported_profile')


def check_expression(expr,inputs,*,local=False):
    from dataflow_manager.pipelines.expressions import infer_expression
    def visit(e):
        kind=e['kind']
        supported(infer_expression(e,inputs)['data_type'])
        if kind=='attribute':
            supported(infer_expression(e,inputs)['data_type'])
        elif kind=='literal':
            supported(e['data_type'])
            if parse_type(e['data_type']).base=='numeric' and type(e['value']) is float:raise ExecutionError('unsupported_profile')
            if local:
                local_type(e['data_type'],e['value'])
                if isinstance(e['value'],str) and not e['value'].isascii():raise ExecutionError('unsupported_profile')
        elif kind=='cast':
            before=infer_expression(e['arg'],inputs)['data_type'];check_cast(before,e['to'],local=local);visit(e['arg'])
        elif kind=='binary':
            if local and e['op'] in ('/','%','+','-','*'):
                a=parse_type(infer_expression(e['left'],inputs)['data_type']);b=parse_type(infer_expression(e['right'],inputs)['data_type'])
                # Integer operators have an exact PG counterpart. Decimal
                # arithmetic currently executes in PostgreSQL pushdown only.
                if a.base not in INT_BITS or b.base not in INT_BITS:raise ExecutionError('unsupported_profile')
            visit(e['left']);visit(e['right'])
        elif kind=='unary':visit(e['arg'])
        elif kind=='case':
            for case in e['cases']:visit(case['when']);visit(case['then'])
            if e.get('else'):visit(e['else'])
        elif kind=='call':
            if local and e['name']=='CONCAT' and any(parse_type(infer_expression(a,inputs)['data_type']).base=='boolean' for a in e['args']):
                # PostgreSQL CONCAT uses boolout (t/f); Duck uses true/false.
                raise ExecutionError('unsupported_profile')
            if local and e['name']=='SUBSTRING':
                for i,arg in enumerate(e['args'][1:]):
                    if arg.get('kind')!='literal' or type(arg.get('value')) is not int or arg['value']<(1 if i==0 else 0):raise ExecutionError('unsupported_profile')
            if local and e['name']=='ROUND' and len(e['args'])>1:
                arg=e['args'][1]
                if arg.get('kind')!='literal' or type(arg.get('value')) is not int or not 0<=arg['value']<=6:raise ExecutionError('unsupported_profile')
            for arg in e['args']:visit(arg)
        else:raise ExecutionError('invalid_expression')
    visit(expr)


def check_node(node,inputs,schemas,*,local=False):
    kind=node['type'];cfg=node['config']
    for attrs in inputs.values():
        for attr in attrs:supported(attr['data_type'])
    for attr in schemas:supported(attr['data_type'])
    if kind=='Source':
        for c in cfg['binding']['columns']:
            if c['id'] in cfg['columns']:supported(c['data_type'],source=cfg['binding'].get('format_version')!=2)
    if kind=='Aggregate' and local and any(f['function']=='avg' for f in cfg['aggregates']):raise ExecutionError('unsupported_profile')
    if kind=='Union' and local:
        for a in schemas:local_type(a['data_type'])
    if kind=='Cast':
        attrs={a['id']:a for a in inputs['in']}
        for f in cfg['fields']:check_cast(attrs[f['attribute']]['data_type'],f['to'],local=local)
    if cfg.get('condition'):check_expression(cfg['condition'],inputs,local=local)
    for f in cfg.get('fields',[]):
        if f.get('expression'):check_expression(f['expression'],inputs,local=local)
    if kind=='Constant':
        for f in cfg['fields']:check_expression({'kind':'literal','data_type':f['data_type'],'value':f['value']},inputs,local=local)
