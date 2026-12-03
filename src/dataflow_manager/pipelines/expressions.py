"""Pure inference for the closed expression AST; expressions are never executed."""
from .registry import FUNCTIONS
from .types import NUMERIC, TEXT, TEMPORAL, INT_BITS, common_type, compatibility, literal_type, parse_type


class ExpressionError(ValueError):
    def __init__(self,code):self.code=code;super().__init__(code)


def infer_expression(expr,scopes,runtime=None):
    runtime=runtime if runtime is not None else []
    def fail(code):raise ExpressionError(code)
    def out(t,n=False):return {'data_type':t,'nullable':n}
    def require(value,allowed):
        if parse_type(value['data_type']).base not in allowed:fail('EXPRESSION_TYPE')
    def risk(code):
        if code not in runtime:runtime.append(code)
    def visit(e):
        if not e:fail('EXPRESSION_INCOMPLETE')
        k=e['kind']
        if k=='attribute':
            attrs=scopes.get(e.get('input','in'),[])
            a=next((a for a in attrs if a['id']==e.get('id')),None)
            if a is None:fail('ATTRIBUTE_MISSING')
            return out(a['data_type'],a['nullable'])
        if k=='literal':
            if 'value' not in e or not literal_type(e.get('data_type'),e.get('value')):fail('LITERAL_INVALID')
            return out(e['data_type'],e['value'] is None)
        if k=='cast':
            a=visit(e.get('arg'));t=e.get('to')
            if not parse_type(t).known:fail('CAST_TYPE_UNSUPPORTED')
            c=compatibility(a['data_type'],t)
            if not t or c['compatibility']=='impossible':fail('CAST_IMPOSSIBLE')
            for code in c['checks']:risk(code)
            return out(t,a['nullable'])
        if k=='unary':
            a=visit(e.get('arg'));op=e['op']
            if op in ('is_null','is_not_null'):return out('boolean')
            require(a,{'boolean'} if op=='not' else NUMERIC)
            if op=='neg' and parse_type(a['data_type']).base in INT_BITS:risk('INTEGER_OVERFLOW')
            return a
        if k=='binary':
            a=visit(e.get('left'));b=visit(e.get('right'));op=e['op'];nullable=a['nullable'] or b['nullable']
            if op in ('and','or'):
                require(a,{'boolean'});require(b,{'boolean'});return out('boolean',nullable)
            t=common_type([a['data_type'],b['data_type']])
            if t is None:fail('EXPRESSION_TYPE')
            if op in ('=','!=','<','<=','>','>='):
                if parse_type(t).base in ('json','jsonb','bytea') or not parse_type(t).known:fail('COMPARISON_UNSUPPORTED')
                return out('boolean',nullable)
            require(a,NUMERIC);require(b,NUMERIC)
            base=parse_type(t).base
            if op=='%' and base in ('real','double precision'):fail('MODULO_TYPE_UNSUPPORTED')
            if op in ('/','%'):risk('DIVISION_BY_ZERO')
            if base in INT_BITS:risk('INTEGER_OVERFLOW')
            elif base=='numeric':
                # PostgreSQL arithmetic does not retain an operand's numeric typmod.
                # E.g. numeric(5,2) + numeric(5,2) may need four integer digits.
                t='numeric';risk('NUMERIC_PRECISION_OVERFLOW')
            elif base in ('real','double precision'):risk('NUMERIC_PRECISION_OVERFLOW')
            return out(t,nullable)
        if k=='case':
            cases=e.get('cases',[])
            if not cases:fail('EXPRESSION_INCOMPLETE')
            values=[]
            for case in cases:
                require(visit(case.get('when')),{'boolean'});values.append(visit(case.get('then')))
            if e.get('else') is not None:values.append(visit(e['else']))
            t=common_type([v['data_type'] for v in values])
            if t is None:fail('EXPRESSION_TYPE')
            return out(t,any(v['nullable'] for v in values) or e.get('else') is None)
        name=e['name'];args=[visit(a) for a in e.get('args',[])];minimum,maximum=FUNCTIONS[name]['min_args'],FUNCTIONS[name]['max_args']
        if not minimum<=len(args)<=maximum:fail('FUNCTION_ARGUMENTS')
        nullable=any(a['nullable'] for a in args)
        if name in ('COALESCE','NULLIF'):
            t=common_type([a['data_type'] for a in args])
            if t is None:fail('EXPRESSION_TYPE')
            return out(t,all(a['nullable'] for a in args) if name=='COALESCE' else True)
        if name in ('UPPER','LOWER','TRIM','LENGTH','SUBSTRING'):
            require(args[0],TEXT)
            for a in args[1:]:require(a,set(INT_BITS))
            if name=='SUBSTRING' and len(args)==3:
                last=e['args'][2]
                if last.get('kind')=='literal' and last.get('value') is not None and last['value']<0:fail('SUBSTRING_LENGTH_INVALID')
                risk('SUBSTRING_LENGTH_CHECK')
            return out('integer' if name=='LENGTH' else 'text',nullable)
        if name=='CONCAT':
            for a in args:require(a,TEXT|NUMERIC|{'boolean','uuid'})
            return out('text',False)
        if name in ('ROUND','ABS'):
            require(args[0],NUMERIC)
            if len(args)==2:
                require(args[1],set(INT_BITS))
                if parse_type(args[0]['data_type']).base in ('real','double precision'):fail('FUNCTION_ARGUMENTS')
            base=parse_type(args[0]['data_type']).base
            if name=='ABS' and base in INT_BITS:risk('INTEGER_OVERFLOW')
            if name=='ROUND':
                # ROUND can increase integer digits or choose a dynamic scale. Its
                # result cannot inherit a constrained operand's precision/scale.
                risk('NUMERIC_PRECISION_OVERFLOW')
                return out('double precision' if base in ('real','double precision') or base in INT_BITS and len(args)==1 else 'numeric',nullable)
            return out(args[0]['data_type'],nullable)
        if name=='EXTRACT_YEAR':require(args[0],TEMPORAL-{'interval','time without time zone','time with time zone'});return out('integer',nullable)
        if name=='DATE_ADD_DAYS':
            require(args[0],{'date'});require(args[1],set(INT_BITS));risk('DATE_RANGE_CHECK');return out('date',nullable)
        if name=='DATE_DIFF_DAYS':
            for a in args:require(a,{'date'})
            return out('integer',nullable)
        fail('FUNCTION_UNKNOWN')
    return visit(expr)
