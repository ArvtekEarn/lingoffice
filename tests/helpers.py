import collections
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FIX = os.path.join(ROOT, 'tests', 'fixtures')

from lingoffice import document, fake  # noqa: E402

TEXT_TAGS = {'{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'}
LAYOUT_TEXT = {'{http://schemas.openxmlformats.org/wordprocessingml/2006/main}' + t for t in ('tab', 'br', 'cr')}

# big files fetched on first use (open licences, see tests/fixtures/SOURCES.md)
REMOTE = {
    'en.pptx': ('https://www.sodha.be/api/access/datafile/6688?gbrecs=true',
                'c1abbb2d4891000a1009267d85bcf88091472037cb720827a7dafcfae632313b'),
}


def remote(name):
    url, sha = REMOTE[name]
    cache = os.path.join(os.path.expanduser('~'), '.cache', 'lingoffice-test-files')
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, name)
    if not os.path.exists(path):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'lingoffice-tests'})
            with urllib.request.urlopen(req, timeout=120) as r, open(path + '.part', 'wb') as f:
                shutil.copyfileobj(r, f)
            os.replace(path + '.part', path)
        except Exception:
            return None
    if hashlib.sha256(open(path, 'rb').read()).hexdigest() != sha:
        return None
    return path


def sample_files():
    files = sorted(glob.glob(os.path.join(FIX, 'synthetic.*'))) + sorted(glob.glob(os.path.join(FIX, 'real', '*')))
    p = remote('en.pptx')
    if p:
        files.append(p)
    return files


def node_counts(path, parts, ignore=()):
    c = collections.Counter()
    with zipfile.ZipFile(path) as z:
        for name in parts:
            for el in ET.fromstring(z.read(name)).iter():
                if el.tag not in TEXT_TAGS and el.tag not in ignore:
                    c[el.tag] += 1
    return c


def para_texts(path):
    d = document.Document(path)
    try:
        return [(name, p.translatable, p.text()) for name, p in d.paragraphs()]
    finally:
        d.close()


def untouched_parts_equal(src, dst, parts):
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst) as b:
        if a.namelist() != b.namelist():
            return False, 'part list differs'
        for n in a.namelist():
            if n not in parts and a.read(n) != b.read(n):
                return False, n
    return True, ''


def ignorable_prefixes_declared(path, parts):
    """mc:Ignorable="w14 wp14" needs xmlns:w14 / xmlns:wp14 on the element; Word refuses the file otherwise."""
    with zipfile.ZipFile(path) as z:
        for n in parts:
            data = z.read(n).decode('utf-8')
            for m in re.finditer(r'<([\w:]+)\s[^>]*?mc:Ignorable="([^"]*)"[^>]*>', data):
                head = m.group(0)
                for pfx in m.group(2).split():
                    if f'xmlns:{pfx}=' not in head:
                        return False, f'{n}: {pfx}'
    return True, ''


def soffice():
    for c in (os.environ.get('LINGOFFICE_SOFFICE'),
              os.path.expanduser('~/opt/lo/squashfs-root/opt/libreoffice25.8/program/soffice.bin'),
              shutil.which('soffice'), shutil.which('libreoffice')):
        if c and os.path.exists(c):
            return c
    return None


def libreoffice_pdf(files):
    """Convert files to PDF with headless LibreOffice. Returns {file: pdf size or 0}; None if LibreOffice is missing."""
    exe = soffice()
    if not exe:
        return None
    out = tempfile.mkdtemp(prefix='lingoffice-lo-')
    prof = tempfile.mkdtemp(prefix='lingoffice-lo-profile-')
    env = dict(os.environ, SAL_USE_VCLPLUGIN='svp')
    cmd = [exe, '--headless', '--norestore', f'-env:UserInstallation=file://{prof}', '--convert-to', 'pdf',
           '--outdir', out] + list(files)
    for _ in range(2):  # a fresh profile makes the first start exit with 81 ("restart needed")
        rc = subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900).returncode
        if rc != 81:
            break
    res = {}
    for f in files:
        pdf = os.path.join(out, os.path.splitext(os.path.basename(f))[0] + '.pdf')
        res[f] = os.path.getsize(pdf) if os.path.exists(pdf) else 0
    shutil.rmtree(prof, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    return res
