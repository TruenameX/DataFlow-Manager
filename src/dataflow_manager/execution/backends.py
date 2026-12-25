"""Backend boundary. A remote plan never contains SQL, connection options or paths."""
from typing import Protocol
from .domain import ExecutionError, Limits, digest
from .planner import physical_plan
from dataflow_manager.pipelines.types import parse_type


class Backend(Protocol):
    def identity(self): ...
    def capabilities(self): ...
    def validate(self, frozen, limits=None): ...
    def prepare(self, plan): ...
    def submit(self, operation, fingerprint): ...
    def status(self, operation): ...
    def progress(self, operation): ...
    def cancel(self, operation): ...
    def result(self, operation): ...
    def metrics(self, operation): ...
    def classify_error(self, error): ...
    def recover(self, operation): ...
    def reconcile(self, operation): ...


class LocalBackend:
    """Local lifecycle remains owned by ExecutionController."""
    def __init__(self, controller, strategy='auto'):
        self.controller = controller
        self.strategy = strategy

    def identity(self):
        return {'engine':'local','runtime':'duckdb-2.0.1','protocol':1}

    def capabilities(self):
        return {'strategies':['auto','postgres','local']}

    def validate(self, frozen, limits=None):
        return physical_plan(frozen["definition"],frozen["logical_plan"],limits=limits,strategy=self.strategy)

    def prepare(self, *args):
        return self.controller.prepare(*args)

    def submit(self, *args):
        return self.controller.launch(*args)

    def status(self, operation):
        return self.controller.db('read',operation)

    async def metrics(self, operation):
        return (await self.status(operation))['metrics']

    def cancel(self, operation):
        return self.controller.cancel(operation)

    def reconcile(self, *args):
        return self.controller.resolve(*args)

    def classify_error(self, error):
        return error.code if isinstance(error,ExecutionError) else 'execution_failed'

    progress = metrics
    result = recover = status


def require(condition):
    if not condition:
        raise ExecutionError('unsupported_profile')


def scalar(attr):
    name = parse_type(attr['data_type']).base
    require(name in ('integer','bigint','boolean','text'))
    return [name,attr['nullable']]


def position(attrs, key):
    indexes = [i for i,a in enumerate(attrs) if a['id']==key]
    require(len(indexes)==1)
    return indexes[0]


def predicate(expr, attrs):
    op = expr.get('op')
    if op=='and' and expr['kind']=='binary':
        return [op,predicate(expr['left'],attrs),predicate(expr['right'],attrs)]
    unary = op in ('is_null','is_not_null')
    require((unary and expr['kind']=='unary') or
            (expr['kind']=='binary' and op in ('=','!=','<','>','<=','>=')))
    left = expr['arg' if unary else 'left']
    require(left['kind']=='attribute' and left.get('input','in')=='in')
    i = position(attrs,left['id'])
    if unary:
        return [op,i]
    right = expr['right']
    require(right['kind']=='literal' and type(right['value']) is int)
    base = scalar(attrs[i])[0]
    require(base in ('integer','bigint') and parse_type(right['data_type']).base==base)
    bound = 2**(31 if base=='integer' else 63)
    require(-bound<=right['value']<bound)
    return [op,i,right['value']]


class IncompatibleNode(ExecutionError):
    def __init__(self,node):
        super().__init__('unsupported_profile')
        self.node = node


