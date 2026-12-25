"""
Add a real Excel PivotTable to a finished workbook.

No Python library writes PivotTables from scratch, so this adds the parts Excel itself would save:
a cache definition, the cached records and the table definition. Excel rebuilds it from the source
range when the file opens (refreshOnLoad), so it stays live if the source rows are edited.
"""
import re
import shutil
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "application/vnd.openxmlformats-officedocument.spreadsheetml."
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def col_letter(c):
    s = ""
    c += 1
    while c:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def layout(records, headers, row, col, value, how):
    """Work out the grid the PivotTable shows, so the sheet looks right even before Excel refreshes it."""
    ri, ci, vi = headers.index(row), headers.index(col), headers.index(value)
    rows, cols = sorted({r[ri] for r in records}), sorted({r[ci] for r in records})

    def cell(rk, ck):
        vals = [r[vi] for r in records if (rk is None or r[ri] == rk) and (ck is None or r[ci] == ck)]
        if not vals:
            return None
        return len(vals) if how == "count" else sum(vals) / len(vals)

    grid = [[cell(r, c) for c in cols + [None]] for r in rows + [None]]
    return rows, cols, grid


def write_cells(ws, top, records, headers, row, col, value, how, title, formats):
    """Draw the starting view of the PivotTable. Returns the range it covers."""
    rows, cols, grid = layout(records, headers, row, col, value, how)
    head, body, num, total = formats
    ws.write(top, 0, title, head); ws.write(top, 1, "Column Labels", head)
    for c in range(2, len(cols) + 2):
        ws.write_blank(top, c, None, head)
    ws.write(top + 1, 0, "Row Labels", head)
    for c, name in enumerate(list(cols) + ["Grand Total"], 1):
        ws.write(top + 1, c, name, head)
    for r, name in enumerate(list(rows) + ["Grand Total"]):
        last = r == len(rows)
        ws.write(top + 2 + r, 0, name, total if last else body)
        for c, x in enumerate(grid[r], 1):
            if x is not None:
                ws.write_number(top + 2 + r, c, x, total if last else num)
    return f"A{top + 1}:{col_letter(len(cols) + 1)}{top + 3 + len(rows)}"


