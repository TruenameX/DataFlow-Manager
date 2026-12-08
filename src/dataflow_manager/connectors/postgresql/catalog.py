"""Fixed PG14/18 catalog queries. No user-provided SQL or identifiers.

Every query has a server-side row limit; textual catalog expressions are bounded
before transfer. All queries run under one repeatable-read read-only transaction.
"""
import json

MAX_ROWS = 20000
MAX_OBJECTS = 5000
MAX_BYTES = 8 * 1024 * 1024
TEXT_LIMIT = 16384

SCHEMAS = """
SELECT n.nspname AS name, has_schema_privilege(n.oid, 'USAGE') AS accessible
FROM pg_catalog.pg_namespace n
WHERE left(n.nspname,3) <> 'pg_' AND n.nspname <> 'information_schema'
ORDER BY n.nspname COLLATE "C" LIMIT 20001
"""

# The placeholder is a bound text[] of selected schema names, never SQL text.
OBJECTS = """
SELECT c.oid::bigint AS oid, n.nspname AS schema, c.relname AS name,
 CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table'
 WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view' WHEN 'S' THEN 'sequence' END AS kind,
 left(pg_catalog.obj_description(c.oid, 'pg_class'), 16385) AS comment,
 (SELECT count(*)::integer FROM pg_catalog.pg_attribute a WHERE a.attrelid=c.oid
   AND a.attnum>0 AND NOT a.attisdropped) AS expected_columns,
 CASE WHEN c.relkind IN ('v','m') THEN left(pg_catalog.pg_get_viewdef(c.oid, true),16385) END AS definition,
 CASE WHEN c.relkind='p' THEN pg_catalog.pg_get_partkeydef(c.oid) END AS partition_key
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname = ANY(%s) AND has_schema_privilege(n.oid,'USAGE')
 AND c.relkind IN ('r','p','v','m','S')
 AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT')
 ELSE has_table_privilege(c.oid,'SELECT') END
ORDER BY n.nspname COLLATE "C", c.relname COLLATE "C" LIMIT 5001
"""

COLUMNS = """
SELECT a.attrelid::bigint AS owner, a.attnum AS ordinal, a.attname AS name,
 pg_catalog.format_type(a.atttypid,a.atttypmod) AS data_type,
 NOT a.attnotnull AS nullable, a.attidentity AS identity, a.attgenerated AS generated,
 left(pg_catalog.pg_get_expr(d.adbin,d.adrelid),16385) AS default,
 left(pg_catalog.col_description(a.attrelid,a.attnum),16385) AS comment
FROM pg_catalog.pg_attribute a
LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
WHERE a.attrelid = ANY(%s::oid[]) AND a.attnum>0 AND NOT a.attisdropped
 AND has_column_privilege(a.attrelid,a.attnum,'SELECT')
ORDER BY a.attrelid,a.attnum LIMIT 20001
"""

CONSTRAINTS = """
SELECT x.conrelid::bigint AS owner, x.conname AS name, x.contype AS type,
 x.conkey AS columns, x.confkey AS referenced_columns,
 rn.nspname AS referenced_schema, rc.relname AS referenced_table,
 ARRAY(SELECT a.attname FROM unnest(x.conkey) WITH ORDINALITY AS k(num,pos)
 JOIN pg_catalog.pg_attribute a ON a.attrelid=x.conrelid AND a.attnum=k.num ORDER BY k.pos) AS column_names,
 ARRAY(SELECT a.attname FROM unnest(x.confkey) WITH ORDINALITY AS k(num,pos)
 JOIN pg_catalog.pg_attribute a ON a.attrelid=x.confrelid AND a.attnum=k.num ORDER BY k.pos) AS referenced_column_names,
 left(pg_catalog.pg_get_constraintdef(x.oid,true),16385) AS definition,
 x.convalidated AS validated, x.condeferrable AS deferrable, x.condeferred AS deferred
FROM pg_catalog.pg_constraint x
LEFT JOIN pg_catalog.pg_class rc ON rc.oid=x.confrelid
LEFT JOIN pg_catalog.pg_namespace rn ON rn.oid=rc.relnamespace
WHERE x.conrelid = ANY(%s::oid[]) AND x.contype IN ('p','f','u','c','x')
ORDER BY x.conrelid,x.conname COLLATE "C" LIMIT 20001
"""

