#!/usr/bin/env python3
"""Portal mutlak hareketi ve KWin kenar bariyeri — saf mantık.

KWin (Plasma 6) monitörler arasında kenar bariyeri uygular (varsayılan 100 px):
portalın mutlak hareketi bir yol gibi işlenir, monitör sınırını geçerken bariyer
kadar mesafe yutulur. Gerçek ölçüm (DP-4 → DP-1): hedef 98 px sola düştü; kenara
38 px uzaklıktaki hedefe hiç geçilemedi. Bu test bariyeri taklit eden sahte bir
compositor kullanır; gerçek giriş göndermez."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "core"))

from computer_use_linux import portal_input as pi  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("  ✓ " if ok else "  ✗ ") + name + (f" — {detail}" if detail else ""))


# Ömer'in düzeni: dikey HDMI solda, iki 1920x1080 yan yana
OUTPUTS = [
    {"node": 204, "x": 0, "y": 0, "w": 1080, "h": 1920},
    {"node": 98, "x": 1080, "y": 420, "w": 1920, "h": 1080},
    {"node": 206, "x": 3000, "y": 420, "w": 1920, "h": 1080},
]
BARRIER = 100


class FakeKWin:
    """Bariyerli compositor: yatay monitör geçişinde BARRIER px yutar; hedef
    kenara BARRIER'dan yakınsa imleç eski monitörün kenarında kalır."""

    def __init__(self, pos):
        self.pos = pos

    @staticmethod
    def out_at(x, y):
        return next((o for o in OUTPUTS if o["x"] <= x < o["x"] + o["w"]
                     and o["y"] <= y < o["y"] + o["h"]), None)

    def motion_abs(self, node, lx, ly):
        o = next(o for o in OUTPUTS if o["node"] == node)
        tx, ty = o["x"] + lx, o["y"] + ly
        cur = self.out_at(*self.pos)
        if cur is None or cur is o:
            self.pos = (tx, ty)
            return
        if tx >= self.pos[0]:                     # sağa geçiş: kenar = hedef monitörün solu
            edge = o["x"]
            past = tx - edge
            self.pos = (edge + past - BARRIER, ty) if past > BARRIER else (edge - 1, ty)
        else:                                     # sola geçiş: kenar = hedef monitörün sağı
            edge = o["x"] + o["w"]
            past = edge - tx
            self.pos = (edge - past + BARRIER, ty) if past > BARRIER else (edge, ty)


class FakeRD:
    def __init__(self, kwin):
        self.kwin = kwin
        self.calls = []

    def NotifyPointerMotionAbsolute(self, _sess, _opts, node, lx, ly):
        self.calls.append((int(node), float(lx), float(ly)))
        self.kwin.motion_abs(int(node), float(lx), float(ly))

    def NotifyPointerButton(self, _sess, _opts, _btn, state):
        if int(state):
            self.calls.append(("press", self.kwin.pos))


class FakeDBus:
    ObjectPath = staticmethod(lambda p: p)
    UInt32 = staticmethod(int)
    Int32 = staticmethod(int)


def session(start):
    s = object.__new__(pi.PortalSession)
    s.dbus = FakeDBus
    s.session = "/s"
    s.streams = [dict(o, sx=1.0, sy=1.0) for o in OUTPUTS]
    s._pos = None
    s._held = set()
    kw = FakeKWin(start)
    s.rd = FakeRD(kw)
    return s, kw


# --- düzeltme öncesi davranışın yeniden üretimi (tek gönderim)
s, kw = session((2000, 800))
o, lx, ly = s._stream_for(3410, 759)
s._motion(o, lx, ly)
check("bariyer taklidi: tek gönderim 100 px kısa düşer (gerçek ölçüm 98 px)",
      kw.pos == (3310, 759), str(kw.pos))

# --- DP-4 → DP-1, kenardan uzak hedef
s, kw = session((2000, 800))
s.move(3410, 759, origin=(2000, 800))
check("monitör geçişi: uzak hedefe tam isabet", kw.pos == (3410, 759), str(kw.pos))

# --- DP-4 → DP-1, kenara 30 px (eskiden monitör hiç değişmiyordu)
s, kw = session((2000, 800))
s.move(3030, 900, origin=(2000, 800))
check("monitör geçişi: kenara yakın hedefe tam isabet", kw.pos == (3030, 900), str(kw.pos))

# --- DP-1 → DP-4, sola geçiş
s, kw = session((4500, 800))
s.move(2950, 1100, origin=(4500, 800))
check("sola monitör geçişi: kenara yakın hedefe tam isabet", kw.pos == (2950, 1100), str(kw.pos))

# --- DP-4 → dikey HDMI
s, kw = session((2000, 800))
s.move(500, 900, origin=(2000, 800))
check("yatay → dikey monitör: tam isabet", kw.pos == (500, 900), str(kw.pos))

