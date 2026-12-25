# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from pishow import imaging

from .conftest import make_jpeg


@pytest.mark.parametrize("fit", ["blur", "contain", "cover", "auto"])
def test_compose_has_screen_size(tmp_path, fit):
    img = imaging.open_image(make_jpeg(tmp_path / "a.jpg", (400, 1000)), (320, 180))
    out = imaging.compose(img, (320, 180), fit)
    assert out.size == (320, 180) and out.mode == "RGB"


def test_open_applies_orientation(tmp_path):
    img = imaging.open_image(make_jpeg(tmp_path / "a.jpg", (60, 40), {0x0112: 6}))
    assert img.size == (40, 60)


def test_transparent_png_on_black(tmp_path):
    path = tmp_path / "t.png"
    Image.new("RGBA", (10, 10), (255, 0, 0, 0)).save(path)
    assert imaging.open_image(path).getpixel((5, 5)) == (0, 0, 0)


def test_is_image():
    assert imaging.is_image("A.JPG")
    assert not imaging.is_image(".hidden.jpg")
    assert not imaging.is_image("notes.txt")


def test_overlay_box_and_info_image():
    from pishow.display.render import info_image, overlay_box

    assert overlay_box([], (640, 360), 3, 50) is None
    box, (x, y) = overlay_box(["Ein sehr langer Titel " * 10, "4. Juli 2021"], (640, 360),
                              4, 0)
    assert box.mode == "RGBA"
    assert x >= 0 and x + box.width <= 640 and y + box.height <= 360
    assert info_image((320, 180), "pishow", ["a", "b"]).size == (320, 180)


def test_auto_fills_with_landscape_and_blurs_portrait():
    red = Image.new("RGB", (400, 300), (255, 0, 0))
    out = imaging.compose(red, (320, 180), "auto")
    assert out.getpixel((0, 90)) == (255, 0, 0)  # cropped to fill, no background
    tall = Image.new("RGB", (300, 400), (255, 0, 0))
    out = imaging.compose(tall, (320, 180), "auto")
    assert out.getpixel((0, 90)) != (255, 0, 0)  # blurred, darkened background at the edge
    assert out.getpixel((160, 90)) == (255, 0, 0)



def test_matching_formats_fill_the_screen_also_square_ones():
    """ADR 0065: landscape and square pictures fill a landscape screen."""
    assert imaging.shape(400, 300) == "landscape" and imaging.shape(300, 400) == "portrait"
    assert imaging.shape(1000, 960) == "square" and imaging.shape(1000, 940) == "landscape"
    for size in ((400, 300), (300, 300)):
        out = imaging.compose(Image.new("RGB", size, (255, 0, 0)), (320, 180), "matching")
        assert out.size == (320, 180) and out.getpixel((0, 90)) == (255, 0, 0)
    # a portrait picture that comes anyway (a picture address): blurred background
    out = imaging.compose(Image.new("RGB", (300, 400), (255, 0, 0)), (320, 180), "matching")
    assert out.getpixel((0, 90)) != (255, 0, 0) and out.getpixel((160, 90)) == (255, 0, 0)
    # a portrait screen fills with portrait pictures
    out = imaging.compose(Image.new("RGB", (300, 400), (255, 0, 0)), (180, 320), "matching")
    assert out.getpixel((90, 0)) == (255, 0, 0)


def test_overlay_box_keeps_the_distances_from_the_edges():
    from pishow.display.render import overlay_box

    box, (x, y) = overlay_box(["Titel"], (1000, 500), 4, 50, 10)
    # always bottom left (ADR 0056), the same distance from both edges (ADR 0075)
    assert (x, 500 - y - box.height) == (50, 50)
    box, (x, y) = overlay_box(["Titel"], (1000, 500), 4, 50, 0)
    assert (x, y + box.height) == (0, 500)


