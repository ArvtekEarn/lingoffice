"""Open a .docx / .pptx / .xlsx, list its paragraphs, write a translated copy. The original is never modified."""
import re
import zipfile

from . import model, xmlio

WORD_PARTS = re.compile(r'^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$')
PPT_PARTS = re.compile(r'^ppt/(slides/slide\d+|notesSlides/notesSlide\d+)\.xml$')
XL_PARTS = re.compile(r'^xl/(sharedStrings|worksheets/sheet\d+)\.xml$')


class UnsupportedFile(Exception):
    pass


def kind_of(path):
    p = str(path).lower()
    for ext in ('docx', 'pptx', 'xlsx'):
        if p.endswith('.' + ext) or p.endswith('.' + ext[:-1] + 'm'):
            return ext
    raise UnsupportedFile(f'{path}: only .docx, .pptx and .xlsx are supported (old .doc/.ppt/.xls: save as the new format first)')


class Document:
    def __init__(self, path):
        self.path = str(path)
        self.kind = kind_of(path)
        try:
            self.zip = zipfile.ZipFile(self.path)
        except zipfile.BadZipFile:
            raise UnsupportedFile(f'{path}: not an Office Open XML file (or it is password-protected)')
        names = self.zip.namelist()
        if 'EncryptedPackage' in names:
            raise UnsupportedFile(f'{path}: the file is encrypted; remove the password first')
        pat = {'docx': WORD_PARTS, 'pptx': PPT_PARTS, 'xlsx': XL_PARTS}[self.kind]
        self.parts = {}  # name -> (root, ctx, paras)
        for name in sorted(names, key=_natural):
            if not pat.match(name):
                continue
            data = self.zip.read(name)
            if self.kind == 'xlsx' and name.startswith('xl/worksheets/') and b'inlineStr' not in data:
                continue  # nothing translatable in this sheet (shared strings live in sharedStrings.xml)
            root, ctx = xmlio.parse(data)
            dialect = {'docx': model.Word, 'pptx': model.Drawing, 'xlsx': model.Sheet}[self.kind]()
            # in sheets, <is> occurs only in inline-string cells; formulas and numbers use <f>/<v> and are left alone
            self.parts[name] = (root, ctx, model.extract(root, dialect))

    def paragraphs(self):
        for name, (_r, _c, paras) in self.parts.items():
            for p in paras:
                yield name, p

    def save(self, out_path):
        for _name, (_r, _c, paras) in self.parts.items():
            model.commit(paras)
        with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zout:
            for item in self.zip.infolist():
                if item.filename in self.parts:
                    root, ctx, _ = self.parts[item.filename]
                    data = xmlio.serialize(root, ctx)
                else:
                    data = self.zip.read(item.filename)
                # [Content_Types].xml must stay first; infolist() keeps the original order
                zout.writestr(item, data, compress_type=zipfile.ZIP_STORED if item.compress_type == 0 else zipfile.ZIP_DEFLATED)

    def close(self):
        self.zip.close()


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]
