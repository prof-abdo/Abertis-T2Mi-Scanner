"""Satellite Control Pro. Geometry in 1920x1080 design units."""
from xml.etree import ElementTree as ET

from Components.MenuList import MenuList
from Components.Label import Label
from .config import PLUGIN_DIR
from .language import tr

NIGHT = "#071222"
PANEL = "#10243b"
STRIP = "#17334e"
LINE = "#26455e"
CYAN = "#55e3fa"
WHITE = "#f3f8ff"
SOFT = "#b4cce0"
MINT = "#72e6ba"
GOLD = "#ffd679"
METER_RGB = {"snr_fill": (255, 232, 0), "agc_fill": (255, 48, 48)}


def meter_color(field, level):
    """Keep weak signals visible against navy; reach full brightness at 100%."""
    brightness = 0.5 + level / 200
    r, g, b = (round(channel * brightness) for channel in METER_RGB[field])
    return (r << 16) | (g << 8) | b


REMOTE = (("red", "#ff626f"), ("green", "#52df92"),
          ("yellow", "#ffcf58"), ("blue", "#589cff"))

# Heading and cell positions share the same column definitions.
SAT = (("", 22), ("Orbit", 112), ("Satellite", 302), ("TPs", 766),
       ("PIDs", 878), ("System", 1000))
TP = (("Orbit", 24), ("Frequency", 212), ("Transponder", 488),
      ("Symbol rate", 1240), ("FEC", 1490), ("PIDs", 1644))
CH = (("Channel", 20), ("Type", 452), ("Codec", 582), ("PID", 794),
      ("Access", 918), ("State", 1066))
LISTS = {"sat_list": (SAT, 1184, 72), "tp_list": (TP, 1800, 72),
         "ch_list": (CH, 1212, 58)}


class Layout:
    def __init__(self, name, badge=True, buttons=4):
        self.root = ET.Element("screen", name=name, position="0,0", size="1920,1080",
                               flags="wfNoBorder", backgroundColor=NIGHT)
        self.image("mark", 60, 32, 72, 72)
        self.text("hdr_title", 156, 32, 1170, 72, 44, bold=True)
        if badge:
            self.text("session_badge", 1340, 38, 520, 60, 29, CYAN, align="right", bold=True)
        else:
            self.caption("Abertis / T2Mi Scanner", 1340, 38, 520, 60, 28, CYAN, "right")
        self.box(60, 122, 1800, 2, LINE)
        self.box(60, 122, 156, 3, CYAN)
        for i, (key, color) in enumerate(REMOTE[:buttons]):
            x = 60 + i * 454
            self.box(x, 962, 438, 76, STRIP)
            self.box(x + 24, 987, 26, 26, color, depth=2)
            self.text("key_" + key, x + 74, 962, 354, 76, 29, bold=True)

    def node(self, tag, x, y, w, h, **attrs):
        return ET.SubElement(self.root, tag, position="%d,%d" % (x, y),
                             size="%d,%d" % (w, h), **attrs)

    def image(self, name, x, y, w, h):
        self.node("ePixmap", x, y, w, h, pixmap=PLUGIN_DIR + "/" + name + ".png",
                  alphatest="blend", scale="1", zPosition="2")

    def box(self, x, y, w, h, color, name=None, depth=1):
        node = self.node("widget" if name else "eLabel", x, y, w, h,
                         backgroundColor=color, zPosition=str(depth))
        if name:
            node.set("name", name)

    def text(self, name, x, y, w, h, pt=26, color=WHITE, align="left",
             bold=False, bg=None, static=False):
        node = self.node("eLabel" if static else "widget", x, y, w, h,
                         font=("Bold;" if bold else "Regular;") + str(pt),
                         foregroundColor=color, halign=align, valign="center",
                         zPosition="4", noWrap="1")
        node.set("text" if static else "name", name)
        if bg:
            node.set("backgroundColor", bg)
        else:
            node.set("transparent", "1")

    def caption(self, *args):
        self.text(*args, static=True)

    def table(self, name, x, y, rows):
        columns, width, step = LISTS[name]
        self.box(x, y, width, 54, STRIP)
        for title, offset in columns:
            if title:
                self.text("col_%d" % offset, x + offset, y, width - offset, 54, 24, SOFT)
        self.node("widget", x, y + 54, width, rows * step, name=name,
                  font="Regular;28", itemHeight=str(step), enableWrapAround="1",
                  backgroundColor=PANEL, foregroundColor=WHITE,
                  backgroundColorSelected=CYAN, foregroundColorSelected=NIGHT,
                  scrollbarMode="showOnDemand", scrollbarScroll="byLine", zPosition="3")

    def xml(self):
        return ET.tostring(self.root, encoding="unicode")