def test_text_and_box_have_their_own_opacity():
    from pishow.display.render import boxed, card_box, overlay_box
    from pishow.infocards import parse

    def alphas(img):
        return {img.getpixel((x, y))[3] for x in range(img.width) for y in range(img.height)}

    solid, _ = overlay_box(["Titel"], (1000, 500), 4, 0, 5)
    faint, _ = overlay_box(["Titel"], (1000, 500), 4, 0, 5, opacity_pct=40)
    assert max(alphas(solid)) == 255 and max(alphas(faint)) <= 103  # the text shows through
    boxed_text, _ = overlay_box(["Titel"], (1000, 500), 4, 60, 5, opacity_pct=40)
    assert boxed_text.getpixel((3, boxed_text.height // 2))[3] == 153  # the box keeps its own
    card, _ = card_box(parse("Wetter"), (1000, 500), 30, 4, 0, 5, opacity_pct=40)
    assert max(alphas(card)) <= 103
    tile = Image.new("RGB", (40, 40), (255, 255, 255))
    assert boxed(tile, 0).size == (40, 40)  # no box: the tile as it is
    framed = boxed(tile, 50, 50)
    assert framed.width > 40 and framed.getpixel((1, framed.height // 2))[3] == 128
    assert 190 <= framed.getpixel((20, 20))[3] <= 192  # 50 % white over 50 % black


def test_qr_code_in_a_corner_and_the_text_stops_before_it():
    from pishow.display.render import corner, overlay_box, qr_image

    qr = qr_image("http://192.0.2.10:8080/", 120)
    assert qr is not None and qr.width == qr.height and qr.width <= 120
    assert qr.getpixel((0, 0)) == (255, 255, 255)  # quiet zone
    assert corner((1000, 500), qr.size, "bottom-right", (20, 15)) == (
        1000 - 20 - qr.width, 500 - 15 - qr.height)
    long = ["Ein sehr langer Titel " * 20]
    free, _ = overlay_box(long, (1000, 500), 4, 50, 4)
    box, (x, _) = overlay_box(long, (1000, 500), 4, 50, 4, 300)
    assert x == 20 and x + box.width <= 1000 - 300 < x + free.width


@pytest.mark.parametrize("name", ["atkinson", "cabin", "crimson", "arvo", "comic"])
def test_overlay_fonts_are_shipped_and_fall_back_for_missing_signs(name):
    from pishow.display.render import overlay_box, overlay_font

    for bold in (False, True):
        face = overlay_font(name, bold, 40)
        # ★ is in none of the shipped fonts: it comes from the fallback, not as a box
        runs = face.runs("Fjord ★★★")
        assert runs[0][0] is face.primary and runs[-1] == (face.fallback, "★★★")
        assert face.getlength("Fjord ★") > face.getlength("Fjord")
    plain, _ = overlay_box(["Fjord ★"], (1000, 500), 4, 50, font_name=name)
    bold, _ = overlay_box(["Fjord ★"], (1000, 500), 4, 50, font_name=name,
                          bold=True)
    # bold looks different; its width depends on the font and the layout engine (raqm)
    assert bold.tobytes() != plain.tobytes()


def test_unknown_overlay_font_uses_the_default():
    from pishow.display.render import overlay_box

    a, _ = overlay_box(["Fjord"], (1000, 500), 4, 50, font_name="nothing")
    b, _ = overlay_box(["Fjord"], (1000, 500), 4, 50)
    assert a.tobytes() == b.tobytes()


def test_a_picture_too_large_for_the_memory_is_refused(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "scan.png"
    Image.new("RGB", (300, 200)).save(path)
    monkeypatch.setattr(imaging, "max_pixels", lambda: 300 * 200 - 1)
    with pytest.raises(imaging.TooLarge):
        imaging.open_image(path, (100, 100))
    monkeypatch.setattr(imaging, "max_pixels", lambda: 300 * 200)
    assert imaging.open_image(path, (100, 100)).size == (300, 200)


def test_previews_are_made_one_at_a_time(tmp_path, monkeypatch):
    """ADR 0088: each picture may take half of the memory."""
    src = make_jpeg(tmp_path / "a.jpg", (400, 300))
    real, guard, running, most = imaging.open_image, threading.Lock(), 0, 0

    def slow(*args):
        nonlocal running, most
        with guard:
            running += 1
            most = max(most, running)
        time.sleep(0.02)
        try:
            return real(*args)
        finally:
            with guard:
                running -= 1

    monkeypatch.setattr(imaging, "open_image", slow)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda i: imaging.make_preview(src, tmp_path / f"{i}.jpg", 100), range(6)))
    assert most == 1
    assert all((tmp_path / f"{i}.jpg").is_file() for i in range(6))


def _peak_mb(code, *args):
    """Memory a fresh process needs at most beyond its start, for ``code``."""
    import subprocess
    import sys

    script = ("import sys\nfrom pathlib import Path\nfrom PIL import Image\n"
              "from pishow import imaging\n"
              "def mem(k): return next(int(x.split()[1]) for x in open('/proc/self/status')"
              " if x.startswith(k))\nImage.init()\nstart = mem('VmRSS')\n"
              f"{code}\nprint((mem('VmHWM') - start) // 1024)")
    out = subprocess.run([sys.executable, "-c", script, *map(str, args)], check=True,
                         capture_output=True, text=True, timeout=60)
    return int(out.stdout.split()[-1])


@pytest.mark.parametrize("code", [
    "imaging.fingerprint_image(Image.open(sys.argv[1]))",
    "imaging.scale_for_screen(Path(sys.argv[1]), Path(sys.argv[2]), (1024, 600))",
    "imaging.open_image(sys.argv[1], (1024, 600))",
])
def test_a_large_png_is_in_memory_only_once(tmp_path, code):
    """ADR 0090: 12 megapixels take 48 MB decoded; 3 copies of it ended the display."""
    src = tmp_path / "large.png"
    Image.new("RGB", (4000, 3000), (10, 120, 200)).save(src, compress_level=1)
    assert _peak_mb(code, src, tmp_path / "out.jpg") < 80


def test_a_large_picture_keeps_its_orientation_and_size(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    src = tmp_path / "turned.png"
    Image.new("RGB", (3000, 2000), (10, 120, 200)).save(src, exif=exif, compress_level=1)
    img = imaging.open_image(src, (320, 180))
    assert img.height > img.width >= 320 and img.mode == "RGB"
    glass = tmp_path / "glass.png"
    Image.new("RGBA", (3000, 2000), (255, 0, 0, 0)).save(glass, compress_level=1)
    assert imaging.open_image(glass, (320, 180)).getpixel((5, 5)) == (0, 0, 0)


def test_low_memory_skips_a_picture_without_marking_it(tmp_path, monkeypatch):
    from pishow import cache, config

    src = tmp_path / "large.png"
    Image.new("RGB", (3000, 2000)).save(src, compress_level=1)
    monkeypatch.setattr(imaging, "_meminfo", lambda: {
        "MemTotal": 415 * 1024**2, "MemAvailable": 40 * 1024**2, "SwapFree": 0})
    with pytest.raises(imaging.LowMemory):
        imaging.open_image(src, (320, 180))
    with pytest.raises(imaging.LowMemory):
        cache.read_fields(config.Source(id="x", name="x", path="/x"), src)
    small = make_jpeg(tmp_path / "small.jpg")
    assert imaging.open_image(small, (320, 180)).size == (64, 48)  # small ones still work


def test_the_other_process_waits_too(tmp_path):
    """ADR 0090: display and server share a lock file in memory."""
    src = make_jpeg(tmp_path / "a.jpg")
    held = imaging._lock_file()  # as if the other process were decoding
    assert held is not None
    with ThreadPoolExecutor(1) as pool:
        try:
            job = pool.submit(imaging.make_preview, src, tmp_path / "b.jpg", 32)
            time.sleep(0.2)
            assert not job.done()
        finally:
            imaging.os.close(held)
        job.result(timeout=5)
    assert (tmp_path / "b.jpg").is_file()


def test_a_progressive_jpeg_counts_in_full_size(tmp_path, monkeypatch):
    """ADR 0090: libjpeg holds all of its values, ``draft`` or not."""
    img = Image.new("RGB", (3000, 2000), (10, 120, 200))
    plain, small, full = (tmp_path / f"{n}.jpg" for n in ("plain", "small", "full"))
    img.save(plain)
    img.save(small, progressive=True, subsampling=2)
    img.save(full, progressive=True, subsampling=0)
    held = [imaging._held(Image.open(p)) for p in (plain, small, full)]
    assert held == [0, 18_000_000, 36_000_000]
    monkeypatch.setattr(imaging, "_meminfo", lambda: {
        "MemTotal": 415 * 1024**2, "MemAvailable": 40 * 1024**2, "SwapFree": 0})
    assert imaging.open_image(plain, (320, 180)).width >= 320
    with pytest.raises(imaging.LowMemory):
        imaging.open_image(full, (320, 180))
    with pytest.raises(imaging.LowMemory):
        imaging.fingerprint_image(Image.open(full))


def test_a_jpeg_with_a_second_picture_decodes_small(tmp_path):
    """ADR 0090: Pillow calls it "MPO"; decoded in full size it took 4 bytes per pixel."""
    src = tmp_path / "phone.jpg"
    Image.new("RGB", (5600, 3700), (10, 120, 200)).save(
        src, "MPO", save_all=True, append_images=[Image.new("RGB", (640, 427))])
    assert Image.open(src).format == "MPO"
    assert imaging.open_image(src, (640, 360)).width < 1500
    assert _peak_mb("imaging.fingerprint_image(Image.open(sys.argv[1]))", src) < 40
    out = tmp_path / "out.jpg"
    imaging.scale_for_screen(src, out, (1024, 600))
    assert Image.open(out).format == "JPEG"