# --- aynı monitör içinde ara durak yok
s, kw = session((3200, 800))
s.move(4010, 960, origin=(3200, 800))
check("aynı monitör: tek gönderim, ara durak yok", len(s.rd.calls) == 1 and kw.pos == (4010, 960),
      f"calls={s.rd.calls} pos={kw.pos}")

# --- origin verilmezse son gönderilen konum kullanılır
s, kw = session((2000, 800))
s.move(2500, 800)                     # konum bilinmiyor: ara durakla gider
s.rd.calls.clear()
s.move(2600, 900)                     # şimdi aynı monitör: tek gönderim
check("origin yoksa son gönderilen konumla monitör geçişi sezilir",
      len(s.rd.calls) == 1 and kw.pos == (2600, 900), f"calls={s.rd.calls} pos={kw.pos}")

# --- tuş basılıyken (sürükleme) ara durak yok: yol bozulmaz
s, kw = session((2000, 800))
s._held.add("left")
s.move(3410, 759, origin=(2000, 800))
mid = [c for c in s.rd.calls if (c[1], c[2]) == (960.0, 540.0)]
check("sürüklemede monitör ortasına ara durak yapılmaz", not mid, str(s.rd.calls))
check("sürüklemede hedef ikinci kez gönderilir (uzak hedef tam isabet)", kw.pos == (3410, 759), str(kw.pos))

# --- button() basılı tuşları izler
s, kw = session((2000, 800))
s.button("left", True)
held_after_down = set(s._held)
s.button("left", False)
check("button() basılı tuş kümesini günceller", held_after_down == {"left"} and not s._held,
      f"{held_after_down} → {s._held}")

# --- daemon CLICK kullanıcının imlecini origin olarak geçirir
s, kw = session((2000, 800))
d = object.__new__(pi.Daemon)
d.p = s
d.last = (0.0, 0.0)
pi.Daemon.GAP = 0.0
reply = d.handle("CLICK 3030 900 left 1 2000 800")
check("daemon CLICK: monitör geçişi + geri koyma", reply == "OK" and kw.pos == (2000, 800),
      f"reply={reply} pos={kw.pos}")
check("daemon CLICK: tuş tam hedefte basıldı", ("press", (3030, 900)) in s.rd.calls, str(s.rd.calls))


# ------------------------------------------------ çoklu ekran kalibrasyonu
import types  # noqa: E402

def calib_session(cursor_seq):
    """KDE portalı konum göndermez: üç yayın +0+0. cursor_seq: kalibrasyonda
    kwin.cursor_pos() dönüşleri (oyun imleci kilitliyse hep aynı nokta)."""
    s = object.__new__(pi.PortalSession)
    s.dbus = FakeDBus
    s.session = "/s"
    s.streams = [{"node": o["node"], "x": 0, "y": 0, "w": o["w"], "h": o["h"], "sx": 1.0, "sy": 1.0}
                 for o in OUTPUTS]
    s._pos = None
    s._held = set()
    s.rd = FakeRD(FakeKWin((500, 900)))
    seq = list(cursor_seq)
    fake = types.SimpleNamespace(
        screens=lambda: [dict(o, name=n) for o, n in zip(OUTPUTS, ("HDMI-A-2", "DP-4", "DP-1"))],
        cursor_pos=lambda: seq.pop(0) if len(seq) > 1 else seq[0])
    return s, fake


def run_calib(s, fake):
    real = sys.modules.get("computer_use_linux.kwin")
    sys.modules["computer_use_linux.kwin"] = fake
    pkg = sys.modules["computer_use_linux"]
    old = getattr(pkg, "kwin", None)
    pkg.kwin = fake
    try:
        s._place_streams()
    finally:
        if real is not None:
            sys.modules["computer_use_linux.kwin"] = real
        if old is not None:
            pkg.kwin = old
    return {st["node"]: (st.get("output"), st["x"], st["y"]) for st in s.streams}


# imleç kilitli (odakta oyun): ölçüm hep aynı yeri gösterir — ilk yayın
# eşlenir, ikincisi eskiden +0+0'da kalırdı; artık elemeyle tamamlanır
s, fake = calib_session([(1500, 900)])
got = run_calib(s, fake)
check("kalibrasyon: imleç kilitliyken kalan yayın elemeyle eşlenir",
      got.get(206) == ("DP-1", 3000, 420) and got.get(98) == ("DP-4", 1080, 420)
      and got.get(204) == ("HDMI-A-2", 0, 0), str(got))

# ilk ölçüm boşa düşer, yeniden denemede tutar
s, fake = calib_session([(500, 900), (-5, -5), (-5, -5), (2000, 900), (4000, 900)])  # ilki ev konumu
got = run_calib(s, fake)
check("kalibrasyon: boşa düşen ölçüm yeniden denenir",
      got.get(98) == ("DP-4", 1080, 420) and got.get(206) == ("DP-1", 3000, 420), str(got))

ok = sum(1 for _, o in results if o)
print(f"PORTAL BARİYER: {ok} geçti, {len(results) - ok} başarısız")
sys.exit(0 if ok == len(results) else 1)