def menu():
    s = Layout("AbertisMenuScreen", buttons=2)
    s.node("widget", 60, 220, 810, 490, name="items", font="Bold;36",
           itemHeight="70", enableWrapAround="1", backgroundColor=PANEL,
           foregroundColor=WHITE, backgroundColorSelected=CYAN,
           foregroundColorSelected=NIGHT, scrollbarMode="showNever")
    s.box(900, 220, 960, 480, PANEL)
    s.box(900, 220, 960, 5, CYAN, depth=2)
    s.text("heading", 950, 264, 860, 74, 44, CYAN, bold=True)
    s.node("widget", 950, 364, 860, 300, name="description", font="Regular;32",
           foregroundColor=WHITE, transparent="1", zPosition="4")
    s.text("status", 60, 750, 1800, 112, 32, GOLD, "center")
    return s.xml()


def satellite():
    s = Layout("AbertisSatSelectScreen")
    s.text("info_lbl", 60, 142, 1420, 58, 29, SOFT)
    s.text("menu_hint", 1490, 142, 370, 58, 26, CYAN, "right")
    s.table("sat_list", 60, 220, 9)
    s.box(1270, 220, 590, 702, PANEL)
    s.image("orbit", 1270, 220, 590, 344)
    s.text("orbit_pos", 1306, 578, 518, 82, 61, CYAN, bold=True)
    s.text("orbit_name", 1306, 664, 518, 53, 36, bold=True)
    s.text("orbit_detail", 1306, 732, 518, 48, 27, SOFT)
    s.box(1306, 808, 518, 2, LINE, depth=2)
    s.text("tip_lbl", 1306, 834, 518, 56, 26, MINT)
    return s.xml()


def manager():
    s = Layout("AbertisTpManagerScreen", badge=False)
    s.text("info_lbl", 60, 142, 640, 58, 29, SOFT)
    s.text("tip_lbl", 740, 142, 1120, 58, 26, CYAN, "right")
    s.table("tp_list", 60, 220, 9)
    return s.xml()


def editor():
    s = Layout("AbertisTpEditorScreen", badge=False, buttons=2)
    s.text("tip_lbl", 60, 144, 1800, 52, 27, SOFT)
    s.node("widget", 60, 220, 1800, 704, name="config", itemHeight="64",
           font="Regular;29", backgroundColor=PANEL, foregroundColor=WHITE,
           backgroundColorSelected=CYAN, foregroundColorSelected=NIGHT,
           scrollbarMode="showOnDemand", enableWrapAround="1")
    return s.xml()


def satfinder():
    s = Layout("SatFinder")
    s.box(60, 158, 1800, 104, STRIP)
    s.text("satellite", 84, 158, 1752, 104, 46, CYAN, "center", True)
    s.box(60, 286, 960, 552, PANEL)
    s.text("details", 90, 306, 900, 76, 31, SOFT)
    for i in range(5):
        selected = i == 2
        s.text("row%d" % i, 60, 398 + i * 82, 960, 82, 33,
               NIGHT if selected else WHITE, "center", selected, CYAN if selected else PANEL)
    s.box(1044, 286, 816, 552, PANEL)
    s.text("sig_lock", 1092, 314, 720, 100, 54, MINT, "center", True)
    for i, key in enumerate(("snr", "agc")):
        y = 444 + i * 180
        s.text("sig_" + key, 1092, y, 720, 88, 46, WHITE, bold=True)
        s.box(1092, y + 94, 720, 36, LINE, depth=2)
        field = key + "_fill"
        s.box(1092, y + 94, 1, 36, "#%06x" % meter_color(field, 0), field, 3)
    s.text("hint", 60, 855, 1800, 80, 32, GOLD, "center")
    return s.xml()