INDEXES = """
SELECT i.indrelid::bigint AS owner, c.relname AS name,
 i.indisunique AS unique, i.indisprimary AS primary, i.indisvalid AS valid,
 i.indkey::text AS attribute_numbers,
 left(pg_catalog.pg_get_indexdef(i.indexrelid),16385) AS definition
FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid
WHERE i.indrelid = ANY(%s::oid[])
ORDER BY i.indrelid,c.relname COLLATE "C" LIMIT 20001
"""

SEQUENCES = """
SELECT s.seqrelid::bigint AS owner, pg_catalog.format_type(s.seqtypid,NULL) AS data_type,
 s.seqstart::text AS start, s.seqincrement::text AS increment,
 s.seqmax::text AS maximum, s.seqmin::text AS minimum, s.seqcache::text AS cache,
 s.seqcycle AS cycle
FROM pg_catalog.pg_sequence s WHERE s.seqrelid = ANY(%s::oid[])
ORDER BY s.seqrelid LIMIT 20001
"""

TYPES = """
SELECT t.oid::bigint AS oid, n.nspname AS schema, t.typname AS name, 'type' AS kind,
 t.typtype AS category, pg_catalog.format_type(t.typbasetype,t.typtypmod) AS base_type,
 t.typnotnull AS not_null, left(t.typdefault,16385) AS default,
 left(pg_catalog.obj_description(t.oid,'pg_type'),16385) AS comment,
 ARRAY(SELECT e.enumlabel FROM pg_catalog.pg_enum e WHERE e.enumtypid=t.oid ORDER BY e.enumsortorder LIMIT 20001) AS enum_labels
FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace
WHERE n.nspname = ANY(%s) AND has_schema_privilege(n.oid,'USAGE')
 AND has_type_privilege(t.oid,'USAGE') AND t.typtype IN ('d','e','c','r','m')
 AND (t.typrelid=0 OR EXISTS (SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid=t.typrelid AND c.relkind='c'))
ORDER BY n.nspname COLLATE "C",t.typname COLLATE "C" LIMIT 5001
"""

# Only catalog rows are counted, never records from a user table. A zero
# filtered count establishes absence proof for this schema/kind at this instant.
COVERAGE = """
WITH relations AS (
 SELECT n.nspname AS schema,
 CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table'
 WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view' WHEN 'S' THEN 'sequence' END AS kind,
 CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT')
 ELSE has_table_privilege(c.oid,'SELECT') END AS visible
 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname=ANY(%s) AND c.relkind IN ('r','p','v','m','S')
 UNION ALL
 SELECT n.nspname,'type',has_type_privilege(t.oid,'USAGE')
 FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace
 WHERE n.nspname=ANY(%s) AND t.typtype IN ('d','e','c','r','m')
 AND (t.typrelid=0 OR EXISTS (SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid=t.typrelid AND c.relkind='c'))
)
SELECT schema,kind,bool_and(visible) AS all_visible,count(*)::integer AS object_count
FROM relations GROUP BY schema,kind ORDER BY schema,kind LIMIT 701
"""


class CatalogFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _bounded(value):
    if isinstance(value, str) and len(value.encode('utf-8')) > TEXT_LIMIT:
        raise CatalogFailure('result_limit')
    if isinstance(value, dict):
        for item in value.values():
            _bounded(item)
    if isinstance(value, list):
        for item in value:
            _bounded(item)


