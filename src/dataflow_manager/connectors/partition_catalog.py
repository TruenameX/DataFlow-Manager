"""Offline views of bounded HDFS inventories. No filesystem or connector I/O."""
from copy import deepcopy
from dataclasses import dataclass
import re
from uuid import UUID

from .datasets import DatasetIdentity
from .file_dataset import partitions, require, validate_spec
from .formats import REGISTRY
from .metadata import fingerprint
from .remote_storage import validate
from .storage import MAX_FILE, MAX_FILES, MAX_TOTAL


def hive_keys(path):
    validate(path)
    values = partitions(path)
    require(len(values) <= 8)
    for name, value in values.items():
        require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,62}', name))
        if value is not None:
            require(0 < len(value) <= 255 and value != '__HIVE_DEFAULT_PARTITION__')
            require(not any(ord(c) < 32 or 127 <= ord(c) <= 159 or '\u202a' <= c <= '\u202e' for c in value))
    # Preserve order, NULL, leading zeros and the spelling of logical values.
    return tuple(values.items())


def file_evidence(info):
    size, inode, modified = info['size'], info.get('file_id'), info.get('mtime')
    require(info['directory'] is False and type(size) is int and 0 <= size <= MAX_FILE)
    require(inode is None or (type(inode) is str and re.fullmatch('[1-9][0-9]{0,18}', inode)))
    require(modified is None or (type(modified) is int and 0 <= modified < 2**53))
    return dict(size=size, file_id=inode, mtime=modified)


def identified(info):
    return info['file_id'] is not None and info['mtime'] is not None


@dataclass
class Inventory:
    snapshot: dict
    obj: dict
    scope: tuple
    display_scope: str
    complete: bool
    groups: dict
    columns: list

    @classmethod
    def load(cls, snapshot, index):
        payload = snapshot['payload']
        require(snapshot['format_version'] == 2 and payload['connector_id'] == 'hdfs')
        obj = payload['objects'][index]
        require(obj['connector_id'] == 'hdfs' and obj['kind'] in ('object', 'partitioned_dataset'))
        native, spec, fmt = obj['native_metadata'], obj['file_spec'], obj['format']
        validate_spec(spec, fmt, 'hdfs')
        entries = native['objects']
        require(isinstance(entries, list) and 0 < len(entries) <= MAX_FILES)
        require(fingerprint([fmt, obj['columns'], spec, entries]) == obj['structure_digest'])
        require(native['schema_fingerprint'] == fingerprint(obj['columns']))
        require(0 < len(obj['columns']) <= 128)
        columns = [{k: c[k] for k in ('name', 'data_type', 'native_type', 'nullable')} for c in obj['columns']]
        require(all(type(c['name']) is str and c['name'] and type(c['data_type']) is str
                    and c['data_type'] and type(c['native_type']) is str and type(c['nullable']) is bool for c in columns))
        require(len({c['name'] for c in columns}) == len(columns))
        kind, root = obj['path'][0]
        require(kind in ('prefix', 'object') and root.endswith('/') == (kind == 'prefix'))
        validate(root.removesuffix('/'))
        identity = DatasetIdentity(UUID(snapshot['source_id']), 'hdfs', tuple(map(tuple, obj['path'])), obj['kind'])
        require(identity.id == obj['dataset_id'])
        display_scope = root
        if spec['files']:
            require(spec['files'] == [i['path'] for i in entries])
            # Storage Explorer uses the first path as the display name for an explicit list.
            if kind == 'object':
                require(root == spec['files'][0])
                if len(entries) > 1:
                    display_scope = f"Явный список файлов ({len(entries)})"
                    root = None
        else:
            require(kind == 'prefix' and (spec['pattern'] or spec['manifest_key']))
            if spec['manifest_key']:
                validate(spec['manifest_key'])
                require(spec['manifest_key'].startswith(root))
        subset = spec.get('hdfs_selection')
        paths, groups = set(), {}
        total = count = selected_bytes = 0
        for position, entry in enumerate(entries):
            path = entry['path']
            require(path not in paths and (kind == 'object' or path.startswith(root)))
            paths.add(path)
            keys = hive_keys(path)
            values = dict(keys)
            require(set(spec['partition_columns']) <= values.keys())
            evidence = file_evidence(entry)
            total += evidence['size']
            require(total <= MAX_TOTAL and evidence['size'] <= REGISTRY[fmt].max_bytes)
            if subset and position not in subset['indices']:
                continue
            if any(values[k] != v for k, v in spec['partition_filters'].items()):
                continue
            groups.setdefault(keys, {})[path] = (position, evidence)
            count += 1
            selected_bytes += evidence['size']
        require(count == native['selected_files'] and count > 0)
        if subset:
            require(count == len(subset['indices']) and selected_bytes == subset['bytes']
                    and len(groups) == subset['partitions'])
        # Compare logical selections, never the positions of files in two different inventories.
        selected_keys = frozenset(groups) if subset else None
        scope = (snapshot['source_id'], snapshot['source_revision'], payload['scope'], kind, root, fmt,
                 spec['pattern'], spec['manifest_key'], sorted(spec['files']), spec['options'],
                 spec['partition_columns'], spec['partition_filters'], selected_keys)
        complete = (native.get('inventory_complete') is True
                    and payload['completeness'] in ('complete', 'visible_only'))
        return cls(snapshot, obj, scope, display_scope, complete, groups, columns)

    def file_properties(self, position):
        # Compare auxiliary HDFS attributes without exposing owners, groups or permissions.
        info = self.obj['native_metadata']['objects'][position]
        return {k: v for k, v in info.items() if k not in ('path', 'size', 'file_id', 'mtime')}

    def partition_id(self, keys):
        return fingerprint([self.snapshot['id'], self.obj['dataset_id'], keys])[:24]

    def selectable(self, keys):
        return (not self.snapshot['stale'] and keys in self.groups
                and all(identified(info) for _, info in self.groups[keys].values()))

    def selection(self, ids):
        require(0 < len(ids) <= MAX_FILES and len(set(ids)) == len(ids))
        by_id = {self.partition_id(k): k for k in self.groups}
        require(len(by_id) == len(self.groups) and set(ids) <= by_id.keys())
        selected = [by_id[i] for i in ids]
        require(all(self.selectable(k) for k in selected))
        files = [item for k in selected for item in self.groups[k].values()]
        subset = dict(snapshot_id=self.snapshot['id'], indices=sorted(i for i, _ in files),
                      partitions=len(selected), bytes=sum(info['size'] for _, info in files))
        obj = deepcopy(self.obj)
        spec, native = obj['file_spec'], obj['native_metadata']
        spec['hdfs_selection'] = subset
        validate_spec(spec, obj['format'], 'hdfs')
        native['selected_files'] = len(files)
        obj['path'] = [obj['path'][0], ['selection', fingerprint(spec)]]
        obj['dataset_id'] = DatasetIdentity(UUID(self.snapshot['source_id']), 'hdfs',
                                            tuple(map(tuple, obj['path'])), obj['kind']).id
        obj['structure_digest'] = fingerprint([obj['format'], obj['columns'], spec, native['objects']])
        return {**self.snapshot['payload'], 'objects': [obj]}