def scanner():
    s = Layout("AbertisScannerScreen")
    for i in range(6):
        x = 60 + 300 * i
        s.box(x, 146, 300, 104, PANEL, "pod%d_box" % i)
        if i:
            s.box(x, 162, 2, 72, LINE, depth=2)
        s.text("pod%d_lbl" % i, x + 24, 154, 266, 36, 24, SOFT)
        s.text("pod%d_val" % i, x + 24, 189, 266, 54, 36, CYAN if i == 0 else WHITE, bold=True)
    s.box(60, 272, 562, 390, PANEL, "prog_box")
    s.text("scan_sat", 84, 284, 514, 42, 26, CYAN, bold=True)
    s.text("scan_state", 84, 330, 514, 44, 28, bold=True)
    s.text("scan_tp", 84, 378, 514, 38, 24, SOFT)
    s.box(84, 438, 416, 14, LINE, "prog_bar_bg", 2)
    s.box(84, 438, 1, 14, CYAN, "prog_bar_fill", 3)
    s.text("prog_pct", 502, 422, 96, 46, 29, CYAN, "right", True)
    s.text("scan_meta", 84, 467, 514, 38, 23, SOFT)
    s.text("sig_lock", 395, 512, 203, 40, 23, MINT, "right", True)
    for i, key in enumerate(("snr", "agc")):
        y = 512 + i * 68
        s.text("sig_" + key, 84, y, 310, 40, 25, WHITE, bold=True)
        s.box(84, y + 44, 512, 9, LINE, depth=2)
        field = key + "_fill"
        s.box(84, y + 44, 1, 9, "#%06x" % meter_color(field, 0), field, 3)
    s.box(60, 680, 562, 258, PANEL, "insp_box")
    s.text("det_title", 84, 694, 514, 49, 31, WHITE, bold=True)
    for i, key in enumerate(("det_prov", "det_tp", "det_pids", "det_diff")):
        s.text(key, 84, 749 + 43 * i, 514, 40, 23, CYAN if i == 3 else SOFT)
    for i in range(6):
        s.text("tab_%d" % i, 648 + i * 202, 272, 198, 54, 22,
               NIGHT if not i else SOFT, "center", True, CYAN if not i else STRIP)
    s.table("ch_list", 648, 339, 8)
    s.text("last_srv", 648, 870, 628, 60, 25, CYAN)
    s.text("det_hint", 1276, 870, 584, 60, 23, SOFT, "right")
    return s.xml()


def table_list(screen, name):
    """Keep plain string navigation on images lacking native multi-content."""
    columns, width, step = LISTS[name]
    for title, offset in columns:
        if title:
            screen["col_%d" % offset] = Label(tr(title))
    try:
        from enigma import eListboxPythonMultiContent, gFont, RT_VALIGN_CENTER, RT_HALIGN_CENTER
        from Components.MultiContent import MultiContentEntryText
    except ImportError:
        return MenuList([])
    sx, sy = screen.ui_scale
    widget = MenuList([], content=eListboxPythonMultiContent)
    widget.l.setItemHeight(round(step * sy))
    for index, (face, points) in enumerate((("Regular", 26), ("Bold", 28), ("Bold", 22))):
        widget.l.setFont(index, gFont(face, round(points * min(sx, sy))))

    def render(text, cells):
        row = [text]
        for i, value in enumerate(cells):
            x = columns[i][1]
            end = columns[i + 1][1] if i + 1 < len(cells) else width - 18
            badge = (name == "ch_list" and i in (1, 4)) or (
                name == "sat_list" and i == 0 and len(cells) > 1)
            primary = (name, i) in (("sat_list", 2), ("ch_list", 0), ("tp_list", 1))
            accent = GOLD if value == "UHD" else MINT if value in ("NEW", "LIVE", "ON") else CYAN
            row.append(MultiContentEntryText(
                pos=(round(x * sx), round((step - 38) * sy / 2) if badge else 0),
                size=(round((end - x - 14) * sx), round((38 if badge else step) * sy)),
                font=2 if badge else 1 if primary else 0,
                flags=RT_VALIGN_CENTER | (RT_HALIGN_CENTER if badge else 0),
                text=str(value), color=int((accent if badge else WHITE if primary else SOFT)[1:], 16),
                color_sel=int((WHITE if badge else NIGHT)[1:], 16),
                backcolor=int(STRIP[1:], 16) if badge else None,
                backcolor_sel=int(NIGHT[1:], 16) if badge else None))
        return row

    widget.render_row = render
    return widget


def row(widget, text, cells):
    return widget.render_row(text, cells) if hasattr(widget, "render_row") else text
