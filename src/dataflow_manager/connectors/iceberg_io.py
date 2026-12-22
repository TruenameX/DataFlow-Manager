"""Read-only local Iceberg object access. Never dispatch URIs to driver plugins."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import zlib

from .file_dataset import require
from .storage import parts, MAX_TOTAL, MAX_FILE, MAX_FILES

CONTROL_BUDGET = 8 * 1024**2
RECORD_LIMIT = 4096


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False))


class LocalFileIO:
    """Only registered paths, never follow metadata to an arbitrary filesystem."""

    def __init__(self, storage, metadata):
        self.storage = storage
        names = parts(metadata)
        require(len(names) >= 3 and names[-2] == 'metadata' and names[-1].endswith('.metadata.json'))
        self.folder = '/'.join(names[:-2])
        self.uri = Path(storage.root_path, self.folder).as_uri()
        self.controls = {}
        self.remaining = CONTROL_BUDGET
        self.expanded = CONTROL_BUDGET
        self.entries = RECORD_LIMIT
        self.nodes = [250000]
        self.data = {}
        self.identities = set()
        self.total = 0

    def relative(self, value, role):
        prefix = self.uri + '/' + role + '/'
        require(isinstance(value, str) and value.startswith(prefix), 'unsupported_operation')
        suffix = value[len(prefix):]
        require('%' not in suffix and '?' not in suffix and '#' not in suffix)
        path = self.folder + '/' + role + '/' + suffix
        parts(path)
        require(path.endswith('.avro' if role == 'metadata' else '.parquet'))
        return path

    def stat(self, path):
        require(len(self.data)+len(self.controls)<MAX_FILES,"resource_limit")
        info = self.storage.stat(path)
        require(not info['directory'] and 0 < info['size'] <= MAX_FILE, 'resource_limit')
        key = tuple(info['identity'][:2])
        require(key not in self.identities)
        self.identities.add(key)
        return info

    def read(self, path):
        require(len(self.controls) < MAX_FILES and path not in self.controls, 'resource_limit')
        info = self.stat(path)
        self.remaining -= info['size']
        require(self.remaining >= 0 and info['size'] <= 2**21, 'resource_limit')
        with self.storage.stream(path, info) as stream:
            raw = stream.read(info['size'])
        require(len(raw) == info['size'], 'schema_drift')
        self.controls[path] = [info, sha256(raw).hexdigest()]
        return raw

    def add(self, path, size, rows, spec_id):
        require(len(self.data) < MAX_FILES and path not in self.data, 'resource_limit')
        info = self.stat(path)
        require(info['size'] == size and type(rows) is int and 0 <= rows < 2**63, 'schema_drift')
        self.total += size
        require(self.total + CONTROL_BUDGET - self.remaining <= MAX_TOTAL, 'resource_limit')
        self.data[path] = dict(info=info, rows=str(rows), spec_id=spec_id)

    def verify(self):
        require(self.total + CONTROL_BUDGET - self.remaining <= MAX_TOTAL, 'resource_limit')
        for path, (info, _) in self.controls.items():
            require(self.storage.stat(path) == info, 'schema_drift')
        for path, item in self.data.items():
            require(self.storage.stat(path) == item['info'], 'schema_drift')

    def avro(self, path):
        """Bound OCF blocks before handing any compressed input to the Avro reader."""
        from fastavro import reader
        raw = self.read(path)
        buf = BytesIO(raw)
        require(buf.read(4) == b'Obj\x01')

        def number():
            n = 0
            for shift in range(0, 64, 7):
                byte = buf.read(1)[0]
                n |= (byte & 127) << shift
                if byte < 128:
                    return (n >> 1) ^ -(n & 1)
            require(False)

        def field():
            length = number()
            require(0 <= length <= 131072, 'resource_limit')
            data = buf.read(length)
            require(len(data) == length)
            return data.decode('utf8')

        header = {}
        while count := number():
            if count < 0:
                count = -count
                require(number() >= 0)
            require(count + len(header) <= 64, 'resource_limit')
            for _ in range(count):
                key = field()
                require(key not in header)
                header[key] = field()
        codec = header.get('avro.codec', 'null')
        require(codec in ('null','deflate'), 'unsupported_operation')
        require(header.get('format-version') == '2', 'unsupported_operation')
        schema = decode(header['avro.schema'])
        require(schema['type']=='record')
        names = {field['name']:field['field-id'] for field in schema['fields']}
        require(len(names)==len(schema['fields']))
        if 'snapshot-id' in header:
            require(all(names.get(k)==i for k,i in [('manifest_path',500),('manifest_length',501),
                    ('partition_spec_id',502),('content',517),('sequence_number',515)]))
        else:
            require(names.get('status')==0 and names.get('data_file')==2)
            fields = next(f['type']['fields'] for f in schema['fields'] if f['name']=='data_file')
            cols = {field['name']:field['field-id'] for field in fields}
            require(len(cols)==len(fields) and all(cols.get(k)==i for k,i in [('content',134),
                    ('file_path',100),('file_format',101),('partition',102),('record_count',103),
                    ('file_size_in_bytes',104)]))
        sync = buf.read(16)
        require(len(sync) == 16)
        n = 0
        while buf.tell() < len(raw):
            count, length = number(), number()
            require(0 < count <= self.entries and 0 < length <= len(raw), 'resource_limit')
            self.entries -= count
            n += count
            data = buf.read(length)
            require(len(data) == length and buf.read(16) == sync)
            if codec == 'deflate':
                decoder = zlib.decompressobj(-15)
                data = decoder.decompress(data, self.expanded + 1)
                require(decoder.eof and not decoder.unconsumed_tail, 'resource_limit')
            self.expanded -= len(data)
            require(self.expanded >= 0, 'resource_limit')
            guard_block(schema,data,count,self.nodes)
        rows = list(reader(BytesIO(raw)))
        require(len(rows) == n)
        return header, rows


def guard_block(schema, data, count, budget):
    """Walk lengths without allocating Avro collections or resolving named references."""
    buf = BytesIO(data)

    def number():
        n = 0
        for shift in range(0, 64, 7):
            byte = buf.read(1)[0]
            n |= (byte & 127) << shift
            if byte < 128:
                require(n < 2**64)
                return (n >> 1) ^ -(n & 1)
        require(False)

    def skip(size):
        require(0 <= size <= len(data) - buf.tell(), 'resource_limit')
        buf.seek(size, 1)

    def step(spec, depth=0):
        budget[0] -= 1
        require(budget[0] >= 0 and depth <= 12, 'resource_limit')
        if type(spec) is list:
            index = number()
            require(0 <= index < len(spec) <= 8)
            step(spec[index], depth+1)
            return
        kind = spec['type'] if type(spec) is dict else spec
        if kind == 'record':
            require(len(spec['fields']) <= 128)
            for field in spec['fields']:
                step(field['type'], depth+1)
        elif kind == 'array':
            while size := number():
                if size < 0:
                    require(number() >= 0)
                    size = -size
                require(size <= min(1024,budget[0]), 'resource_limit')
                for _ in range(size):
                    step(spec['items'], depth+1)
        elif kind in ('long','int'):
            number()
        elif kind in ('bytes','string'):
            skip(number())
        elif kind == 'fixed':
            skip(spec['size'])
        elif kind in ('float','double','boolean'):
            skip({'float':4,'double':8,'boolean':1}[kind])
        else:
            require(kind == 'null', 'unsupported_operation')

    for _ in range(count):
        step(schema)
    require(buf.tell() == len(data))
