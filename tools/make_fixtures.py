"""Build tests/fixtures/synthetic.{docx,pptx,xlsx}: small files holding every structure lingoffice must survive.

The .docx is written by hand (plain XML); the .pptx and .xlsx start from python-pptx / openpyxl and get the missing
structures injected. Dev-only: needs `pip install python-pptx openpyxl`; lingoffice itself uses the standard library.
  python tools/make_fixtures.py
"""
import io
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'tests', 'fixtures')

NS = ('xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:o="urn:schemas-microsoft-com:office:office" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:v="urn:schemas-microsoft-com:vml" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:w10="urn:schemas-microsoft-com:office:word" '
      'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'mc:Ignorable="w14"')


def r(text, rpr='', space=True):
    sp = ' xml:space="preserve"' if space else ''
    return f'<w:r>{"<w:rPr>" + rpr + "</w:rPr>" if rpr else ""}<w:t{sp}>{text}</w:t></w:r>'


def docx():
    body = []
    body.append('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' + r('Annual report of the association') + '</w:p>')
    # mixed formatting + spell-check split runs (same format, different rsid) + proofErr between them
    body.append('<w:p w14:paraId="00000001">' + r('This is ') + r('important', '<w:b/>') + r(' and ')
                + r('this part is italic', '<w:i/>') + r(' while the rest is ')
                + '<w:proofErr w:type="spellStart"/>'
                + '<w:r w:rsidR="00AB12CD"><w:t xml:space="preserve">spell</w:t></w:r>'
                + '<w:proofErr w:type="spellEnd"/>'
                + '<w:r w:rsidR="00EF3456"><w:t>checked text.</w:t></w:r></w:p>')
    # hyperlink in the middle of a sentence, bookmark around it
    body.append('<w:p>' + r('Please ') + '<w:bookmarkStart w:id="1" w:name="link"/>'
                + '<w:hyperlink r:id="rIdLink" w:history="1">'
                + r('visit our website', '<w:rStyle w:val="Hyperlink"/><w:color w:val="0563C1"/><w:u w:val="single"/>')
                + '</w:hyperlink><w:bookmarkEnd w:id="1"/>' + r(' to read the full statement.') + '</w:p>')
    # footnote reference in mid-sentence
    body.append('<w:p>' + r('Membership grew by twelve percent') +
                '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr>'
                '<w:footnoteReference w:id="1"/></w:r>' + r(' compared with the previous year.') + '</w:p>')
    # line break and tab inside runs
    body.append('<w:p><w:r><w:t>First line of the address</w:t><w:br/><w:t>Second line of the address</w:t></w:r></w:p>')
    body.append('<w:p><w:r><w:t>Name:</w:t><w:tab/><w:t>John Smith, treasurer</w:t></w:r></w:p>')
    # complex field in the middle (PAGEREF) – its result must not be translated
    body.append('<w:p>' + r('See page ') + '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                '<w:r><w:instrText xml:space="preserve"> PAGEREF link \\h </w:instrText></w:r>'
                '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
                '<w:r><w:fldChar w:fldCharType="end"/></w:r>' + r(' for the details of the vote.') + '</w:p>')
    # table
    cells = [['Item', 'Amount in euro'], ['Annual fees', '1200'], ['Donations from members', '350']]
    rows = ''.join('<w:tr>' + ''.join(f'<w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr><w:p>{r(c)}</w:p></w:tc>'
                                      for c in row) + '</w:tr>' for row in cells)
    body.append('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
                '<w:tblBorders><w:top w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/>'
                '<w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders></w:tblPr>'
                '<w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/></w:tblGrid>' + rows + '</w:tbl>')
    # text box (modern shape + VML fallback), anchored in a paragraph with its own text
    tb = ('<w:txbxContent><w:p>' + r('Text inside the box, ') + r('with bold words', '<w:b/>') + r(' inside.')
          + '</w:p></w:txbxContent>')
    body.append('<w:p>' + r('Paragraph holding a text box. ') +
                '<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
                '<wp:anchor distT="0" distB="0" distL="114300" distR="114300" simplePos="0" relativeHeight="1" '
                'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                '<wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH>'
                '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
                '<wp:extent cx="2400000" cy="600000"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapSquare wrapText="bothSides"/>'
                '<wp:docPr id="1" name="Text Box 1"/><wp:cNvGraphicFramePr/>'
                '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
                '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2400000" cy="600000"/>'
                '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:ln><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></wps:spPr>'
                f'<wps:txbx>{tb}</wps:txbx><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing>'
                '</mc:Choice><mc:Fallback><w:pict><v:shape id="tb1" style="width:189pt;height:47pt" type="#_x0000_t202">'
                f'<v:textbox>{tb}</v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>'
                + r('Text after the box.') + '</w:p>')
    # page break, then a paragraph of numbers only (must not be sent)
    body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
    body.append('<w:p>' + r('2024 – 2025: 12,5 %') + '</w:p>')
    body.append('<w:p>' + r('Last paragraph with ') + r('red', '<w:color w:val="FF0000"/>') + r(' colour.') + '</w:p>')
    body.append('<w:sectPr><w:headerReference w:type="default" r:id="rIdH1"/><w:footerReference w:type="default" r:id="rIdF1"/>'
                '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1417" w:right="1417" w:bottom="1417" w:left="1417" '
                'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>')
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {NS}><w:body>{"".join(body)}</w:body></w:document>'
    header = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr {NS}><w:p>' + r('Confidential, page ')
              + '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
              '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
              + r(' of ') + '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>2</w:t></w:r></w:fldSimple></w:p></w:hdr>')
    footer = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:ftr {NS}><w:p><w:r><w:t>Association report</w:t>'
              '<w:tab/><w:t>Draft for the general meeting</w:t></w:r></w:p></w:ftr>')
    footnotes = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:footnotes {NS}>'
                 '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
                 '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
                 '<w:footnote w:id="1"><w:p><w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr>'
                 '<w:footnoteRef/></w:r>' + r(' Source: membership register, closed on ') + r('31 December', '<w:i/>')
                 + r(' of last year.') + '</w:p></w:footnote></w:footnotes>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles {NS}>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
              '<w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
              '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="0563C1"/>'
              '<w:u w:val="single"/></w:rPr></w:style>'
              '<w:style w:type="character" w:styleId="FootnoteReference"><w:name w:val="footnote reference"/>'
              '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>'
              '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style></w:styles>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
          '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
          '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    drels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rIdS" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
             '<Relationship Id="rIdH1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
             '<Relationship Id="rIdF1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
             '<Relationship Id="rIdFn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>'
             '<Relationship Id="rIdLink" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
             'Target="https://example.org/statement" TargetMode="External"/></Relationships>')
    with zipfile.ZipFile(os.path.join(OUT, 'synthetic.docx'), 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', ct)
        z.writestr('_rels/.rels', rels)
        z.writestr('word/document.xml', document)
        z.writestr('word/_rels/document.xml.rels', drels)
        z.writestr('word/styles.xml', styles)
        z.writestr('word/header1.xml', header)
        z.writestr('word/footer1.xml', footer)
        z.writestr('word/footnotes.xml', footnotes)


def pptx():
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from lxml import etree
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = 'Quarterly results of the project'
    tf = s.placeholders[1].text_frame
    tf.text = 'Revenue grew in every region'
    p = tf.add_paragraph()
    a = p.add_run(); a.text = 'The '
    b = p.add_run(); b.text = 'northern office'; b.font.bold = True
    c = p.add_run(); c.text = ' signed three new contracts.'
    p2 = tf.add_paragraph()
    r1 = p2.add_run(); r1.text = 'Read the press release'
    r1.hyperlink.address = 'https://example.org/press'
    r2 = p2.add_run(); r2.text = ' on our website.'
    p3 = tf.add_paragraph()
    r3 = p3.add_run(); r3.text = 'First line of the slogan'
    p3.add_line_break()
    r4 = p3.add_run(); r4.text = 'second line of the slogan'
    s.notes_slide.notes_text_frame.text = 'Speaker notes: remind the audience about the deadline in March.'
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = 'Budget table'
    tbl = s2.shapes.add_table(3, 2, Inches(1), Inches(2), Inches(6), Inches(1.5)).table
    for i, row in enumerate([['Category', 'Share'], ['Personnel costs', '64 %'], ['Travel and meetings', '11 %']]):
        for j, val in enumerate(row):
            tbl.cell(i, j).text = val
    box = s2.shapes.add_textbox(Inches(1), Inches(4), Inches(6), Inches(1)).text_frame
    box.text = 'Slide number: '
    # slide-number field after the text
    pe = box.paragraphs[0]._p
    A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
    fld = etree.SubElement(pe, f'{{{A}}}fld', id='{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}', type='slidenum')
    etree.SubElement(fld, f'{{{A}}}rPr', lang='en-US')
    t = etree.SubElement(fld, f'{{{A}}}t'); t.text = '2'
    s2.notes_slide.notes_text_frame.text = 'Numbers are provisional until the audit.'
    prs.save(os.path.join(OUT, 'synthetic.pptx'))


def xlsx():
    import openpyxl
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Budget'
    ws['A1'] = 'Budget overview for the year'
    ws['A2'] = 'Personnel costs'
    ws['B2'] = 12000
    ws['A3'] = 'Travel and meetings'
    ws['B3'] = 2100.5
    ws['A4'] = CellRichText(['Total ', TextBlock(InlineFont(b=True), 'including VAT'), ' for the year'])
    ws['B4'] = '=SUM(B2:B3)'
    ws['A5'] = 'REF-2024-001'
    ws['A6'] = '2024'
    ws2 = wb.create_sheet('Notes')
    ws2['A1'] = 'Approved by the board in March'
    ws2['A2'] = 'Personnel costs'  # same string as on sheet 1: shared once
    buf = io.BytesIO()
    wb.save(buf)
    # inject an inline string cell and a formula with a cached text result into sheet 2
    zin = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    path = os.path.join(OUT, 'synthetic.xlsx')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == 'xl/worksheets/sheet2.xml':
                s = data.decode()
                s = s.replace('</row></sheetData>',
                              '</row><row r="3"><c r="A3" t="inlineStr"><is><t>Inline string written by another tool</t></is></c>'
                              '<c r="B3" t="str"><f>"Total: "&amp;Budget!B4</f><v>Total: 14100.5</v></c></row></sheetData>')
                data = s.encode()
            zout.writestr(item, data)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    docx()
    pptx()
    xlsx()
    print('written to', os.path.normpath(OUT))