def compile_steps(graph, plan):
    nodes = {n['id']:n for n in graph['nodes']}
    if len(plan['targets'])>1:
        raise IncompatibleNode(plan['targets'][1]['node_id'])
    require(len(plan['targets'])==1)
    target = plan['targets'][0]
    if target['mode']!='append' or target['binding'].get('format_version',1)!=1:
        raise IncompatibleNode(target['node_id'])
    steps, indexes, sources = [], {}, []
    for stage in plan['stages']:
        key = stage['id']
        try:
            node = nodes[key]
            kind, cfg = node['type'], node['config']
            ports = {e['target_port']:e['source'] for e in graph['edges'] if e['target']==key}
            order = [] if kind=='Source' else ['left','right'] if kind=='Join' else ['in']
            parents = [indexes[ports[p]] for p in order]
            attrs = plan['schemas'][ports[order[0]]] if order else []
            schema = [scalar(a) for a in stage['output_schema']]
            args = []
            if kind=='Source':
                binding = cfg['binding']
                require(binding.get('format_version',1)==1 or
                        (binding.get('connector_id')=='local_fs' and binding.get('format')=='parquet'
                         and 'file_spec' in binding and 'lakehouse_spec' not in binding['file_spec']))
                sources.append(binding['source_id'])
            elif kind=='Join':
                expr = cfg['condition']
                require(cfg['join_type']=='inner' and expr['kind']=='binary' and expr['op']=='=')
                pair = {a.get('input'):a for a in (expr['left'],expr['right']) if a['kind']=='attribute'}
                require(set(pair)==set(order))
                for port in order:
                    columns = plan['schemas'][ports[port]]
                    args.append(position(columns,pair[port]['id']))
                left,right = [steps[p]['schema'][i][0] for p,i in zip(parents,args)]
                require(left==right and left in ('integer','bigint') and parents[0]!=parents[1])
            elif kind=='Filter':
                args = predicate(cfg['condition'],attrs)
            elif kind=='Cast':
                for field in cfg['fields']:
                    i = position(attrs,field['attribute'])
                    require(scalar(attrs[i])[0]=='integer' and parse_type(field['to']).base=='bigint' and i not in args)
                    args.append(i)
            elif kind=='Aggregate':
                groups = [position(attrs,k) for k in cfg['group_by']]
                require(groups and all(scalar(attrs[i])[0] in ('integer','bigint') for i in groups))
                require(cfg['aggregates'] and all(f['function']=='count' for f in cfg['aggregates']))
                args = [groups,[position(attrs,f['attribute']) if f.get('attribute') else -1 for f in cfg['aggregates']]]
            elif kind in ('Select','Mapping'):
                for field in cfg['fields']:
                    if kind=='Mapping':
                        expr = field['expression']
                        require(expr['kind']=='attribute' and expr.get('input','in')=='in')
                        i = position(attrs,expr['id'])
                        src,dst = scalar(attrs[i]),schema[len(args)]
                        require(src[0]==dst[0] and (not src[1] or dst[1]))
                    else:
                        i = position(attrs,field['attribute'])
                    args.append(i)
            else:
                raise ExecutionError('unsupported_profile')
            indexes[key] = len(steps)
            steps.append(dict(op=kind,parents=parents,args=args,schema=schema))
        except (ExecutionError,KeyError,ValueError,TypeError,IndexError):
            raise IncompatibleNode(key) from None
    require(1<=len(sources)<=2 and steps and indexes[target['mapping_node']]==len(steps)-1)
    return steps,sources


def distributed_plan(frozen, identity, limits=None):
    graph = frozen['definition']
    # Attribute unsupported Spark shapes before the shared planner can collapse
    # a node-specific rejection to a generic local-profile error.
    from dataflow_manager.pipelines.validation import validate_definition
    checked=validate_definition(graph)
    if checked['structural_valid']:
        sources=targets=0
        for index,node in enumerate(graph['nodes']):
            key,kind,cfg=node['id'],node['type'],node['config']
            sources+=kind=='Source'
            targets+=kind=='Target'
            attrs=checked['schemas'].get(key,[])
            binding=cfg.get('binding',{})
            if (index>=64 or len(attrs)>128 or sources>2 or targets>1
                    or kind not in ('Source','Select','Mapping','Filter','Cast','Join','Aggregate','Target')
                    or kind=='Source' and not cfg['columns']
                    or kind=='Target' and cfg['mode']!='append'
                    or binding.get('format_version')==2 and (kind!='Source'
                        or binding.get('connector_id')!='local_fs' or binding.get('format')!='parquet'
                        or 'lakehouse_spec' in binding.get('file_spec',{}))):
                raise IncompatibleNode(key)
            try:
                for attr in attrs:scalar(attr)
            except (ExecutionError,ValueError,TypeError,KeyError):
                raise IncompatibleNode(key) from None
    local = physical_plan(graph,frozen['logical_plan'],strategy='local',limits=limits)
    steps,sources = compile_steps(graph,local)
    spec = dict(protocol=1,engine=identity,steps=steps,limits=local['limits'],
                binding_digest=digest([str(frozen['id']),graph,local['targets']]))
    return dict(plan=spec,fingerprint=digest(spec),sources=sources,estimated_bytes=None,
                target=local['targets'][0]['node_id'],mode='append')


DISTRIBUTED_PROFILE = dict(driver_mib=1024,executor_mib=1024,executors=2,gateway_mib=256,
                           heap_mib=512,total_mib=3328,slots=2,measured=False,submission=False)


def resource_block(limits=None):
    if Limits.parse(limits).threads < 2:
        return 'two_slots_required'
    return 'infrastructure_acceptance_pending'
