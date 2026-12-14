"""Dataset identities and loss-aware universal types, independent of SQL names."""
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import json
from uuid import UUID


class TypeKind(StrEnum):
    BOOLEAN = "boolean"
    INT = "signed_integer"
    UINT = "unsigned_integer"
    DECIMAL = "decimal"
    FLOAT = "floating_point"
    STRING = "string"
    BINARY = "binary"
    DATE = "date"
    TIME = "time"
    TIMESTAMP = "timestamp"
    TIMESTAMPTZ = "timestamp_with_timezone"
    UUID = "uuid"
    JSON = "json"
    ARRAY = "array"
    MAP = "map"
    STRUCT = "struct"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class DataType:
    kind: TypeKind
    native: str
    nullable: bool = True
    bits: int | None = None
    precision: int | None = None
    scale: int | None = None
    length: int | None = None
    timezone: str | None = None
    unit: str | None = None
    children: tuple[tuple[str, "DataType"], ...] = ()

    def __post_init__(self):
        if not isinstance(self.kind, TypeKind) or not self.native or type(self.nullable) is not bool:
            raise ValueError("invalid type")
        if self.kind in (TypeKind.INT, TypeKind.UINT) and self.bits not in (8, 16, 32, 64, 128, 256):
            raise ValueError("invalid integer width")
        if self.kind is TypeKind.FLOAT and self.bits not in (32, 64):
            raise ValueError("invalid floating width")
        if self.kind is TypeKind.DECIMAL and (type(self.precision) is not int or
                not 1 <= self.precision <= 1024 or type(self.scale) is not int or not -1024 <= self.scale <= 1024):
            raise ValueError("invalid decimal")
        if self.length is not None and (type(self.length) is not int or self.length < 1):
            raise ValueError("invalid length")
        if self.kind is TypeKind.ARRAY and len(self.children) != 1:
            raise ValueError("invalid array")
        if self.kind is TypeKind.MAP and (
                tuple(n for n, _ in self.children) != ("key", "value")
                or self.children[0][1].nullable or self.children[0][1].kind is not TypeKind.STRING):
            raise ValueError("invalid map key")
        if len({n for n, _ in self.children}) != len(self.children):
            raise ValueError("duplicate nested field")


class Conversion(StrEnum):
    EXACT = "exact"
    LOSSY = "potential_loss"
    VALIDATE = "runtime_validation"
    UNSUPPORTED = "unsupported"


def data_type_from_dict(value,depth=0):
    """Rehydrate a server-owned metadata descriptor without native driver code."""
    if depth>16 or type(value) is not dict:raise ValueError('invalid type descriptor')
    return DataType(**{**value,'kind':TypeKind(value['kind']),
        'children':tuple((name,data_type_from_dict(child,depth+1)) for name,child in value.get('children',()))})


def conversion(source: DataType, target: DataType) -> Conversion:
    """No permissive fallback, including for two identical unsupported natives."""
    if TypeKind.UNSUPPORTED in (source.kind, target.kind):
        return Conversion.UNSUPPORTED
    null_check = source.nullable and not target.nullable
    result = Conversion.UNSUPPORTED
    if source.kind == target.kind:
        result = Conversion.EXACT
        if source.kind in (TypeKind.INT, TypeKind.UINT, TypeKind.FLOAT):
            if source.bits > target.bits:
                result = Conversion.VALIDATE if source.kind != TypeKind.FLOAT else Conversion.LOSSY
        elif source.kind is TypeKind.DECIMAL:
            if source.scale > target.scale:
                result = Conversion.LOSSY
            elif source.precision-source.scale > target.precision-target.scale:
                result = Conversion.VALIDATE
        elif source.kind in (TypeKind.STRING, TypeKind.BINARY):
            if target.length is not None and (source.length is None or source.length > target.length):
                result = Conversion.VALIDATE
            if source.kind is TypeKind.STRING and source.native.casefold()!=target.native.casefold():
                # VARCHAR codepages, fixed padding and Oracle empty-string
                # semantics cannot be proven from a common STRING label.
                result = Conversion.VALIDATE
        elif source.kind in (TypeKind.TIME, TypeKind.TIMESTAMP, TypeKind.TIMESTAMPTZ):
            rank = {"s": 0, "ms": 3, "us": 6, "ns": 9}
            if source.unit not in rank or target.unit not in rank:
                result = Conversion.UNSUPPORTED
            elif rank[source.unit] > rank[target.unit]:
                result = Conversion.LOSSY
            elif source.precision is not None and target.precision is not None and source.precision>target.precision:
                result = Conversion.LOSSY
            if source.timezone != target.timezone:
                result = Conversion.UNSUPPORTED
        elif source.kind in (TypeKind.ARRAY, TypeKind.STRUCT, TypeKind.MAP):
            if [n for n, _ in source.children] != [n for n, _ in target.children]:
                return Conversion.UNSUPPORTED
            kinds = {conversion(a, b) for (_, a), (_, b) in zip(source.children, target.children)}
            result = next((v for v in (Conversion.UNSUPPORTED, Conversion.LOSSY, Conversion.VALIDATE) if v in kinds), Conversion.EXACT)
    elif {source.kind, target.kind} <= {TypeKind.INT, TypeKind.UINT}:
        if source.kind is TypeKind.UINT and target.kind is TypeKind.INT and source.bits < target.bits:
            result = Conversion.EXACT
        else:
            result = Conversion.VALIDATE
    elif source.kind in (TypeKind.INT, TypeKind.UINT) and target.kind is TypeKind.DECIMAL:
        # ceil(log10(2**bits)) bounds signed as well, conservatively.
        digits = len(str(2**source.bits-1))
        result = Conversion.EXACT if target.scale >= 0 and target.precision-target.scale >= digits else Conversion.VALIDATE
    elif source.kind is TypeKind.DECIMAL and target.kind in (TypeKind.INT, TypeKind.UINT):
        result = Conversion.VALIDATE
    elif source.kind in (TypeKind.INT, TypeKind.UINT, TypeKind.DECIMAL) and target.kind is TypeKind.FLOAT:
        result = Conversion.LOSSY
    if null_check and result is Conversion.EXACT:
        result = Conversion.VALIDATE
    return result


