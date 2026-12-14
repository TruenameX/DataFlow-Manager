"""Versioned allowlisted configuration. Credentials have their own schema."""
from ipaddress import ip_address
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from dataflow_manager.api.schemas import _host, _literal


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class PostgreSQLConfig(Configuration):
    host: str
    port: int = Field(default=5432, ge=1, le=65535)
    database: str

    @field_validator("host")
    @classmethod
    def host_name(cls, value): return _host(value)

    @field_validator("database")
    @classmethod
    def database_name(cls, value): return _literal(value, database=True)


class ClickHouseConfig(Configuration):
    host: str
    port: int = Field(default=8443, ge=1, le=65535)
    database: str = Field(default="default", min_length=1, max_length=255)
    tls: Literal[True] = True

    @field_validator("host")
    @classmethod
    def host_name(cls, value): return _host(value)

    @field_validator("database")
    @classmethod
    def database_name(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 for c in value): raise ValueError("invalid database")
        return value


class S3Config(Configuration):
    # Endpoint is structured; credentials, query, fragments and paths are impossible.
    host: str
    port: int = Field(default=443, ge=1, le=65535)
    tls: Literal[True] = True
    region: str = Field(default="us-east-1", pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    prefixes: tuple[str, ...] = ("",)
    addressing: Literal["path", "virtual"] = "path"

    @field_validator("host")
    @classmethod
    def host_name(cls, value): return _host(value)

    @field_validator("bucket")
    @classmethod
    def bucket_name(cls, value):
        if ".." in value: raise ValueError("invalid bucket")
        try: ip_address(value)
        except ValueError: return value
        raise ValueError("invalid bucket")

    @field_validator("prefixes")
    @classmethod
    def allowed_prefixes(cls, value):
        if not 1 <= len(value) <= 32 or len(set(value)) != len(value): raise ValueError("invalid prefixes")
        for prefix in value:
            if (len(prefix.encode()) > 900 or prefix.startswith("/") or
                    prefix and not prefix.endswith("/") or any(p in (".", "..") for p in prefix.split("/")) or
                    any(ord(c) < 32 or ord(c) == 127 for c in prefix)):
                raise ValueError("invalid prefix")
        return value

    def allows(self, key: str) -> bool:
        return (type(key) is str and len(key.encode()) <= 1024 and not key.startswith("/")
                and not any(p in (".", "..") for p in key.split("/"))
                and not any(ord(c) < 32 or ord(c) == 127 for c in key)
                and any(key.startswith(prefix) for prefix in self.prefixes))


class PasswordAuth(Configuration):
    username: SecretStr = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=4096)


class S3Auth(Configuration):
    access_key: SecretStr = Field(min_length=1, max_length=256)
    secret_key: SecretStr = Field(min_length=1, max_length=4096)
    session_token: SecretStr | None = Field(default=None, max_length=16384)


class RelationalConfig(Configuration):
    host: str
    port: int = Field(default=3306, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    tls: Literal[True] = True

    @field_validator('host')
    @classmethod
    def host_name(cls,value):return _host(value)

    @field_validator('database')
    @classmethod
    def database_name(cls,value):
        if any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError('invalid identifier')
        return value


class MySQLConfig(RelationalConfig):pass
class MariaDBConfig(RelationalConfig):pass


class SQLServerConfig(RelationalConfig):
    port: int = Field(default=1433,ge=1,le=65535)
    schema_name: str = Field(default='dbo',min_length=1,max_length=128)

    @field_validator('schema_name')
    @classmethod
    def schema_value(cls,value):return cls.database_name(value)


class OracleConfig(Configuration):
    host: str
    port: int = Field(default=2484,ge=1,le=65535)
    service_name: str = Field(min_length=1,max_length=128,pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
    schema_name: str | None = Field(default=None,min_length=1,max_length=128)
    tls: Literal[True] = True

    @field_validator('host')
    @classmethod
    def host_name(cls,value):return _host(value)

    @field_validator('schema_name')
    @classmethod
    def schema_value(cls,value):
        if value is not None and any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError('invalid identifier')
        return value


class GreenplumConfig(RelationalConfig):
    port: int = Field(default=5432,ge=1,le=65535)
    schema_name: str = Field(default='public',min_length=1,max_length=128)
    @field_validator('schema_name')
    @classmethod
    def schema_value(cls,value):return cls.database_name(value)


class VerticaConfig(GreenplumConfig):
    port: int = Field(default=5433,ge=1,le=65535)


class TeradataConfig(RelationalConfig):
    port: int = Field(default=443,ge=1,le=65535)


class StarRocksConfig(RelationalConfig):
    port: int = Field(default=9030,ge=1,le=65535)
    load_host: str
    load_port: int = Field(default=8443,ge=1,le=65535)
    catalog: Literal['default_catalog'] = 'default_catalog'
    @field_validator('load_host')
    @classmethod
    def load_host_value(cls,value):return cls.host_name(value)


ANALYTICAL_IDS=frozenset({'greenplum','teradata','vertica','starrocks'})
TRANSACTIONAL_IDS=frozenset({'oracle','mssql','mysql','mariadb','greenplum','teradata','vertica'})
RELATIONAL_IDS=frozenset({'oracle','mssql','mysql','mariadb'})
CONFIGURATIONS = {("postgresql", 1): PostgreSQLConfig, ("clickhouse", 1): ClickHouseConfig, ("s3", 1): S3Config,
    ('oracle',1):OracleConfig,('mssql',1):SQLServerConfig,('mysql',1):MySQLConfig,('mariadb',1):MariaDBConfig,
    ('greenplum',1):GreenplumConfig,('teradata',1):TeradataConfig,('vertica',1):VerticaConfig,('starrocks',1):StarRocksConfig}
AUTHENTICATION = {"postgresql": PasswordAuth, "clickhouse": PasswordAuth, "s3": S3Auth,
    **{ident:PasswordAuth for ident in RELATIONAL_IDS|ANALYTICAL_IDS}}


class LocalConfig(Configuration):
    root: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,47}$')


class LocalAuth(Configuration):
    pass


from .hdfs import HDFSConfig, HDFSAuth
from .sftp import SFTPConfig, SFTPAuth

CONFIGURATIONS.update({('local_fs',1):LocalConfig, ('sftp',1):SFTPConfig, ('hdfs',1):HDFSConfig})
AUTHENTICATION.update(local_fs=LocalAuth, sftp=SFTPAuth, hdfs=HDFSAuth)
