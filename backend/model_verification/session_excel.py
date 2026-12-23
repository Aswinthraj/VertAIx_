"""Standalone Excel export for the local collector. No Excel installation required."""
import csv
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml."
TEXT = {"scoring_version", "recorded_at_utc", "phase", "collection_mode", "calibration_condition",
        "posture_state", "psf_label", "independent_label", "agreement"}


def column(index):
    letters = ""
    while index:
        index, digit = divmod(index - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


def export_session(path):
    """Stream the completed CSV into a typed, filterable OOXML worksheet."""
    with path.open(newline="", encoding="utf-8") as source, ZipFile(
            path.with_suffix(".xlsx"), "x", compression=ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
          <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
          <Default Extension="xml" ContentType="application/xml"/>
          <Override PartName="/xl/workbook.xml" ContentType="{TYPE}sheet.main+xml"/>
          <Override PartName="/xl/worksheets/sheet1.xml" ContentType="{TYPE}worksheet+xml"/>
        </Types>""")
        book.writestr("_rels/.rels", f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets><sheet name="Observations" sheetId="1" r:id="rId1"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        reader = csv.reader(source)
        fields = next(reader)
        order = ["participant_id", "pcs", "psf_label", "independent_label", "agreement",
                 "sample_index", "elapsed_seconds", "phase", "posture_state",
                 "frame_pcs", "neck_angle", "shoulder_angle", "spine_angle"]
        order.extend(field for field in fields if field not in order)
        indices = [fields.index(field) for field in order]
        with book.open("xl/worksheets/sheet1.xml", "w") as stream:
            def write(xml):
                stream.write(xml.encode("utf-8"))

            write(f'<worksheet xmlns="{MAIN}"><sheetViews><sheetView workbookViewId="0">'
                  '<pane xSplit="1" ySplit="1" topLeftCell="B2" activePane="bottomRight" state="frozen"/>'
                  '</sheetView></sheetViews><cols>')
            for i, field in enumerate(order, 1):
                width = 38 if field == "recorded_at_utc" else max(20, len(field) + 5)
                write(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>')
            write("</cols><sheetData>")

            def emit(number, values):
                cells = []
                for i, (key, value) in enumerate(zip(order, values), 1):
                    ref = column(i) + str(number)
                    if number == 1 or key in TEXT or key.endswith("_id") or not value:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
                    else:
                        cells.append(f'<c r="{ref}"><v>{escape(value)}</v></c>')
                write(f'<row r="{number}">' + "".join(cells) + "</row>")

            emit(1, ["Participant", "PCS", "System label", "Human label", "Agreement"] + order[5:])
            number = 1
            for number, row in enumerate(reader, 2):
                emit(number, [row[index] for index in indices])
            write(f'</sheetData><autoFilter ref="A1:{column(len(order))}{number}"/></worksheet>')
