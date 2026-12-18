# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
from PIL import Image

from pishow.metadata import format_exposure, parse_exif_datetime, read_metadata

from .conftest import make_jpeg


def test_exif(tmp_path):
    path = make_jpeg(tmp_path / "a.jpg", (60, 40), {
        0x010F: "FUJIFILM", 0x0110: "X-T30", 0x9003: "2023:05:01 08:09:10",
        0x829A: 0.004, 0x829D: 5.6, 0x8827: 200, 0x0112: 6,
    })
    with Image.open(path) as img:
        md = read_metadata(img)
    assert md.camera == "FUJIFILM X-T30"
    assert md.taken_at == "2023-05-01T08:09:10"
    assert md.exposure_time == "1/250"
    assert md.f_number == 5.6
    assert md.iso == 200
    assert (md.width, md.height) == (40, 60)  # orientation 6: rotated


def test_no_metadata(tmp_path):
    path = make_jpeg(tmp_path / "b.jpg")
    with Image.open(path) as img:
        md = read_metadata(img)
    assert md.taken_at is None and md.camera is None


def test_xmp_title_and_keywords(tmp_path):
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
           b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           b'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/" '
           b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="4">'
           b'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">Am See</rdf:li></rdf:Alt></dc:title>'
           b'<dc:subject><rdf:Bag><rdf:li>See</rdf:li><rdf:li>Berge</rdf:li></rdf:Bag></dc:subject>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    path = tmp_path / "c.jpg"
    Image.new("RGB", (10, 10)).save(path, "JPEG", xmp=xmp)
    with Image.open(path) as img:
        md = read_metadata(img)
    assert md.title == "Am See"
    assert md.keywords == ["See", "Berge"]
    assert md.rating == 4


def test_helpers():
    assert parse_exif_datetime("0000:00:00 00:00:00") is None
    assert parse_exif_datetime("2020:02:03 04:05:06") == "2020-02-03T04:05:06"
    assert format_exposure(2) == "2"
    assert format_exposure((1, 60)) == "1/60"


def test_artist_from_exif_and_xmp(tmp_path):
    path = make_jpeg(tmp_path / "artist.jpg", exif={0x013B: "Ada Lovelace"})
    with Image.open(path) as img:
        assert read_metadata(img).artist == "Ada Lovelace"
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
           b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           b'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/">'
           b'<dc:creator><rdf:Seq><rdf:li>Grace Hopper</rdf:li></rdf:Seq></dc:creator>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    path = tmp_path / "creator.jpg"
    Image.new("RGB", (10, 10)).save(path, "JPEG", xmp=xmp)
    with Image.open(path) as img:
        assert read_metadata(img).artist == "Grace Hopper"


def test_place_from_xmp(tmp_path):
    xmp = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
           'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           '<rdf:Description xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
           'xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/" '
           'Iptc4xmpCore:Location="Stephansplatz" photoshop:City="Wien" '
           'photoshop:Country="Österreich"/>'
           '</rdf:RDF></x:xmpmeta>').encode()
    path = tmp_path / "d.jpg"
    Image.new("RGB", (10, 10)).save(path, "JPEG", xmp=xmp)
    with Image.open(path) as img:
        assert read_metadata(img).place == "Stephansplatz, Wien, Österreich"
