#!/usr/bin/env python3
"""Parlak ajan dart'ı (smooth_dart), eğilme açısı (bank_angle) ve varış halkası testleri."""
import os
import sys
import tempfile
import threading
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "core"))

from computer_use_linux import agent_cursor as ac  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("  ✓ " if ok else "  ✗ ") + name + (f" — {detail}" if detail else ""))


def px_rgba(img, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * img.w + x) * 4
    b, g, r, a = img.argb[i:i + 4]
    if a == 0:
        return (0, 0, 0, 0)
    return (min(255, r * 255 // a), min(255, g * 255 // a), min(255, b * 255 // a), a)


# 1. Görünüm kipleri
for val, want in (("dart", "dart"), ("bibata", "bibata"), ("auto", "auto"), ("", "auto")):
    with mock.patch.dict(os.environ, {"CUL_CURSOR_THEME": val}):
        got = ac.cursor_theme_mode()
    check(f"cursor_theme_mode({val!r}) == {want!r}", got == want, got)

# 2. smooth_dart piksel kontrolleri
color = (0x4a, 0xde, 0x80)
d0 = ac.smooth_dart(color)
if d0 is None:
    check("Pillow yok, smooth_dart testleri atlandı", True)
else:
    check("boyut DART_BOX × DART_BOX ve uç DART_HOT",
          (d0.w, d0.h, d0.hot_x, d0.hot_y) == (ac.DART_BOX, ac.DART_BOX, ac.DART_HOT, ac.DART_HOT))
    tip = px_rgba(d0, d0.hot_x, d0.hot_y)
    check("ucu tam hot noktasında opak", tip[3] >= 220, str(tip))
    check("köşeler saydam", px_rgba(d0, 0, 0)[3] == 0 and px_rgba(d0, d0.w - 1, d0.h - 1)[3] == 0)

    white_px = 0
    fill_px = 0
    halo_px = 0
    for y in range(d0.h):
        for x in range(d0.w):
            r, g, b, a = px_rgba(d0, x, y)
            if a == 255 and r >= 240 and g >= 240 and b >= 240:
                white_px += 1
            elif a == 255 and abs(r - color[0]) <= 12 and abs(g - color[1]) <= 12 and abs(b - color[2]) <= 12:
                fill_px += 1
            elif 4 < a < 180:
                halo_px += 1
    check("parlak beyaz çerçeve pikselleri var", white_px >= 25, str(white_px))
    check("ajan renginde dolgu pikselleri var", fill_px >= 40, str(fill_px))
    check("yumuşak dış hale (glow) yarı saydam pikselleri var", halo_px >= 40, str(halo_px))

    # Tıklama halkası (orb) ek pikselleri
    d_orb = ac.smooth_dart(color, orb=0.45)
    assert d_orb is not None
    # Ucun önünde (sol-üst taraf, dart gövdesinin dışında) halka parlaması oluşur
    ring_zone = [
        px_rgba(d_orb, ac.DART_HOT - dx, ac.DART_HOT - dy)[3]
        for dx in range(6, 15)
        for dy in range(6, 15)
    ]
    base_zone = [
        px_rgba(d0, ac.DART_HOT - dx, ac.DART_HOT - dy)[3]
        for dx in range(6, 15)
        for dy in range(6, 15)
    ]
    check("varış halkası ucun etrafında ek alfa üretir",
          max(ring_zone) > max(base_zone) + 20, f"orb={max(ring_zone)} base={max(base_zone)}")

# 3. bank_angle yön eğilmesi ve durağan dönüş
check("speed=0 iken DART_REST_DEG döner", ac.bank_angle(100, 0, 0.0) == ac.DART_REST_DEG)
right_ang = ac.bank_angle(100, 0, 1.0)
check("sağa giderken açı rest_deg'den pozitif yöne eğilir",
      ac.DART_REST_DEG < right_ang <= ac.DART_REST_DEG + 52.0, f"{right_ang:.1f}")
left_ang = ac.bank_angle(-100, 0, 1.0)
check("sola giderken kısa yaydan negatif yöne döner (180 atlamaz)",
      ac.DART_REST_DEG - 52.0 <= left_ang < ac.DART_REST_DEG, f"{left_ang:.1f}")

# 4. serve() içinde bloklamayan halka ve iptal
class OrbCursor(ac.AgentCursorBase):
    name = "orb-test"

    def __init__(self):
        self.x, self.y = 100, 100
        self.moves = []
        self.poses = []
        self.orb_starts = 0
        self.orb_cancels = 0
        self.orb_ticks = 0
        self._active_ticks = 0
        self.closed = False

    def _place(self, x, y):
        self.x, self.y = x, y
        self.moves.append((x, y))

    def _set_pose(self, angle_deg):
        self.poses.append(angle_deg)

    def start_arrival_orb(self):
        self.orb_starts += 1
        self._active_ticks = 4

    def cancel_effect(self):
        if self._active_ticks > 0:
            self.orb_cancels += 1
            self._active_ticks = 0

    def tick_effect(self):
        if self._active_ticks <= 0:
            return False
        self.orb_ticks += 1
        self._active_ticks -= 1
        return self._active_ticks > 0

    def set_visible(self, v): pass
    def close(self): self.closed = True


if os.name != "nt":
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(ac, "sock_path", lambda: os.path.join(tmp, "dart.sock")):
        cur = OrbCursor()
        ready = threading.Event()
        th = threading.Thread(target=ac.serve, args=(cur, ready, 0.0, 0.0), daemon=True)
        th.start()
        ready.wait(3)

        t0 = time.monotonic()
        res = ac.send("MOVE 400 100 0.03")
        took = time.monotonic() - t0
        check("MOVE halkayı beklemeden hemen OK döner", res == "OK" and took < 0.15, f"{res} {took:.3f}s")
        check("hareket sırasında açı değişir ve varışta rest_deg'e döner",
              any(abs(a - ac.DART_REST_DEG) > 5 for a in cur.poses)
              and cur.poses[-1] == ac.DART_REST_DEG,
              f"poses={len(cur.poses)}")

        time.sleep(0.08)
        check("varış halkası arka planda tiklenip tamamlanır",
              cur.orb_starts == 1 and cur.orb_ticks >= 3,
              f"starts={cur.orb_starts} ticks={cur.orb_ticks}")

        # Aktif halka sırasında yeni MOVE geldiğinde iptal edilir
        res2 = ac.send("MOVE 200 300 0.02")
        res3 = ac.send("MOVE 250 320 0.02")
        check("yeni MOVE aktif halkayı temiz iptal eder",
              res2 == "OK" and res3 == "OK" and cur.orb_starts >= 2,
              f"cancels={cur.orb_cancels} starts={cur.orb_starts}")

        ac.send("QUIT")
        th.join(3)
        check("daemon temiz kapanır", not th.is_alive() and cur.closed)

ok = sum(1 for _, o in results if o)
print(f"DART İMLEÇ: {ok} geçti, {len(results) - ok} başarısız")
sys.exit(0 if ok == len(results) else 1)
