"""The app's mark: one drawing for large sizes and a plainer one for 24 px and below, shown as the
window's icon, large on the first screen, beside the name at the top left of every other, and in About (the trace report's: test_report.py)."""

import io
import sys
from pathlib import Path

from PIL import Image, ImageChops
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QLabel

from underprint_app import theme, widgets

ROOT = Path(__file__).resolve().parents[2]
ICONS = ROOT / "underprint_app" / "assets" / "icons"


def shares(im: QImage) -> tuple[float, float, float]:
    """The shares of the picture that are the dark tile, the ivory lines and the amber one."""
    n, dark, ivory, amber = im.width() * im.height(), 0, 0, 0
    for y in range(im.height()):
        for x in range(im.width()):
            c = im.pixelColor(x, y)
            if c.alpha() == 255:
                dark += c.lightness() < 60
                ivory += c.lightness() > 180 and c.saturation() < 60
                amber += c.red() > 170 and c.red() - c.blue() > 90
    return dark / n, ivory / n, amber / n


def test_the_icon_shows_its_tile_and_both_colours_at_every_size(qapp):
    ic = theme.app_icon()
    sizes = sorted(s.width() for s in ic.availableSizes())
    assert sizes == [16, 24, 32, 48, 64, 128, 256]
    for s in sizes:
        dark, ivory, amber = shares(ic.pixmap(s, s).toImage())
        assert dark > 0.2 and ivory > 0.05 and amber > 0.005, f"{s} px: {dark:.2f} {ivory:.2f} {amber:.2f}"


