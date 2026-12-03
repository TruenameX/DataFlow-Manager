"""Pipeline operations over local saved metadata; never connects to source databases."""
from copy import deepcopy
import math
import re

from dataflow_manager.services.sources import SourceService, ServiceError
from .bindings import BindingRepository
from .definition import parse_definition, DefinitionError
from .repository import PipelineRepository, project
from .exports import export_pipeline, compare_versions

EMPTY = {'format_version':1,'nodes':[],'edges':[]}
_SECRET = re.compile(r'(?i)(postgres(?:ql)?://|[a-z][a-z0-9+.-]*://[^/\s:]+:[^/\s@]+@|-----BEGIN [^-]*PRIVATE KEY|gAAAA[A-Za-z0-9_-]{70,})')


def text_values(name, description):
    if (type(name) is not str or not 1<=len(name)<=255 or name!=name.strip()
            or any(ord(c)<32 or ord(c)==127 for c in name) or _SECRET.search(name)
            or type(description) is not str or len(description)>4096 or '\x00' in description
            or _SECRET.search(description)):
        raise ServiceError('validation_error')
    return name,description


def layout_value(raw, definition):
    if raw is None:
        return {'nodes':{},'viewport':{'x':0,'y':0,'zoom':1},'grid':True,'snap_to_grid':True}
    if type(raw) is not dict or set(raw)-{'nodes','viewport','grid','snap_to_grid'}:
        raise ServiceError('invalid_definition')
    result=deepcopy(raw)
    nodes=result.setdefault('nodes',{})
    if type(nodes) is not dict or len(nodes)>200:
        raise ServiceError('definition_limit')
    ids={n['id'] for n in definition['nodes']}
    if not set(nodes)<=ids:
        raise ServiceError('invalid_definition')
    for position in nodes.values():
        if type(position) is not dict or set(position)-{'x','y','width','height'}:
            raise ServiceError('invalid_definition')
        for k,v in position.items():
            if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>100000 or (k in ('width','height') and v<=0):
                raise ServiceError('invalid_definition')
    viewport=result.setdefault('viewport',{'x':0,'y':0,'zoom':1})
    if type(viewport) is not dict or set(viewport)!={'x','y','zoom'}:
        raise ServiceError('invalid_definition')
    if any(type(v) not in (float,int) or not math.isfinite(v) or abs(v)>100000 for v in viewport.values()) or not .1<=viewport['zoom']<=4:
        raise ServiceError('invalid_definition')
    for k in ('grid','snap_to_grid'):
        if type(result.setdefault(k,True)) is not bool:
            raise ServiceError('invalid_definition')
    return result


def parsed(raw):
    try:
        return parse_definition(raw)
    except DefinitionError as error:
        raise ServiceError(error.code) from None


def validate(definition, bindings):
    from .validation import validate_definition
    return validate_definition(definition,binding_issues=bindings.current_issues(definition))