def change(before, after, prior_complete, current_complete):
    if before is None:
        return 'ADDED' if prior_complete else 'UNKNOWN'
    if after is None:
        return 'DELETED' if current_complete else 'UNKNOWN'
    if any(before[k] != after[k] and None not in (before[k], after[k]) for k in before):
        return 'MODIFIED'
    return 'UNCHANGED' if identified(before) and identified(after) else 'UNKNOWN'


def catalog(current, previous=None):
    if previous:
        require(previous.scope == current.scope)
    snapshot = current.snapshot
    schema = None
    if previous:
        schema = ('SAME' if previous.obj['native_metadata']['schema_fingerprint']
                  == current.obj['native_metadata']['schema_fingerprint'] else 'CHANGED')
    old = previous.groups if previous else {}
    rows = []
    for keys in sorted(old.keys() | current.groups.keys(), key=repr):
        left, right = old.get(keys, {}), current.groups.get(keys, {})
        files = []
        for path in sorted(left.keys() | right.keys()):
            before = left[path][1] if path in left else None
            after = right[path][1] if path in right else None
            status = change(before, after, previous.complete, current.complete) if previous else None
            properties_changed = (before is not None and after is not None and
                                  previous.file_properties(left[path][0]) != current.file_properties(right[path][0]))
            if properties_changed:
                status = 'MODIFIED'
            files.append(dict(path=path, before=before, after=after, status=status,
                              properties_changed=properties_changed))
        status = None
        if previous:
            states = {f['status'] for f in files}
            if not left or not right:
                status = files[0]['status']
            elif schema == 'CHANGED' or states & {'ADDED', 'MODIFIED', 'DELETED'}:
                status = 'MODIFIED'
            else:
                status = 'UNKNOWN' if 'UNKNOWN' in states else 'UNCHANGED'
        rows.append(dict(id=current.partition_id(keys), keys=[dict(name=k, value=v) for k, v in keys],
                         files=files, status=status, selectable=current.selectable(keys),
                         file_count=len(right), bytes=sum(f['size'] for _, f in right.values())))
    return dict(snapshot_id=snapshot['id'], source_id=snapshot['source_id'], object_index=0,
                collected_at=snapshot['collected_at'], completeness=snapshot['payload']['completeness'],
                scope=current.display_scope, inventory_complete=current.complete, stale=snapshot['stale'],
                format=current.obj['format'], columns=current.columns, schema_status=schema,
                previous_columns=previous.columns if previous else None, partitions=rows)