def test_the_tile_keeps_its_edge_on_the_dark_window(qapp):
    """A dark tile on a dark taskbar or the app's own window: without an edge the square is lost."""
    for s in (32, 48):
        page = QImage(s, s, QImage.Format.Format_RGB32)
        page.fill(0xFF141416)
        p = QPainter(page)
        p.drawPixmap(0, 0, theme.mark(s))
        p.end()
        edge = max(page.pixelColor(x, s // 2).lightness() for x in range(s - max(1, s // 24), s))
        assert edge > 36, f"{s} px: the right edge is {edge} of 255, the window 21"


def test_small_sizes_use_the_plainer_drawing(qapp):
    assert theme.mark(24).toImage() != theme._pixmap("app", "", 24, 1.0).toImage()
    assert theme.mark(24).toImage() == theme._pixmap("app-small", "", 24, 1.0).toImage()
    assert theme.mark(32).toImage() == theme._pixmap("app", "", 32, 1.0).toImage()


def test_the_installers_icon_holds_the_plainer_drawing_at_small_sizes():
    """Shrinking the large drawing blurs its three lines: Explorer and the title bar show 16 to 24."""
    small = Image.open(ICONS / "app-small-256.png").convert("RGBA")
    large = Image.open(ICONS / "app-1024.png").convert("RGBA")

    def far(a: Image.Image, b: Image.Image) -> float:
        hist = ImageChops.difference(a.convert("L"), b.convert("L")).histogram()
        return sum(i * n for i, n in enumerate(hist)) / sum(hist)

    ico = Image.open(io.BytesIO((ICONS / "app.ico").read_bytes()))
    assert ico.info["sizes"] == {(s, s) for s in (16, 24, 32, 48, 64, 128, 256)}
    for s in (16, 24, 32, 48, 64, 128, 256):
        im = ico.ico.getimage((s, s)).convert("RGBA")
        to_small, to_large = (far(im, x.resize((s, s), Image.Resampling.LANCZOS)) for x in (small, large))
        assert (to_small < to_large) == (s <= 24), (
            f"{s} px: {to_small:.1f} from small, {to_large:.1f} from large"
        )


def test_the_packages_icons_come_from_the_same_drawings(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "packaging"))
    import make_icons

    monkeypatch.setattr(make_icons, "OUT", tmp_path)
    monkeypatch.setattr(sys, "platform", "darwin")
    make_icons.main()
    assert (tmp_path / "underprint.ico").read_bytes() == (ICONS / "app.ico").read_bytes()
    names = {p.name for p in (tmp_path / "underprint.iconset").iterdir()}
    assert names == {f"icon_{s}x{s}{x}.png" for s in (16, 32, 128, 256, 512) for x in ("", "@2x")}


def test_the_mark_stands_beside_the_name_in_the_window_and_in_about(window):
    w = window()
    assert not w.page_bar.findChild(QLabel, "Mark").pixmap().isNull()
    sheet = w._about()
    assert not sheet.card.findChild(QLabel, "Mark").pixmap().isNull()
    sheet.dismiss()
    plain = w.show_whats_new()
    assert plain.card.findChild(QLabel, "Mark") is None, "only About carries it"
    plain.dismiss()


def test_the_eye_looks_around_once_and_ends_where_the_drawing_has_it(qapp, monkeypatch):
    monkeypatch.setattr(theme, "calm", lambda: False)
    still = theme.logo(64).toImage()
    mark = widgets.Mark(64)
    mark.show()
    assert mark.glance.state() == mark.glance.State.Running
    mark.glance.pause()
    mark.glance.setCurrentTime(1300)
    assert mark.pixmap().toImage() != still
    mark.glance.setCurrentTime(4000)
    assert mark.eye_at(0) == mark.eye_at(1) == (0, 0, 1)
    mark.glance.resume()
    mark.glance.setCurrentTime(4000)
    assert mark.pixmap().toImage() == still
    mark.hide()
    mark.show()
    assert mark.glance.state() == mark.glance.State.Stopped, "once, not each time the window comes back"


def test_the_first_screen_shows_the_logo_large_and_the_bar_carries_it_from_then_on(window, fake_source):
    w = window()
    welcome, brand = w.mark.viewer.welcome, w.page_bar.brand
    assert welcome.isVisibleTo(w) and not brand.isVisibleTo(w), "large, and only once on the screen"
    assert welcome.findChild(QLabel, "Mark").width() >= 96
    assert welcome.findChild(QLabel, "WelcomeName").text() == "Underprint"
    assert welcome.findChild(QLabel, "Maker").text() == "Made by MO and The Monkeys"
    w.show_page(1)
    assert brand.isVisibleTo(w) and brand.findChild(QLabel, "Mark").width() == 40
    brand.click()
    assert w.stack.currentWidget() is w.mark, "pressed, it leads home"
    assert not brand.isVisibleTo(w)
    assert w.mark.load_source(fake_source())
    assert not welcome.isVisibleTo(w) and brand.isVisibleTo(w)


def test_while_a_file_is_searched_for_the_eye_circles_and_rests_out_of_sight(qapp, monkeypatch):
    monkeypatch.setattr(theme, "calm", lambda: False)
    mark = widgets.Mark(72, waiting=True)
    for _ in range(2):
        mark.show()
        assert mark.glance.state() == mark.glance.State.Running and mark.glance.loopCount() == -1
        mark.hide()
        assert mark.glance.state() == mark.glance.State.Stopped
    for t, (x, y) in ((0, (-16.6, -12.5)), (0.25, (7.4, 11.5)), (0.5, (-16.6, 35.5)), (0.75, (-40.6, 11.5))):
        got = mark.eye_circling(t)
        assert abs(got[0] - x) < 0.01 and abs(got[1] - y) < 0.01, "as the logo's own loading drawing has it"
    monkeypatch.setattr(theme, "calm", lambda: True)
    mark.show()
    assert mark.glance.state() == mark.glance.State.Stopped, "still for someone who asked for less motion"


def test_the_eye_stays_still_for_someone_who_asked_for_less_motion(qapp, monkeypatch):
    monkeypatch.setattr(theme, "calm", lambda: True)
    mark = widgets.Mark(64)
    mark.show()
    assert mark.glance.state() == mark.glance.State.Stopped
