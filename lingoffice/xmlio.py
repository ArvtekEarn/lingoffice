"""Parse and re-serialize OOXML parts with ElementTree without losing namespace declarations.

ElementTree drops declarations of namespaces no element uses, but Office files reference prefixes in
mc:Ignorable="w14 wp14 ..."; a missing declaration makes Word refuse the file. So we put every
declaration of the original root element back, and keep the original XML declaration.
"""
import re
import xml.etree.ElementTree as ET

_DECL = re.compile(rb'^\s*<\?xml[^>]*\?>\s*')
_NS = re.compile(rb'xmlns(?::([\w.\-]+))?="([^"]*)"')


def _root_decls(data):
    body = _DECL.sub(b'', data, count=1)
    m = re.search(rb'<[^?!][^>]*>', body)
    return [(p.decode() if p else '', u.decode()) for p, u in _NS.findall(m.group(0))] if m else []


def parse(data):
    """Return (root, ctx). ctx is needed by serialize()."""
    decl = _DECL.match(data)
    decls = _root_decls(data)
    # every declaration anywhere in the part, for prefix choice
    allns = {}
    for p, u in _NS.findall(data):
        allns.setdefault(u.decode(), p.decode() if p else '')
    root = ET.fromstring(data)
    return root, {'decl': decl.group(0).strip() if decl else b'', 'decls': decls, 'allns': allns}


def serialize(root, ctx):
    saved = dict(ET._namespace_map)
    try:
        ET._namespace_map.clear()
        ET._namespace_map.update({
            "http://www.w3.org/XML/1998/namespace": "xml",
        })
        used = set()
        for uri, prefix in ctx['allns'].items():
            if uri != "http://www.w3.org/XML/1998/namespace" and prefix not in used:
                ET._namespace_map[uri] = prefix
                used.add(prefix)
        out = ET.tostring(root, encoding='unicode')
    finally:
        ET._namespace_map.clear()
        ET._namespace_map.update(saved)
    # put back root declarations ElementTree left out
    m = re.match(r'<[^>]*?(/?>)', out)
    head = m.group(0)
    have = set((p or '') for p, _ in re.findall(r'xmlns(?::([\w.\-]+))?="([^"]*)"', head))
    missing = ''.join(
        (f' xmlns:{p}="{u}"' if p else f' xmlns="{u}"') for p, u in ctx['decls'] if p not in have)
    if missing:
        end = m.group(1)
        head = head[:-len(end)] + missing + end
        out = head + out[m.end():]
    body = out.encode('utf-8')
    decl = ctx['decl'] or b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    return decl + b'\r\n' + body
