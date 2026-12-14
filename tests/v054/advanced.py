from scenarios import source,attr,column,append_target,edge,binary,literal
import duckdb


async def transform(h):
    left=h.file('hdfs',h.uid+'/people.parquet','parquet')
    right=h.file('sftp',h.uid+'/transformed/','parquet')
    graph=dict(format_version=1,nodes=[source('input',left),
        dict(id='double',type='Transform',config=dict(fields=[dict(id='twice',name='twice',
             expression=binary('*',attr('input:'+column(left,'id')),literal(2)))]))],edges=[edge('input','double')])
    append_target(graph,'double',right,{'id':attr('double:twice'),'name':attr('input:'+column(left,'name'))},mode='create')
    await h.flow(18,graph)
    with h.client('sftp') as storage:
        key=h.uid+'/transformed/'+str(h.run_ids[-1])+'/target/part-00000.parquet'
        path=h.dir/'transformed.parquet'
        storage.download(key,path,max_bytes=65536,expected=storage.stat(key),cancel=lambda:None)
        assert duckdb.connect().execute('SELECT * FROM read_parquet(?) ORDER BY id',[str(path)]).fetchall()==[(2,'alpha'),(4,'002'),(6,None)]
    h.passed('18',destination='SFTP + DuckDB',rows=3,exact=True)


async def aggregate(h,pg,local,s3):
    target=h.file('s3','runs/aggregate/','parquet',columns=[
        dict(name=k,data_type='bigint',nullable=False) for k in ('id','n')],partition_columns=['id'])
    graph=dict(format_version=1,nodes=[source('left',pg),source('right',local),
        dict(id='union',type='Union',config=dict(mode='all',fields=[
            dict(id='id',name='id',left='left:'+column(pg,'id'),right='right:'+column(local,'id'))])),
        dict(id='agg',type='Aggregate',config=dict(group_by=['union:id'],aggregates=[
            dict(id='n',name='n',function='count',attribute=None)]))],
        edges=[edge('left','union','left'),edge('right','union','right'),edge('union','agg')])
    append_target(graph,'agg',target,{'id':attr('union:id'),'n':attr('agg:n')},mode='create')
    await h.flow(16,graph)
    prefix='runs/aggregate/'+str(h.run_ids[-1])+'/target/'
    for i in (1,2,3):
        listing=s3.connector.discover(prefix=prefix+'id='+str(i)+'/')
        info,=listing['items']
        path=h.dir/('agg'+str(i))
        s3.connector.download(info['key'],path,max_bytes=65536,expected=info)
        assert duckdb.connect().execute('SELECT * FROM read_parquet(?)',[str(path)]).fetchall()==[(i,2)]
    h.passed('16',destination='MinIO partitions + DuckDB',rows=3,exact=True)
