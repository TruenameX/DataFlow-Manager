"""S3-compatible adapter. New objects only; manifests define engine visibility.

No bucket creation, object rename, overwrite, cloud discovery or user cleanup.
Multipart abort is restricted to upload IDs obtained by this instance.
"""
from dataclasses import replace
from hashlib import sha256
import json
from urllib.parse import urlsplit
from uuid import uuid4
from .configuration import S3Config, S3Auth
from .network import pinned_destination, pinned_pool
from .registry import registry
from .sdk import Capability, ConnectorError, Operation, PublicationStrategy, WriteEffect


class S3Connector:
    def __init__(self, config: S3Config, auth: S3Auth, *, policy, ca_file):
        import boto3
        from botocore.config import Config
        self.config=config;self.uploads=set();self.created={};self.closed=False
        self.upload_journal=None
        host=(config.bucket+'.'+config.host) if config.addressing=='virtual' else config.host
        destination=pinned_destination(policy,host,config.port)
        self.pool=pinned_pool(destination,ca_file)
        endpoint_host='['+config.host+']' if ':' in config.host else config.host
        self.client=boto3.session.Session().client('s3',
            endpoint_url=f'https://{endpoint_host}:{config.port}',region_name=config.region,
            aws_access_key_id=auth.access_key.get_secret_value(),aws_secret_access_key=auth.secret_key.get_secret_value(),
            aws_session_token=auth.session_token.get_secret_value() if auth.session_token else None,
            verify=ca_file,config=Config(signature_version='s3v4',connect_timeout=3,read_timeout=30,
                retries={'total_max_attempts':1,'mode':'standard'},proxies={},
                ignore_configured_endpoint_urls=True,inject_host_prefix=False,
                s3={'addressing_style':config.addressing,'use_accelerate_endpoint':False,'use_dualstack_endpoint':False},
                request_checksum_calculation='when_required',response_checksum_validation='when_required'))
        transport=self.client._endpoint.http_session
        transport._manager.clear();transport._manager=self.pool
        def verify_endpoint(request, **_):
            parsed=urlsplit(request.url)
            if (parsed.scheme,parsed.hostname,parsed.port or 443)!=('https',host,config.port):
                raise ConnectorError('network_policy_denied')
        self.client.meta.events.register('before-send.s3',verify_endpoint)

    def _key(self,key):
        if not self.config.allows(key):raise ConnectorError('write_forbidden')
        return key

    def _call(self,method,**kwargs):
        from botocore.exceptions import ClientError
        try:return getattr(self.client,method)(Bucket=self.config.bucket,**kwargs)
        except ConnectorError:raise
        except ClientError as error:
            status=error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')
            code='object_exists' if status==412 else 'authentication_error' if status in (401,403) else 'connection_error'
            raise ConnectorError(code) from None
        except Exception:raise ConnectorError('connection_error') from None

    def check(self):
        # Scoped list, never ListAllMyBuckets, no object body read and no writes.
        self._call('list_objects_v2',Prefix=self.config.prefixes[0],MaxKeys=1)

    def discover(self, *, prefix=None,cursor=None,limit=100):
        prefix=self.config.prefixes[0] if prefix is None else self._key(prefix)
        if type(limit) is not int or not 1<=limit<=500:raise ConnectorError('invalid_configuration')
        if cursor is not None and (type(cursor) is not str or len(cursor)>4096):raise ConnectorError('invalid_configuration')
        args={'Prefix':prefix,'MaxKeys':limit,'Delimiter':'/'}
        if cursor:args['ContinuationToken']=cursor
        result=self._call('list_objects_v2',**args)
        return {'bucket':self.config.bucket,'prefix':prefix,
            'prefixes':[p['Prefix'] for p in result.get('CommonPrefixes',[]) if self.config.allows(p['Prefix'])],
            'items':[{'key':o['Key'],'size':o['Size'],'last_modified':o['LastModified'].isoformat(),'etag':o['ETag']}
                for o in result.get('Contents',[]) if self.config.allows(o['Key'])],
            'cursor':result.get('NextContinuationToken'),'etag_semantics':'opaque_version_validator_not_content_md5'}

    def metadata(self,key):
        result=self._call('head_object',Key=self._key(key))
        return {'key':key,'size':result['ContentLength'],'last_modified':result['LastModified'].isoformat(),
            'etag':result['ETag'],'version_id':result.get('VersionId'),'content_type':result.get('ContentType'),
            'etag_semantics':'opaque_version_validator_not_content_md5'}

    def versioning(self):
        status=self._call('get_bucket_versioning').get('Status')
        if status not in (None,'Enabled','Suspended'):raise ConnectorError('unsupported_operation')
        return status or 'Unversioned'

    def read_range(self,key,offset,count,*,expected):
        if type(offset) is not int or type(count) is not int or not (offset>=0 and 0<count<=8388608):
            raise ConnectorError('resource_limit')
        head=self.metadata(key)
        if expected!=head or offset+count>head['size']:raise ConnectorError('schema_drift')
        version=head.get('version_id')
        extra={'VersionId':version} if version not in (None,'null') else {}
        response=self._call('get_object',Key=self._key(key),Range=f'bytes={offset}-{offset+count-1}',IfMatch=head['etag'],**extra)
        body=response['Body']
        try:
            data=body.read(count+1)
            if (len(data)!=count or response.get('ContentRange')!=f"bytes {offset}-{offset+count-1}/{head['size']}"):
                raise ConnectorError('schema_drift')
            return data
        finally:body.close()

    def parquet_schema(self,key):
        """Fetch only the Parquet footer ranges, never sample data pages."""
        import struct
        import pyarrow as pa
        import pyarrow.parquet as pq
        metadata=self.metadata(key);size=metadata['size']
        if size<12:raise ConnectorError('conversion_error')
        def part(start,end):
            result=self._call('get_object',Key=self._key(key),Range=f'bytes={start}-{end}',IfMatch=metadata['etag'])
            body=result['Body']
            try:
                value=body.read(end-start+2)
                if len(value)!=end-start+1:raise ConnectorError('resource_limit')
                return value
            finally:body.close()
        tail=part(size-8,size-1)
        if tail[4:]!=b'PAR1':raise ConnectorError('conversion_error')
        length=struct.unpack('<I',tail[:4])[0]
        if not 0<length<=min(8388608,size-12):raise ConnectorError('resource_limit')
        footer=part(size-8-length,size-9)
        # A footer cannot contain more string bytes or encoded elements than
        # its own length. Keep the range-only legacy path and its 8 MiB cap.
        with pa.BufferReader(b''.join((b'PAR1',footer,tail))) as reader:
            file=pq.ParquetFile(reader,thrift_string_size_limit=length,thrift_container_size_limit=length)
            return file.schema_arrow,metadata

    def sample(self,key,path=None):
        """Explicit capped data read; callers discard this owner-only sample."""
        metadata=self.metadata(key)
        result=self._call('get_object',Key=self._key(key),Range='bytes=0-65535',IfMatch=metadata['etag'])
        body=result['Body']
        try:
            raw=body.read(65537)
            if len(raw)>65536:raise ConnectorError('resource_limit')
            if path is None:return raw
            import os
            descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(descriptor,'wb') as output:output.write(raw)
        finally:body.close()

    def download(self,key,path,*,max_bytes=268435456,expected=None,cancel=None):
        self._key(key)
        head=self.metadata(key)
        if expected is not None:
            if any(head[k]!=expected[k] for k in ('etag','size') if k in expected):raise ConnectorError('schema_drift')
            if expected.get('version_id') is not None and head['version_id']!=expected['version_id']:raise ConnectorError('schema_drift')
        if head['size']>max_bytes:raise ConnectorError('resource_limit')
        # Read the exact version, or condition on ETag when versioning is unavailable.
        args={'Key':key}
        if head['version_id'] not in (None,'null'):args['VersionId']=head['version_id']
        else:args['IfMatch']=head['etag']
        result=self._call('get_object',**args);body=result['Body'];size=0
        try:
            with open(path,'xb') as output:
                import os
                os.chmod(path,0o600)
                while True:
                    if cancel:cancel()
                    chunk=body.read(65536)
                    if not chunk:break
                    size+=len(chunk)
                    if size>max_bytes:raise ConnectorError('resource_limit')
                    output.write(chunk)
            if size!=head['size']:raise ConnectorError('schema_drift')
        finally:body.close()
        return head

    def manifest(self,key,prefix):
        metadata=self.metadata(key)
        if not key.startswith(prefix) or metadata['size']>262144:raise ConnectorError('resource_limit')
        response=self._call('get_object',Key=self._key(key),IfMatch=metadata['etag']);body=response['Body']
        try:raw=body.read(262145)
        finally:body.close()
        if len(raw)>262144:raise ConnectorError('resource_limit')
        try:
            value=json.loads(raw)
            if not isinstance(value,dict) or set(value)-{'format_version','state','objects','visibility'} or type(value['format_version']) is not int or value['format_version']!=1 or value['state']!='published':raise ValueError
            objects=value['objects']
            if type(objects) is not list or not 1<=len(objects)<=250:raise ValueError
            seen=set()
            for obj in objects:
                if type(obj) is not dict or set(obj)-{'key','etag','version_id','size'}:raise ValueError
                self._key(obj['key'])
                if not obj['key'].startswith(prefix) or obj['key'] in seen or type(obj['size']) is not int or obj['size']<0 or type(obj['etag']) is not str:raise ValueError
                seen.add(obj['key'])
            return objects,metadata
        except (ValueError,TypeError,KeyError):raise ConnectorError('schema_drift') from None

    def put_new(self,key,path,operation: Operation,*,multipart_threshold=8388608,cancel=None):
        from pathlib import Path
        key=self._key(key);size=Path(path).stat().st_size
        registry.get('s3').capability(Capability.OBJECT_PUBLICATION,operation).require()
        if size>268435456:raise ConnectorError('resource_limit')
        upload=None
        try:
            if cancel:cancel()
            with open(path,'rb') as body:
                if size<multipart_threshold:
                    result=self._call('put_object',Key=key,Body=body,ContentLength=size,IfNoneMatch='*')
                else:
                    if self.upload_journal:self.upload_journal(key,None,'intent')
                    upload=self._call('create_multipart_upload',Key=key)['UploadId']
                    self.uploads.add((key,upload))
                    if self.upload_journal:self.upload_journal(key,upload,'created')
                    parts=[]
                    for number in range(1,10001):
                        if cancel:cancel()
                        chunk=body.read(8388608)
                        if not chunk:break
                        part=self._call('upload_part',Key=key,UploadId=upload,PartNumber=number,Body=chunk)
                        parts.append({'ETag':part['ETag'],'PartNumber':number})
                    if cancel:cancel()
                    result=self._call('complete_multipart_upload',Key=key,UploadId=upload,
                        MultipartUpload={'Parts':parts},IfNoneMatch='*')
                    self.uploads.remove((key,upload));upload=None
                    if self.upload_journal:self.upload_journal(key,None,'completed')
            self.created[key]=result.get('VersionId')
            return {'key':key,'etag':result.get('ETag'),'version_id':result.get('VersionId'),'size':size}
        except ConnectorError as error:
            if error.code=='object_exists':raise
            # Lost Put/Complete response may have published an object. Never retry.
            raise ConnectorError('unknown_write_result') from None
        finally:
            if upload is not None:
                try:self._abort(key,upload)
                except ConnectorError:pass # retained in uploads for close/recovery reporting

    def _abort(self,key,upload):
        if (key,upload) not in self.uploads:raise ConnectorError('write_forbidden')
        self._call('abort_multipart_upload',Key=key,UploadId=upload)
        self.uploads.remove((key,upload))
        if self.upload_journal:self.upload_journal(key,upload,'aborted')

    def recover_uploads(self,keys,upload_id=None):
        """Never abort a different uploader, even under the exact same key."""
        if len(keys)!=1:raise ConnectorError('invalid_configuration')
        key=self._key(keys[0])
        owned={u for k,u in self.uploads if k==key}
        if upload_id is None and len(owned)==1:upload_id=next(iter(owned))
        args={'Prefix':key,'MaxUploads':100}
        aborted=0
        for _ in range(8):
            page=self._call('list_multipart_uploads',**args)
            for item in page.get('Uploads',[]):
                if item['Key']!=key:continue
                if not upload_id:raise ConnectorError('cleanup_failed')
                if item['UploadId']!=upload_id:continue
                self._call('abort_multipart_upload',Key=key,UploadId=upload_id)
                self.uploads.discard((key,upload_id))
                aborted+=1
            if not page.get('IsTruncated'):
                return {'aborted_uploads':aborted,'cleanup_confirmed':True}
            args.update(KeyMarker=page['NextKeyMarker'],UploadIdMarker=page['NextUploadIdMarker'])
        raise ConnectorError('cleanup_failed')

    def publish(self,prefix,objects,path,operation: Operation):
        """Manifest contains only own confirmed objects, never credentials/row samples."""
        from pathlib import Path
        prefix=self._key(prefix)
        if not prefix.endswith('/') or not objects or any(o['key'] not in self.created or not o['key'].startswith(prefix) for o in objects):
            raise ConnectorError('write_forbidden')
        manifest={'format_version':1,'state':'published','objects':objects,
            'visibility':'engine readers consume only this manifest; external listings may see earlier data objects'}
        from .worker import bounded_json
        try:raw=bounded_json(manifest,262144)
        except ValueError:raise ConnectorError('resource_limit') from None
        with open(path,'xb') as output:
            import os
            os.fchmod(output.fileno(),0o600);output.write(raw)
        result=self.put_new(prefix+'_manifest.json',Path(path),operation)
        return WriteEffect(PublicationStrategy.MANIFEST,created_objects=tuple(o['key'] for o in objects)+(result['key'],),
            published_objects=tuple(o['key'] for o in objects),cleanup_confirmed=not self.uploads)

    def close(self):
        errors=False
        try:
            for key,upload in tuple(self.uploads):
                try:self._abort(key,upload)
                except ConnectorError:errors=True
        finally:self.client.close();self.pool.clear();self.closed=True
        if errors:raise ConnectorError('cleanup_failed')

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