@dataclass(frozen=True)
class DatasetIdentity:
    source_id: UUID
    connector_id: str
    # Typed path components, e.g. bucket/prefix/object, database/table.
    path: tuple[tuple[str, str], ...]
    kind: str

    def __post_init__(self):
        if not self.path or self.kind not in {"table", "view", "materialized_view", "file", "object", "files", "partitioned_dataset", "partitioned_table"}:
            raise ValueError("invalid dataset identity")
        if any(not kind or not name or "\x00" in name for kind, name in self.path):
            raise ValueError("invalid dataset path")

    @property
    def id(self):
        raw = json.dumps([str(self.source_id), self.connector_id, self.kind, self.path], ensure_ascii=True, separators=(",", ":"))
        return "ds_" + sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class Field:
    id: str
    name: str
    data_type: DataType
    ordinal: int


@dataclass(frozen=True)
class Dataset:
    identity: DatasetIdentity
    fields: tuple[Field, ...]
    revision: str
    native_metadata: tuple[tuple[str, str], ...] = ()
    completeness: str = "visible_only"


def attribute_id(dataset: DatasetIdentity, native_identity: str) -> str:
    return "field_" + sha256((dataset.id + "\x00" + native_identity).encode()).hexdigest()


def arrow_type(value: DataType):
    """Optional batch bridge. Unsupported mappings never become strings."""
    import pyarrow as pa
    k = value.kind
    if k is TypeKind.BOOLEAN: return pa.bool_()
    if k in (TypeKind.INT, TypeKind.UINT) and value.bits <= 64:
        return getattr(pa, ("uint" if k is TypeKind.UINT else "int")+str(value.bits))()
    if k is TypeKind.DECIMAL and 0 <= value.scale <= value.precision <= 76:
        return (pa.decimal128 if value.precision <= 38 else pa.decimal256)(value.precision, value.scale)
    if k is TypeKind.FLOAT: return getattr(pa, "float"+str(value.bits))()
    if k is TypeKind.STRING: return pa.string()
    if k is TypeKind.BINARY: return pa.binary(value.length) if value.length else pa.binary()
    if k is TypeKind.DATE: return pa.date32()
    if k is TypeKind.TIME and value.unit in ("s", "ms", "us", "ns"):
        return (pa.time32 if value.unit in ("s", "ms") else pa.time64)(value.unit)
    if k in (TypeKind.TIMESTAMP, TypeKind.TIMESTAMPTZ) and value.unit in ("s", "ms", "us", "ns"):
        return pa.timestamp(value.unit, tz=value.timezone if k is TypeKind.TIMESTAMPTZ else None)
    if k is TypeKind.UUID: return pa.uuid()
    if k is TypeKind.JSON: return pa.json_()
    if k is TypeKind.MAP:
        item = value.children[1][1]
        return pa.map_(pa.string(), pa.field("value", arrow_type(item), nullable=item.nullable))
    if k is TypeKind.ARRAY:
        name, child = value.children[0]
        return pa.list_(pa.field(name, arrow_type(child), nullable=child.nullable))
    if k is TypeKind.STRUCT:
        return pa.struct([pa.field(n, arrow_type(t), nullable=t.nullable) for n, t in value.children])
    raise ValueError("unsupported_arrow_type")