class PipelineService:
    def __init__(self, session_factory):
        self.runner=SourceService(session_factory,None)

    def run(self, method, *args, write=False, **kwargs):
        def operation(source_repo):
            repo=PipelineRepository(source_repo)
            bindings=BindingRepository(source_repo,lock=write)
            return getattr(self,'_'+method)(repo,bindings,*args,**kwargs)
        return self.runner._run(operation,write=write)

    def _binding(self, repo, bindings, source_id, snapshot_id, object_index):
        return bindings.resolve(source_id,snapshot_id,object_index)

    def _read(self, item, bindings):
        result=project(item) if not isinstance(item,dict) else deepcopy(item)
        result['validation']=validate(result['definition'],bindings)
        return result

    def _list(self, repo, bindings, offset=0, limit=100):
        result=[]
        for item in repo.list(offset,limit):
            validation=validate(item['definition'],bindings)
            result.append({k:item[k] for k in ('id','name','description','revision','latest_version','created_at','updated_at')} | {
                'node_count':len(item['definition']['nodes']),
                'error_count':sum(i['severity']=='ERROR' for i in validation['issues']),
                'source_ids':sorted({n['config']['binding']['source_id'] for n in item['definition']['nodes'] if n['config'].get('binding')}),
                'state':validation['state']})
        return result

    def _get(self, repo, bindings, identifier):
        return self._read(repo.get(identifier),bindings)

    def _create(self, repo, bindings, values, *, imported=False):
        name,description=text_values(values['name'],values.get('description',''))
        definition=parsed(values.get('definition',EMPTY))
        if imported:
            bindable={n['id'] for n in definition['nodes'] if n['type'] in ('Source','Mapping','Target')}
            if any(r['node_id'] not in bindable for r in values.get('bindings',[])):
                raise ServiceError('binding_unavailable')
        definition=parsed(bindings.canonicalize(definition,imported=imported,remaps=values.get('bindings',[])))
        layout=layout_value(values.get('layout'),definition)
        result=repo.create(name,description,definition,layout,validate(definition,bindings))
        return self._read(result,bindings)

    def _import(self, repo, bindings, values):
        # Unmapped imported identities are deliberately erased, never trusted.
        return self._create(repo,bindings,values,imported=True)

    def _update(self, repo, bindings, identifier, values):
        item=repo.checked(identifier,values['expected_revision'])
        name,description=text_values(values.get('name',item.name),values.get('description',item.description))
        definition=parsed(values.get('definition',item.definition))
        definition=parsed(bindings.canonicalize(definition,item.definition))
        layout=layout_value(values.get('layout',item.layout),definition)
        result=repo.update(item,{'name':name,'description':description,'definition':definition,'layout':layout,
                                 'validation':validate(definition,bindings)})
        return self._read(result,bindings)

    def _delete(self, repo, bindings, identifier, expected_revision):
        return repo.delete(repo.checked(identifier,expected_revision))

    def _validate(self, repo, bindings, identifier, definition=None):
        item=repo.get(identifier)
        value=parsed(item.definition if definition is None else definition)
        value=parsed(bindings.canonicalize(value,item.definition))
        return validate(value,bindings)

    def _versions(self, repo, bindings, identifier, offset=0, limit=100):
        return repo.versions(identifier,offset,limit)

    def _version(self, repo, bindings, identifier, number):
        value=repo.version(identifier,number)
        value['current_validation']=validate(value['definition'],bindings)
        return value

    def _save_version(self, repo, bindings, identifier, expected_revision):
        from .planning import logical_plan
        from .compiler import sql_preview
        item=repo.checked(identifier,expected_revision)
        validation=validate(item.definition,bindings)
        # Runtime warnings are honest REVIEW_REQUIRED specifications; no ERROR is publishable.
        if not validation['structural_valid'] or any(i['severity']=='ERROR' for i in validation['issues']):
            raise ServiceError('pipeline_invalid')
        value=repo.save_version(item,validation,logical_plan(item.definition,validation),sql_preview(item.definition,validation))
        value['current_validation']=deepcopy(validation)
        return value

    def _restore(self, repo, bindings, identifier, expected_revision, version):
        item=repo.checked(identifier,expected_revision)
        old=repo.version(identifier,version)
        value=repo.update(item,{k:old[k] for k in ('name','description','definition','layout')} | {
            'validation':validate(old['definition'],bindings)})
        return self._read(value,bindings)

    def _duplicate(self, repo, bindings, identifier, name=None):
        item=repo.get(identifier)
        name,description=text_values(name if name is not None else (item.name[:245]+' (копия)'),item.description)
        return self._read(repo.create(name,description,deepcopy(item.definition),deepcopy(item.layout),
                                      validate(item.definition,bindings)),bindings)

    def _compare(self, repo, bindings, identifier, left, right):
        return compare_versions(repo.version(identifier,left),repo.version(identifier,right))

    def _export(self, repo, bindings, identifier, format, version=None):
        value=repo.version(identifier,version) if version is not None else project(repo.get(identifier))
        return export_pipeline(value,format)

    def _plan(self, repo, bindings, identifier, version):
        return repo.version(identifier,version)['logical_plan']

    def _preview(self, repo, bindings, identifier, version):
        return repo.version(identifier,version)['sql_preview']
