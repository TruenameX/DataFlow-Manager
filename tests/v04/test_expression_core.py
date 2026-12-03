import pytest
from dataflow_manager.pipelines.expressions import ExpressionError,infer_expression
from dataflow_manager.pipelines.definition import parse_definition,DefinitionError


def lit(t,v):return {'kind':'literal','data_type':t,'value':v}
def call(n,*a):return {'kind':'call','name':n,'args':list(a)}
def infer(e):return infer_expression(e,{})

@pytest.mark.parametrize('name,args,t',[
 ('UPPER',[lit('text','a')],'text'),('LOWER',[lit('text','A')],'text'),('TRIM',[lit('text',' a ')],'text'),('LENGTH',[lit('text','a')],'integer'),('CONCAT',[lit('text',None),lit('integer',2)],'text'),('SUBSTRING',[lit('text','a'),lit('integer',1),lit('integer',2)],'text'),('ROUND',[lit('numeric',12.23),lit('integer',1)],'numeric'),('ABS',[lit('integer',-1)],'integer'),('COALESCE',[lit('text',None),lit('text','a')],'text'),('NULLIF',[lit('integer',1),lit('integer',2)],'integer'),('DATE_ADD_DAYS',[lit('date','2026-01-01'),lit('integer',2)],'date'),('DATE_DIFF_DAYS',[lit('date','2026-01-01'),lit('date','2025-01-01')],'integer'),('EXTRACT_YEAR',[lit('date','2026-01-01')],'integer')])
def test_function_library(name,args,t):assert infer(call(name,*args))['data_type']==t

def test_null_semantics_and_case():
    assert not infer(call('COALESCE',lit('text',None),lit('text','x')))['nullable']
    assert infer(call('NULLIF',lit('text','x'),lit('text','y')))['nullable']
    assert not infer(call('CONCAT',lit('text',None),lit('text',None)))['nullable']
    assert infer({'kind':'case','cases':[{'when':lit('boolean',True),'then':lit('integer',1)}]})['nullable']

def test_risk_and_invalid_types():
    checks=[];infer_expression({'kind':'cast','to':'smallint','arg':lit('bigint',1)}, {}, checks);assert 'INTEGER_OVERFLOW' in checks
    for e in [call('UPPER',lit('integer',2)),lit('integer',2**60),call('ROUND',lit('double precision',2),lit('integer',2)),{'kind':'attribute','id':'absent'},None]:
        with pytest.raises(ExpressionError):infer(e)

def test_unknown_function_and_unsafe_ast():
    for e in [call('pg_read_file',lit('text','path')),{'kind':'literal','data_type':'text','value':'hello','sql':'DROP TABLE x'}]:
        with pytest.raises(DefinitionError):parse_definition({'format_version':1,'nodes':[{'id':'f','type':'Filter','config':{'condition':e}}],'edges':[]})

@pytest.mark.parametrize('t',['numeric(0)','numeric(1001,2)','timestamp(7)','integer(10)','varchar(0)','boolean(3)'])
def test_invalid_postgresql_literal_modifiers(t):
    with pytest.raises(ExpressionError):infer(lit(t,None))
    with pytest.raises(ExpressionError):infer({'kind':'cast','to':t,'arg':lit('integer',2)})


def test_negative_substring_length_rejected():
    with pytest.raises(ExpressionError):infer(call('SUBSTRING',lit('text','test'),lit('integer',1),lit('integer',-1)))


def test_numeric_arithmetic_and_round_do_not_inherit_operand_typmod():
    from dataflow_manager.pipelines.types import compatibility
    operand=lit('numeric(5,2)','999.99')
    for expression in [
        {'kind':'binary','op':'+','left':operand,'right':operand},
        {'kind':'binary','op':'*','left':operand,'right':operand},
        call('ROUND',operand,lit('integer',-3)),
        call('ROUND',operand),
    ]:
        checks=[];result=infer_expression(expression,{},checks)
        assert result['data_type']=='numeric'
        assert 'NUMERIC_PRECISION_OVERFLOW' in checks
        mapping=compatibility(result['data_type'],'numeric(5,2)')
        assert mapping['compatibility']=='risk'
        assert 'NUMERIC_PRECISION_SCALE' in mapping['checks']


def test_case_and_coalesce_propagate_widened_arithmetic_result():
    from dataflow_manager.pipelines.types import compatibility
    operand=lit('numeric(5,2)','999.99')
    add={'kind':'binary','op':'+','left':operand,'right':operand}
    for expression in [
        {'kind':'case','cases':[{'when':lit('boolean',True),'then':add}],'else':operand},
        call('COALESCE',add,operand),
    ]:
        result=infer(expression)
        assert result['data_type']=='numeric'
        assert compatibility(result['data_type'],'numeric(5,2)')['compatibility']=='risk'
    # Choosing bounded values without arithmetic cannot expand their range.
    assert infer(call('COALESCE',operand,operand))['data_type']=='numeric(5,2)'
    assert infer({'kind':'case','cases':[{'when':lit('boolean',True),'then':operand}],'else':operand})['data_type']=='numeric(5,2)'


@pytest.mark.parametrize('t',['real','double precision'])
def test_postgresql_has_no_float_modulo_operator(t):
    with pytest.raises(ExpressionError,match='MODULO_TYPE_UNSUPPORTED'):
        infer({'kind':'binary','op':'%','left':lit(t,2.0),'right':lit(t,1.0)})


def test_text_does_not_accept_length_typmod():
    from dataflow_manager.pipelines.types import parse_type,compatibility
    assert not parse_type('text(5)').known
    assert compatibility('text','text(5)')['compatibility']=='impossible'
    with pytest.raises(ExpressionError):infer(lit('text(5)','abc'))
    with pytest.raises(ExpressionError):infer({'kind':'cast','to':'text(5)','arg':lit('text','abc')})


def test_round_overloads_have_conservative_output_types():
    assert infer(call('ROUND',lit('integer',123)))['data_type']=='double precision'
    assert infer(call('ROUND',lit('integer',123),lit('integer',-2)))['data_type']=='numeric'
