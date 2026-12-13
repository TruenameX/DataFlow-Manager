"""Owned, co-located StarRocks TLS ingress for a single synthetic database.

This test-stand component runs inside the same container/network namespace as
FE/BE. Plaintext HTTP is confined to that container's fixed loopback sockets.
No external HTTP listener, arbitrary upstream, redirect or request logging exists.
"""
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,re,socket,ssl,sys,threading
from urllib.parse import urlsplit,unquote,quote,parse_qs,urlencode

MAX_BODY=8*1024**2
MAX_RESPONSE=65536


def route(target,database):
    url=urlsplit(target)
    if url.scheme or url.netloc or url.fragment:raise ValueError('invalid_target')
    if url.path=='/api/health' and not url.query:return 8040,'/api/health','GET'
    base='/api/'+database+'/'
    if url.path==base+'get_load_state':
        query=parse_qs(url.query,keep_blank_values=True,strict_parsing=True)
        if set(query)!={'label'} or len(query['label'])!=1 or not re.fullmatch(r'dfm_[A-Za-z0-9_]{1,180}',query['label'][0]):raise ValueError('invalid_label')
        return 8030,url.path+'?'+urlencode({'label':query['label'][0]}),'GET'
    if not url.path.startswith(base) or url.query:raise ValueError('invalid_path')
    parts=url.path[len(base):].split('/')
    if len(parts)!=2 or parts[1]!='_stream_load':raise ValueError('invalid_path')
    table=unquote(parts[0],encoding='utf-8',errors='strict')
    if not 1<=len(table)<=128 or table in {'.','..'} or any(c in table for c in '/\\%') or any(ord(c)<32 or ord(c)==127 for c in table):raise ValueError('invalid_table')
    return 8040,base+quote(table,safe='')+'/_stream_load','PUT'


class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*_):pass
    def log_error(self,*_):pass
    def do_GET(self):self.forward()
    def do_PUT(self):self.forward()
    def error(self,status,label):
        body=json.dumps({'error':label}).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.send_header('Connection','close');self.end_headers();self.wfile.write(body);self.close_connection=True
    def forward(self):
        upstream=None
        try:
            if not self.server.slots.acquire(blocking=False):self.error(503,'busy');return
            try:
                port,path,method=route(self.path,self.server.database)
                if method!=self.command:raise ValueError('method_not_allowed')
                values=self.headers.get_all('Content-Length') or ['0']
                if len(values)!=1 or not values[0].isdigit() or self.headers.get('Transfer-Encoding'):raise ValueError('length_required')
                size=int(values[0])
                if size>MAX_BODY or method=='GET' and size:raise ValueError('body_limit')
                if method=='PUT' and not re.fullmatch(r'dfm_[A-Za-z0-9_]{1,180}',self.headers.get('label','')):raise ValueError('invalid_label')
                allowed={'authorization','label','format','strip_outer_array','columns','strict_mode','max_filter_ratio','timeout','expect','content-type','column_separator','row_delimiter','enclose','escape','load_mem_limit','timezone'}
                headers={k:v for k,v in self.headers.items() if k.lower() in allowed}
                headers.update({'Host':'127.0.0.1:'+str(port),'Connection':'close','Content-Length':str(size)})
                upstream=http.client.HTTPConnection('127.0.0.1',port,timeout=30)
                upstream.putrequest(method,path,skip_host=True,skip_accept_encoding=True)
                for name,value in headers.items():upstream.putheader(name,value)
                upstream.endheaders();remaining=size;self.connection.settimeout(30)
                while remaining:
                    chunk=self.rfile.read(min(65536,remaining))
                    if not chunk:raise ValueError('incomplete_body')
                    upstream.send(chunk);remaining-=len(chunk)
                response=upstream.getresponse()
                if 300<=response.status<400:self.error(502,'upstream_redirect_denied');return
                body=response.read(MAX_RESPONSE+1)
                if len(body)>MAX_RESPONSE:self.error(502,'response_limit');return
                self.send_response(response.status);self.send_header('Content-Type',response.getheader('Content-Type','application/json'))
                self.send_header('Content-Length',str(len(body)));self.send_header('Connection','close');self.end_headers();self.wfile.write(body);self.close_connection=True
            finally:self.server.slots.release()
        except (ValueError,UnicodeError):
            try:self.error(400,'request_rejected')
            except OSError:pass
        except (OSError,http.client.HTTPException):
            try:self.error(502,'upstream_unavailable')
            except OSError:pass
        finally:
            if upstream is not None:upstream.close()


class GatewayServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,handler):
        self.connections=threading.BoundedSemaphore(2)
        super().__init__(address,handler)
    def process_request(self,request,address):
        request.settimeout(3)
        if not self.connections.acquire(blocking=False):
            request.close();return
        try:super().process_request(request,address)
        except BaseException:
            self.connections.release();request.close();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.connections.release()


def main(path):
    config=json.loads(open(path).read())
    if not re.fullmatch(r'[a-z][a-z0-9_]{0,63}',config['database']):raise ValueError('invalid_database')
    server=GatewayServer(('0.0.0.0',8443),Handler);server.database=config['database'];server.slots=threading.BoundedSemaphore(2)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config['certificate'],config['private_key']);server.socket=context.wrap_socket(server.socket,server_side=True);server.socket.settimeout(3)
    server.serve_forever()
if __name__=='__main__':main(sys.argv[1])
