"""Synthetic catalog-only fixture, always under fresh UUID schema names."""
from psycopg import sql


def create(connection, suffix, reader):
    with connection.transaction():
        return _create(connection, suffix, reader)


def _create(connection, suffix, reader):
    schemas=['meta_'+suffix,'other_'+suffix,'Метаданные '+suffix,'pgdata_'+suffix]
    for schema in schemas:
        connection.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        connection.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(reader)))
    a,b,u,p=map(sql.Identifier,schemas)
    statements=[
      sql.SQL("CREATE TYPE {}.mood AS ENUM ('ready','=sensitive')").format(a),
      sql.SQL('CREATE DOMAIN {}.positive AS integer CHECK(VALUE>0)').format(a),
      sql.SQL('CREATE TYPE {}.address AS (street text, zip integer)').format(a),
      sql.SQL('CREATE TABLE {}."Parent Name" ("Key A" integer, "keyB" integer, title text DEFAULT \'fixture\', mood {}.mood, PRIMARY KEY ("Key A","keyB"))').format(a,a),
      sql.SQL('COMMENT ON TABLE {}."Parent Name" IS \'Synthetic sensitive comment\'').format(a),
      sql.SQL('CREATE TABLE {}.child (a integer, b integer, amount {}.positive NOT NULL, generated integer GENERATED ALWAYS AS (a+1) STORED, CONSTRAINT fk_pair FOREIGN KEY(a,b) REFERENCES {}."Parent Name"("Key A","keyB"), CONSTRAINT uq_pair UNIQUE(a,b), CONSTRAINT amount_ok CHECK(amount<1000))').format(a,a,a),
      sql.SQL('CREATE INDEX ix_child_expr ON {}.child ((a+1)) WHERE b IS NOT NULL').format(a),
      sql.SQL('CREATE TABLE {}."Parent Name" (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY)').format(b),
      sql.SQL('CREATE TABLE {}.events (id integer, at date) PARTITION BY RANGE(at)').format(a),
      sql.SQL('CREATE VIEW {}.summary AS SELECT a,b FROM {}.child').format(a,a),
      sql.SQL('CREATE MATERIALIZED VIEW {}.materialized AS SELECT a FROM {}.child WITH NO DATA').format(a,a),
      sql.SQL('CREATE SEQUENCE {}.counter').format(a),
      sql.SQL('CREATE TABLE {}.{} ("Колонка" text)').format(u,sql.Identifier('A"B\\Z')),
      sql.SQL('CREATE TABLE {}.plain (id integer)').format(p),
      sql.SQL('CREATE TABLE {}.hidden (secret text)').format(a),
    ]
    for statement in statements:
        connection.execute(statement)
    for schema in schemas:
        connection.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(reader)))
        connection.execute(sql.SQL('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(reader)))
    connection.execute(sql.SQL('REVOKE ALL ON {}.hidden FROM {}').format(a,sql.Identifier(reader)))
    return schemas


def cleanup(connection, schemas):
    for schema in schemas:
        connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