def collect(connection, schemas, *, discover=False):
    """Use only this fixed query set; the caller owns connection cleanup."""
    version = connection.info.server_version
    if version // 10000 not in (14, 18):
        raise CatalogFailure('unsupported_version')
    from psycopg.rows import dict_row
    transferred = 0
    def read(query, params=None, *, cap=MAX_ROWS):
        nonlocal transferred
        values = []
        # A regular psycopg cursor buffers the entire libpq result before
        # fetchall. A server cursor with explicit one-row fetch bounds memory
        # even when many types each contain a large enum-label array.
        with connection.cursor(name='dfm_catalog',row_factory=dict_row) as stream:
            stream.execute(query,params)
            while True:
                batch = stream.fetchmany(1)
                if not batch:
                    break
                row = batch[0]
                _bounded(row)
                transferred += len(json.dumps(row,ensure_ascii=True).encode())
                if transferred > MAX_BYTES or len(values)>=cap:
                    raise CatalogFailure('result_limit')
                values.append(row)
        return values
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        try:
            cursor.execute("SET LOCAL search_path = pg_catalog")
            cursor.execute("SET LOCAL statement_timeout = '10s'")
            cursor.execute("SET LOCAL lock_timeout = '1s'")
            cursor.execute("SET LOCAL idle_in_transaction_session_timeout = '15s'")
            available = read(SCHEMAS)
            if len(available) > MAX_ROWS:
                raise CatalogFailure('result_limit')
            if discover:
                return {'server_version': version, 'schemas': available}
            visible = {s['name'] for s in available if s['accessible']}
            if not set(schemas) <= visible:
                raise CatalogFailure('scope_unavailable')
            objects = read(OBJECTS,(schemas,),cap=MAX_OBJECTS)
            if len(objects) > MAX_OBJECTS:
                raise CatalogFailure('result_limit')
            by_oid = {o['oid']: o for o in objects}
            ids = list(by_oid)
            rows = len(objects) + len(available)
            for key, query in [('columns', COLUMNS), ('constraints', CONSTRAINTS),
                               ('indexes', INDEXES), ('sequence', SEQUENCES)]:
                values = read(query,(ids,))
                rows += len(values)
                if rows > MAX_ROWS:
                    raise CatalogFailure('result_limit')
                for value in values:
                    owner = value.pop('owner')
                    by_oid[owner].setdefault(key, []).append(value)
            types = read(TYPES,(schemas,),cap=MAX_OBJECTS)
            rows += len(types) + sum(len(t.get('enum_labels',[])) for t in types)
            if rows > MAX_ROWS:
                raise CatalogFailure('result_limit')
            objects += types
            if len(objects) > MAX_OBJECTS:
                raise CatalogFailure('result_limit')
            for obj in objects:
                obj.pop('oid', None)
                if 'expected_columns' in obj:
                    obj['columns_complete'] = len(obj.get('columns',[])) == obj.pop('expected_columns')
            coverage_rows = read(COVERAGE,(schemas,schemas),cap=700)
            rows += len(coverage_rows)
            if rows > MAX_ROWS:
                raise CatalogFailure('result_limit')
            coverage = {(r['schema'],r['kind']):r for r in coverage_rows}
            absence_proof = [{'schema':schema,'kind':kind} for schema in schemas
                for kind in ('table','partitioned_table','view','materialized_view','sequence','type')
                if (schema,kind) not in coverage or (
                    coverage[(schema,kind)]['all_visible'] and
                    coverage[(schema,kind)]['object_count'] == sum(o['schema']==schema and o['kind']==kind for o in objects))]
            result = {'format_version': 1, 'server_version': version,
                      'scope': schemas, 'completeness': 'visible_only',
                      'schemas': [s for s in available if s['name'] in schemas],
                      'objects': objects,
                      'absence_proof':absence_proof,
                      'limitations': ['privilege_filtered',
                                      'user_type_details_partial']}
            _bounded(result)
            if len(json.dumps(result, ensure_ascii=True).encode()) > MAX_BYTES:
                raise CatalogFailure('result_limit')
            return result
        finally:
            cursor.execute('ROLLBACK')
