"""XLSX-only profile. Never evaluate formulas or dereference workbook links."""
from datetime import date, datetime, time
from decimal import Decimal
import math
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
from .sdk import ConnectorError


def _limit(condition):
    if not condition:
        raise ConnectorError("resource_limit")


def _check_package(source):
    from defusedxml.ElementTree import iterparse
    # The staged input is an already open, bounded seekable file, never a URI.
    with ZipFile(source) as archive:
        members = archive.infolist()
        _limit(len(members) <= 128 and sum(m.file_size for m in members) <= 16 << 20)
        names = {m.filename.casefold() for m in members}
        if len(names) != len(members) or "xl/workbook.xml" not in names:
            raise ConnectorError("conversion_error")
        cells = nodes = 0
        for m in members:
            if (not m.filename.endswith((".xml", ".rels")) or ".." in m.filename
                    or m.filename.startswith("/") or "\\" in m.filename
                    or m.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or m.flag_bits & 1):
                raise ConnectorError("unsupported_operation")
            depth = 0
            with archive.open(m) as part:
                for event, node in iterparse(part, events=("start", "end"), forbid_dtd=True):
                    if event == "end":
                        node.clear()
                        depth -= 1
                        continue
                    depth += 1
                    nodes += 1
                    tag = node.tag.split("}")[-1]
                    if tag == "c":
                        cells += 1
                    if tag == "row":
                        _limit(1 <= int(node.get("r", 1)) <= 10001)
                    _limit(depth <= 48 and nodes <= 500000 and cells <= 100000)
                    if (tag in ("f", "mergeCell", "externalReference", "definedName", "hyperlink")
                            or node.get("TargetMode", "").casefold() == "external"
                            or "macroenabled" in node.get("ContentType", "").lower()
                            or (tag == "c" and node.get("t") == "e")):
                        raise ConnectorError("unsupported_operation")
    source.seek(0)


def rows(source, opts, *, sheets_only=False):
    import openpyxl
    _check_package(source)
    book = openpyxl.load_workbook(source, read_only=True, data_only=False, keep_links=False)
    try:
        visible = [s for s in book.worksheets if s.sheet_state == "visible"]
        if sheets_only:
            yield [s.title for s in visible]
            return
        if not visible or ("sheet" not in opts and len(visible) != 1):
            raise ConnectorError("invalid_configuration")
        sheet = book[opts["sheet"]] if "sheet" in opts else visible[0]
        if sheet not in visible:
            raise ConnectorError("write_forbidden")
        # Ignore advisory dimension metadata (it may truncate rows or be inflated).
        sheet.reset_dimensions()
        first = opts.get("min_column", 1) - 1
        last = opts.get("max_column")
        for index, row in enumerate(sheet.iter_rows(min_row=opts.get("header_row", 1),
                                                     max_row=opts.get("max_row"))):
            _limit(len(row) <= 256 and index <= 10000)
            if last is None:
                last = len(row)
            if first >= last or (len(row) > last and "max_column" not in opts):
                raise ConnectorError("schema_drift")
            values = []
            for cell in row[first:last]:
                v = cell.value
                if cell.data_type in ("e", "f"):
                    raise ConnectorError("unsupported_operation")
                if v is None and cell.data_type == "inlineStr":
                    v = ""
                if type(v) is int and abs(v) > 999999999999999:
                    raise ConnectorError("conversion_error")
                if isinstance(v, float) and not math.isfinite(v):
                    raise ConnectorError("conversion_error")
                values.append(v)
            values.extend([None] * (last - first - len(values)))
            yield values
    finally:
        book.close()


def write(output, batch, opts):
    import openpyxl
    from openpyxl.cell import Cell
    if opts.keys() - {"sheet"}:
        raise ConnectorError("invalid_configuration")
    _limit((batch.num_rows + 1) * len(batch.schema) <= 100000)
    # Non-streaming mode deliberately avoids openpyxl's shared temporary files
    # during row construction. The ZIP writer below serializes XML in memory.
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = opts.get("sheet", "Data")

    def append(values):
        cells = []
        for v in values:
            if isinstance(v, (Decimal, datetime, date, time)) or (
                    type(v) is int and abs(v) > 999999999999999):
                v = v.isoformat() if hasattr(v, "isoformat") else str(v)
            if isinstance(v, float):
                if not math.isfinite(v) or float(format(v, ".15g")) != v:
                    raise ConnectorError("conversion_error")
            if isinstance(v, str):
                _limit(len(v.encode("utf-16-le")) <= 65534)
            elif v is not None and type(v) not in (int, bool, float):
                raise ConnectorError("unsupported_operation")
            cell = Cell(sheet, value=v)
            if isinstance(v, str):
                # '=...', '+...', '@...', '#N/A', etc. are text, even in headers.
                cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)

    append(batch.schema.names)
    for row in batch.to_pylist():
        append([row[n] for n in batch.schema.names])

    from io import BytesIO
    from openpyxl.writer.excel import ExcelWriter
    from openpyxl.worksheet._writer import WorksheetWriter

    class MemoryWriter(ExcelWriter):
        def write_worksheet(self, ws):
            ws._rels = type(ws._rels)()
            stream = BytesIO()
            writer = WorksheetWriter(ws, out=stream)
            writer.write()
            ws._rels = writer._rels
            self._archive.writestr(ws.path[1:], stream.getvalue())
            self.manifest.append(ws)

    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        MemoryWriter(book, archive).write_data()
    output.seek(0)
    _check_package(output)
