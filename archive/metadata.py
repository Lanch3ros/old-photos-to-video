"""metadata.py : write EXIF, XMP and IPTC into a JPEG without re-encoding it (no exiftool on this Mac).

The picture data is copied byte for byte; only the metadata segments are replaced. Every call writes
the whole record again (date, description, keywords, people, face regions), so it can be re-run.

    rec = {"date": "1970-12", "time": "12:00:00", "description": "...", "keywords": [...],
           "people": [...], "regions": [{"name": ..., "x": cx, "y": cy, "w": w, "h": h}]}
    write(path, rec)         # x, y = centre, all four as shares of the width / height
    read(path) -> dict       # what is in the file now (for checks)
"""
import os
import re
import struct
from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image

XMP_HEAD = b"http://ns.adobe.com/xap/1.0/\x00"
EXIF_HEAD = b"Exif\x00\x00"
PS_HEAD = b"Photoshop 3.0\x00"


def _segments(data):
    """(marker, payload) pairs before the scan, and the bytes from the scan on."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    i, segs = 2, []
    while True:
        if data[i] != 0xFF:
            raise ValueError("bad JPEG structure")
        while data[i] == 0xFF:
            i += 1
        m = data[i]
        i += 1
        if m == 0xDA:
            return segs, data[i - 2:]
        if 0xD0 <= m <= 0xD7 or m == 0x01:
            segs.append((m, b""))
            continue
        n = struct.unpack(">H", data[i:i + 2])[0]
        segs.append((m, data[i + 2:i + n]))
        i += n


def _ours(m, p):
    return (m == 0xE1 and (p.startswith(EXIF_HEAD) or p.startswith(XMP_HEAD))) or \
           (m == 0xED and p.startswith(PS_HEAD))


def _seg(m, payload):
    if len(payload) + 2 > 65535:
        raise ValueError("metadata segment too large")
    return b"\xff" + bytes([m]) + struct.pack(">H", len(payload) + 2) + payload


def _date_parts(date):
    """'1970', '1970-12' or '1970-12-24' -> (year, month or None, day or None)."""
    m = re.fullmatch(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", date or "")
    if not m:
        return None
    y, mo, d = m.groups()
    return int(y), int(mo) if mo else None, int(d) if d else None


def _exif(rec):
    ex = Image.Exif()
    ex[0x0112] = 1                                            # upright (macOS ignores IFD0 without it)
    if rec.get("description"):
        ex[0x010E] = rec["description"].encode("utf-8")       # ImageDescription (UTF-8, as most tools)
    parts = _date_parts(rec.get("date"))
    if parts:
        y, mo, d = parts
        stamp = f"{y:04d}:{mo or 1:02d}:{d or 1:02d} {rec.get('time') or '12:00:00'}"
        ifd = ex.get_ifd(0x8769)
        ifd[0x9003] = stamp                                   # DateTimeOriginal
        ifd[0x9004] = stamp                                   # DateTimeDigitized (same: no camera)
    return ex.tobytes()


def _alt(text):
    return f'<rdf:Alt><rdf:li xml:lang="x-default">{escape(text)}</rdf:li></rdf:Alt>'


def _bag(items):
    return "<rdf:Bag>" + "".join(f"<rdf:li>{escape(t)}</rdf:li>" for t in items) + "</rdf:Bag>"


def _xmp(rec, size):
    attrs, body = [], []
    parts = _date_parts(rec.get("date"))
    if parts:
        y, mo, d = parts
        attrs.append(f'photoshop:DateCreated="{rec["date"]}"')
        attrs.append(f'exif:DateTimeOriginal="{y:04d}-{mo or 1:02d}-{d or 1:02d}T{rec.get("time") or "12:00:00"}"')
    if rec.get("description"):
        body.append(f"<dc:description>{_alt(rec['description'])}</dc:description>")
    if rec.get("title"):
        body.append(f"<dc:title>{_alt(rec['title'])}</dc:title>")
    if rec.get("keywords"):
        body.append(f"<dc:subject>{_bag(rec['keywords'])}</dc:subject>")
    if rec.get("people"):
        body.append(f"<Iptc4xmpExt:PersonInImage>{_bag(rec['people'])}</Iptc4xmpExt:PersonInImage>")
    if rec.get("regions"):
        w, h = size
        lis = "".join(
            '<rdf:li><rdf:Description mwg-rs:Name="{n}" mwg-rs:Type="Face">'
            '<mwg-rs:Area stArea:x="{x:.5f}" stArea:y="{y:.5f}" stArea:w="{w:.5f}" stArea:h="{h:.5f}" '
            'stArea:unit="normalized"/></rdf:Description></rdf:li>'.format(
                n=escape(r["name"], {'"': "&quot;"}), x=r["x"], y=r["y"], w=r["w"], h=r["h"])
            for r in rec["regions"])
        body.append(f'<mwg-rs:Regions rdf:parseType="Resource"><mwg-rs:AppliedToDimensions stDim:w="{w}" '
                    f'stDim:h="{h}" stDim:unit="pixel"/><mwg-rs:RegionList><rdf:Bag>{lis}</rdf:Bag>'
                    f"</mwg-rs:RegionList></mwg-rs:Regions>")
    packet = (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" xmlns:exif="http://ns.adobe.com/exif/1.0/" '
        'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" '
        'xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/" '
        'xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#" '
        'xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#" '
        + " ".join(attrs) + ">" + "".join(body) +
        "</rdf:Description></rdf:RDF></x:xmpmeta>" + " " * 400 + '<?xpacket end="w"?>')
    return XMP_HEAD + packet.encode("utf-8")


def _iim(rec_no, ds, value):
    if len(value) > 32767:
        raise ValueError("IPTC value too long")
    return b"\x1c" + bytes([rec_no, ds]) + struct.pack(">H", len(value)) + value


def _cut(text, limit):
    b = text.encode("utf-8")
    while len(b) > limit:
        text = text[:-1]
        b = text.encode("utf-8")
    return b


def _iptc(rec):
    data = _iim(1, 90, b"\x1b%G") + _iim(2, 0, struct.pack(">H", 4))   # UTF-8, record version 4
    parts = _date_parts(rec.get("date"))
    if parts:
        y, mo, d = parts
        data += _iim(2, 55, f"{y:04d}{mo or 0:02d}{d or 0:02d}".encode())   # 00 = not known
    if rec.get("title"):
        data += _iim(2, 5, _cut(rec["title"], 64))
    for k in list(dict.fromkeys((rec.get("keywords") or []) + (rec.get("people") or []))):
        data += _iim(2, 25, _cut(k, 64))
    if rec.get("description"):
        data += _iim(2, 120, _cut(rec["description"], 2000))
    res = b"8BIM" + struct.pack(">H", 0x0404) + b"\x00\x00" + struct.pack(">I", len(data)) + data
    if len(data) % 2:
        res += b"\x00"
    return PS_HEAD + res


def write(path, rec):
    """Replace the file's EXIF / XMP / IPTC with rec. Picture bytes are untouched (checked).
    Returns False, without touching the file, when it already holds exactly that."""
    data = open(path, "rb").read()
    segs, scan = _segments(data)
    with Image.open(BytesIO(data)) as im:
        size = im.size
    keep = [(m, p) for m, p in segs if not _ours(m, p)]
    head = [s for s in keep if s[0] == 0xE0]                   # JFIF stays first
    rest = [s for s in keep if s[0] != 0xE0]
    new = [(0xE1, _exif(rec)), (0xE1, _xmp(rec, size)), (0xED, _iptc(rec))]
    out = b"\xff\xd8" + b"".join(_seg(m, p) for m, p in head + new + rest) + scan
    if _segments(out)[1] != scan:
        raise RuntimeError("picture data would change")
    if out == data:
        return False                                           # already so: the file is left alone
    tmp = str(path) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(out)
    os.replace(tmp, path)
    return True


def read(path):
    """What the file holds now: date, description, keywords, people, regions (for checks)."""
    out = {}
    with Image.open(path) as im:
        ex = im.getexif()
        if 0x010E in ex:
            v = ex[0x010E]
            if isinstance(v, str):                            # Pillow reads ASCII fields as Latin-1
                try:
                    v = v.encode("latin-1")
                except UnicodeEncodeError:
                    v = v.encode("utf-8")
            out["exif_description"] = v.rstrip(b"\x00").decode("utf-8", "replace")
        dto = ex.get_ifd(0x8769).get(0x9003)
        if dto:
            out["exif_date"] = dto
        xmp = im.info.get("xmp")
    segs, _ = _segments(open(path, "rb").read())
    for m, p in segs:
        if m == 0xE1 and p.startswith(XMP_HEAD):
            xmp = p[len(XMP_HEAD):].decode("utf-8")
            out["xmp_date"] = (re.findall(r'photoshop:DateCreated="([^"]*)"', xmp) or [None])[0]
            d = re.findall(r"<dc:description>.*?<rdf:li[^>]*>(.*?)</rdf:li>", xmp, re.S)
            out["xmp_description"] = d[0] if d else None
            out["xmp_people"] = re.findall(r"<rdf:li>(.*?)</rdf:li>", (re.findall(
                r"<Iptc4xmpExt:PersonInImage>(.*?)</Iptc4xmpExt:PersonInImage>", xmp, re.S) or [""])[0])
            out["xmp_regions"] = re.findall(r'mwg-rs:Name="([^"]*)"', xmp)
        if m == 0xED and p.startswith(PS_HEAD):
            iim, j = {}, p.find(b"8BIM\x04\x04")            # the IPTC resource block
            data = b""
            if j >= 0:
                k = j + 6 + 1 + p[j + 6]                        # Pascal-string name, padded to even
                k += (1 + p[j + 6]) % 2
                size = struct.unpack(">I", p[k:k + 4])[0]
                data = p[k + 4:k + 4 + size]
            i = 0
            while i < len(data) - 4 and data[i] == 0x1C:
                r, ds, n = data[i + 1], data[i + 2], struct.unpack(">H", data[i + 3:i + 5])[0]
                iim.setdefault(f"{r}:{ds}", []).append(data[i + 5:i + 5 + n])
                i += 5 + n
            out["iptc_date"] = iim.get("2:55", [b""])[0].decode()
            out["iptc_description"] = iim.get("2:120", [b""])[0].decode("utf-8")
            out["iptc_keywords"] = [k.decode("utf-8") for k in iim.get("2:25", [])]
    return out