def add_pivots(path, pivots):
    """pivots: list of dicts with sheet, ref, source_sheet, source_ref, headers, records, row, col, value, how, title, name."""
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist()}
    workbook = files["xl/workbook.xml"].decode()
    wb_rels = files["xl/_rels/workbook.xml.rels"].decode()
    types = files["[Content_Types].xml"].decode()
    targets = dict(re.findall(r'<Relationship Id="(\w+)"[^>]*Target="([^"]+)"', wb_rels))
    sheets = {n: targets[i] for n, i in re.findall(r'<sheet name="([^"]+)"[^>]*r:id="(\w+)"', workbook)}
    caches = ""
    for n, p in enumerate(pivots, 1):
        h, recs = p["headers"], p["records"]
        axis = {p["row"], p["col"]}
        shared = {f: sorted({r[i] for r in recs}) for i, f in enumerate(h) if f in axis}

        # 1. cache definition: the list of source columns
        fields = ""
        for i, f in enumerate(h):
            vals = [r[i] for r in recs]
            numeric = all(isinstance(v, (int, float)) for v in vals)
            attrs = ""
            if numeric:
                whole = ' containsInteger="1"' if all(float(v).is_integer() for v in vals) else ""
                attrs = f' containsSemiMixedTypes="0" containsString="0" containsNumber="1"{whole} minValue="{min(vals)}" maxValue="{max(vals)}"'
            if f in shared:
                items = "".join(f'<n v="{v}"/>' if numeric else f"<s v={quoteattr(str(v))}/>" for v in shared[f])
                fields += f'<cacheField name={quoteattr(f)} numFmtId="0"><sharedItems{attrs} count="{len(shared[f])}">{items}</sharedItems></cacheField>'
            else:
                fields += f'<cacheField name={quoteattr(f)} numFmtId="0"><sharedItems{attrs}/></cacheField>'
        files[f"xl/pivotCache/pivotCacheDefinition{n}.xml"] = (
            f'{HEAD}<pivotCacheDefinition xmlns="{MAIN}" xmlns:r="{REL}" r:id="rId1" refreshOnLoad="1" refreshedBy="Financial Statement Analyzer" '
            f'refreshedDate="46000" createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" recordCount="{len(recs)}">'
            f'<cacheSource type="worksheet"><worksheetSource ref="{p["source_ref"]}" sheet={quoteattr(p["source_sheet"])}/></cacheSource>'
            f'<cacheFields count="{len(h)}">{fields}</cacheFields></pivotCacheDefinition>').encode()

        # 2. cached records
        body = ""
        for r in recs:
            body += "<r>"
            for i, f in enumerate(h):
                if f in shared:
                    body += f'<x v="{shared[f].index(r[i])}"/>'
                else:
                    body += f'<n v="{r[i]}"/>' if isinstance(r[i], (int, float)) else f"<s v={quoteattr(str(r[i]))}/>"
            body += "</r>"
        files[f"xl/pivotCache/pivotCacheRecords{n}.xml"] = f'{HEAD}<pivotCacheRecords xmlns="{MAIN}" xmlns:r="{REL}" count="{len(recs)}">{body}</pivotCacheRecords>'.encode()
        files[f"xl/pivotCache/_rels/pivotCacheDefinition{n}.xml.rels"] = (
            f'{HEAD}<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/pivotCacheRecords" Target="pivotCacheRecords{n}.xml"/></Relationships>').encode()

        # 3. the table itself
        pf = ""
        for f in h:
            is_value = ' dataField="1"' if f == p["value"] else ""
            if f in shared:
                items = "".join(f'<item x="{i}"/>' for i in range(len(shared[f]))) + '<item t="default"/>'
                pf += f'<pivotField axis="{"axisRow" if f == p["row"] else "axisCol"}"{is_value} showAll="0"><items count="{len(shared[f]) + 1}">{items}</items></pivotField>'
            else:
                pf += f'<pivotField{is_value} showAll="0"/>'
        lines = lambda f: "".join("<i><x/></i>" if i == 0 else f'<i><x v="{i}"/></i>' for i in range(len(shared[f]))) + '<i t="grand"><x/></i>'
        fmt = ' numFmtId="9"' if p["how"] == "average" else ""
        files[f"xl/pivotTables/pivotTable{n}.xml"] = (
            f'{HEAD}<pivotTableDefinition xmlns="{MAIN}" name={quoteattr(p["name"])} cacheId="{100 + n}" applyNumberFormats="0" applyBorderFormats="0" '
            f'applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" applyWidthHeightFormats="1" dataCaption="Values" updatedVersion="6" '
            f'minRefreshableVersion="3" useAutoFormatting="1" itemPrintTitles="1" createdVersion="6" indent="0" outline="1" outlineData="1" multipleFieldFilters="0">'
            f'<location ref="{p["ref"]}" firstHeaderRow="1" firstDataRow="2" firstDataCol="1"/><pivotFields count="{len(h)}">{pf}</pivotFields>'
            f'<rowFields count="1"><field x="{h.index(p["row"])}"/></rowFields><rowItems count="{len(shared[p["row"]]) + 1}">{lines(p["row"])}</rowItems>'
            f'<colFields count="1"><field x="{h.index(p["col"])}"/></colFields><colItems count="{len(shared[p["col"]]) + 1}">{lines(p["col"])}</colItems>'
            f'<dataFields count="1"><dataField name={quoteattr(p["title"])} fld="{h.index(p["value"])}" subtotal="{p["how"]}" baseField="0" baseItem="0"{fmt}/></dataFields>'
            f'<pivotTableStyleInfo name="PivotStyleMedium2" showRowHeaders="1" showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
            f'</pivotTableDefinition>').encode()
        files[f"xl/pivotTables/_rels/pivotTable{n}.xml.rels"] = (
            f'{HEAD}<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/pivotCacheDefinition" Target="../pivotCache/pivotCacheDefinition{n}.xml"/></Relationships>').encode()

        # 4. link the parts to the workbook and the sheet
        wb_rels = wb_rels.replace("</Relationships>", f'<Relationship Id="rIdPivot{n}" Type="{REL}/pivotCacheDefinition" Target="pivotCache/pivotCacheDefinition{n}.xml"/></Relationships>')
        caches += f'<pivotCache cacheId="{100 + n}" r:id="rIdPivot{n}"/>'
        sheet_file = Path(sheets[escape(p["sheet"])]).name
        rel_name = f"xl/worksheets/_rels/{sheet_file}.rels"
        rels = files.get(rel_name, f'{HEAD}<Relationships xmlns="{PKG}"></Relationships>'.encode()).decode()
        files[rel_name] = rels.replace("</Relationships>", f'<Relationship Id="rIdPivot{n}" Type="{REL}/pivotTable" Target="../pivotTables/pivotTable{n}.xml"/></Relationships>').encode()
        types = types.replace("</Types>",
                              f'<Override PartName="/xl/pivotTables/pivotTable{n}.xml" ContentType="{CT}pivotTable+xml"/>'
                              f'<Override PartName="/xl/pivotCache/pivotCacheDefinition{n}.xml" ContentType="{CT}pivotCacheDefinition+xml"/>'
                              f'<Override PartName="/xl/pivotCache/pivotCacheRecords{n}.xml" ContentType="{CT}pivotCacheRecords+xml"/></Types>')
    workbook, done = re.subn(r"(<calcPr[^>]*/>)", rf"\1<pivotCaches>{caches}</pivotCaches>", workbook, count=1)
    if not done:
        raise RuntimeError("Unexpected workbook layout: could not attach the PivotTable.")
    files["xl/workbook.xml"], files["xl/_rels/workbook.xml.rels"], files["[Content_Types].xml"] = workbook.encode(), wb_rels.encode(), types.encode()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    shutil.move(tmp, path)
