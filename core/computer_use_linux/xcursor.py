#!/usr/bin/env python3
"""Ajan imleci, Linux arka ucu — saf Xlib, override-redirect pencere.

Neden Xlib: KDE Wayland'de XWayland üzerinden konumlanan TEK güvenilir yol
override-redirect penceredir. WM ona dokunmaz, konum tam kontrolümüzdedir.
Pencere yalnızca İMLEÇ BOYUTUNDA (küçük) ve arkasından tıklanabilir —
kullanıcıyı hiç engellemez.

Hareket, kare çizimi ve daemon platformdan bağımsızdır: agent_cursor.py.
Buradaki adlar (min_jerk, serve, send…) geriye uyum için yeniden dışa verilir.
"""
from __future__ import annotations

import math
import os
import sys
import time

try:
    from .agent_cursor import (ARROW, BOX, COLOR, EDGE, FPS, HOT, AgentCursorBase,  # noqa: F401
                               alpha_spans, arc_control, arrow_spans, bezier, compose_frame,
                               daemon_running, frame_box, min_jerk, move_duration, send,
                               serve, start_daemon, theme_cursor, _inside)
except ImportError:  # dosya yoluyla çalıştırıldı (paket bağlamı yok)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from computer_use_linux.agent_cursor import (ARROW, BOX, COLOR, EDGE, FPS, HOT,  # noqa: F401
                                        AgentCursorBase, alpha_spans, arc_control, arrow_spans,
                                        bezier, compose_frame, daemon_running, frame_box,
                                        min_jerk, move_duration, send, serve, start_daemon,
                                        theme_cursor, _inside)


def _to16(v: int) -> int:
    return v * 257  # 8-bit -> 16-bit


class XAgentCursor(AgentCursorBase):
    name = "X11"

    def __init__(self, display: str = ":1", screen: int = 0) -> None:
        from Xlib import display as xd, X
        self.X = X
        self.d = xd.Display(display)
        self.scr = self.d.screen(screen)
        self.root = self.scr.root
        self.depth = self.scr.root_depth
        self.vis = self.scr.root_visual
        self.colormap = self.scr.default_colormap
        self.W = self.scr.width_in_pixels
        self.H = self.scr.height_in_pixels
        self.x, self.y = 300, 300
        self._visible = True
        self._win = None
        self._gc = None
        self._painted: list[tuple[int, int, int, int, int]] = []  # bu karede çizilenler
        self._spans = arrow_spans()
        # Varsayılan (auto/dart): parlak kenarlı, yuvarlatılmış ve hareket yönüne
        # eğilen ajan dart'ı (varışta yumuşak tıklama halkasıyla). =bibata: Material
        # Bibata renk temaları; =arrow (veya testlerde =0): klasik yumuşak ok;
        # =tint: temanın oku ajan rengine boyalı; =1: kullanıcının teması olduğu gibi.
        # 32 bit ARGB pencereyle çizilir; ARGB/Pillow yoksa keskin yerleşik ok.
        try:
            from . import agent_cursor as _ac
            from . import agent as _agent
        except ImportError:                      # dosya yoluyla çalıştırıldı
            from computer_use_linux import agent_cursor as _ac
            from computer_use_linux import agent as _agent
        self._ac = _ac
        agent = bool(os.environ.get("CUL_AGENT", "").strip())
        mode = _ac.cursor_theme_mode()
        raw_mode = os.environ.get("CUL_CURSOR_THEME", "").strip().lower()
        self.theme = None
        self._dart = False
        self.hot = HOT
        self.box = BOX
        self._cached_frame: bytes | None = None
        self._cached_rects = None
        self._bounding_done = False
        self._composited_cache: bool | None = None
        self._dart_cache: dict[int, bytes] = {}
        self._orb_cache: dict[int, bytes] = {}
        self._pose_bucket: int | None = None
        self._orb_t0: float | None = None
        self._orb_step = -1

        if raw_mode == "0":
            self.theme = _ac.smooth_arrow(_ac.COLOR)
        elif mode == "dart" or (mode == "auto" and raw_mode != "0"):
            dart = _ac.smooth_dart(_ac.COLOR)
            if dart is not None:
                self.theme = dart
                self._dart = True
                self.hot = _ac.DART_HOT
                self.box = _ac.DART_BOX
            else:
                name = _ac.AGENT_THEME if agent else _agent.default_theme()
                if name:
                    self.theme = theme_cursor(name)
        elif mode == "bibata":
            name = _ac.AGENT_THEME if agent else _agent.default_theme()
            if name:
                self.theme = theme_cursor(name)
        elif mode == "1":
            self.theme = theme_cursor(_ac.AGENT_THEME) if agent and _ac.AGENT_THEME else (
                None if agent else theme_cursor(None))
        if self.theme is None and mode in ("tint", "1"):
            base = theme_cursor(None)
            if base is not None:
                self.theme = _ac.tint_cursor(base, _ac.COLOR)
        if self.theme is None and raw_mode != "0":
            self.theme = _ac.smooth_arrow(_ac.COLOR)

        self._argb_visual = None
        if self.theme is not None:
            self._argb_visual = self._find_argb_visual()
            if self._argb_visual is None:
                self.theme = None
                self._dart = False
                self.hot = HOT
                self.box = BOX
            elif not self._dart:
                self.box = max(BOX, self.hot - self.theme.hot_x + self.theme.w + 2,
                               self.hot - self.theme.hot_y + self.theme.h + 2)
        self._make_window()

    def _find_argb_visual(self):
        """32 bit TrueColor görsel (alfa kanallı pencere için) ya da None."""
        X = self.X
        for depth in self.scr.allowed_depths:
            if depth.depth != 32:
                continue
            for v in depth.visuals:
                if v.visual_class == X.TrueColor:
                    return v.visual_id
        return None

    def _composited(self) -> bool:
        """Bileşikleyici var mı (_NET_WM_CM_S<n> seçiminin sahibi)? Yoksa X
        alfayı yok sayar; o zaman yarı saydam kenarlar şekil maskesiyle kesilir."""
        if self._composited_cache is None:
            try:
                atom = self.d.intern_atom(f"_NET_WM_CM_S{self.d.get_default_screen()}")
                self._composited_cache = self.d.get_selection_owner(atom) != self.X.NONE
            except Exception:
                self._composited_cache = False
        return self._composited_cache

    def _make_window(self) -> None:
        X = self.X
        if self._argb_visual is not None:
            cmap = self.root.create_colormap(self._argb_visual, X.AllocNone)
            w = self.root.create_window(
                self.x - self.hot, self.y - self.hot, self.box, self.box, 0, 32,
                X.InputOutput, self._argb_visual,
                override_redirect=1, colormap=cmap,
                background_pixel=0, border_pixel=0,
                event_mask=X.ExposureMask,
            )
        else:
            w = self.root.create_window(
                self.x - self.hot, self.y - self.hot, BOX, BOX, 0, self.depth,
                X.InputOutput, X.CopyFromParent,
                override_redirect=1,
                background_pixel=self.scr.black_pixel,
                event_mask=X.ExposureMask,
            )
        self._win = w
        self._gc = w.create_gc()
        self._apply_shape()      # click-through
        w.map()
        self.d.sync()
        self._draw()

    def _apply_shape(self) -> None:
        """Input bölgesini tamamen boşalt → tüm tıklamalar arkaya geçer.

        Doğru API: shape.rectangles(win, SO.Set, SK.Input, 0,0,0, []) — boş
        dikdörtgen listesi. (X.Window üzerinde metot YOK; modül fonksiyonu.)
        """
        try:
            from Xlib.ext import shape
            shape.rectangles(self._win, shape.SO.Set, shape.SK.Input,
                             0, 0, 0, [])
            self.d.sync()
        except Exception as e:
            print(f"[cursor] shape: {e}", file=sys.stderr)

    # ---------------------------------------------------------------- çizim
    def _alloc(self, rgb):
        r, g, b = rgb
        try:
            return self.colormap.alloc_color(_to16(r), _to16(g), _to16(b)).pixel
        except Exception:
            return self.scr.white_pixel

    def _rect(self, px: int, x, y, w, h):
        """px = renk pikseli. Dikdörtgeni bu kareye ekle; çizim `_commit_shape`'te yapılır."""
        if w <= 0 or h <= 0:
            return
        self._painted.append((px, x, y, w, h))

    def _clear(self):
        self._painted = []

    def _commit_shape(self) -> None:
        """Önce görünen biçimi (Bounding) çizilecek piksellere kırp, sonra çiz.

        Pencerenin zemini siyahtır ve XWayland override-redirect pencerede
        saydamlık garanti değildir; Shape Bounding bölgesi ise geri kalan
        pikselleri hiçbir X sunucusunda göstermez. Sıra önemli: biçim değişince
        XWayland pencere içeriğini atar, bu yüzden çizim biçimden SONRA yapılır."""
        rects = [r[1:] for r in self._painted] or [(0, 0, 1, 1)]
        try:
            from Xlib.ext import shape
            shape.rectangles(self._win, shape.SO.Set, shape.SK.Bounding, 0, 0, 0, rects)
        except Exception as e:
            print(f"[cursor] shape: {e}", file=sys.stderr)
        gcs: dict[int, object] = {}
        for pixel, x, y, w, h in self._painted:
            gc = gcs.get(pixel)
            if gc is None:
                gc = gcs[pixel] = self._win.create_gc(foreground=pixel)
            self._win.fill_rectangle(gc, x, y, w, h)
        for gc in gcs.values():
            gc.free()
        self.d.sync()

    def _draw(self) -> None:
        """Ok imleci; ucu (HOT, HOT) noktasında."""
        if self._win is None:
            return
        if self.theme is not None:
            self._draw_theme()
            return
        self._clear()
        edge, fill = self._spans
        e, f = self._alloc(EDGE), self._alloc(COLOR)
        for x, y, w in edge:
            self._rect(e, HOT + x, HOT + y, w, 1)
        for x, y, w in fill:
            self._rect(f, HOT + x, HOT + y, w, 1)
        self._commit_shape()

    def _compose_with_hot(self, img) -> bytes:
        """Özel hot noktasıyla (ör. DART_HOT) kutu karesini üret."""
        if self.hot == HOT:
            return compose_frame(img, self.box)
        out = bytearray(self.box * self.box * 4)
        ox, oy = self.hot - img.hot_x, self.hot - img.hot_y
        src = img.argb
        for y in range(img.h):
            ty = oy + y
            if not 0 <= ty < self.box:
                continue
            for x in range(img.w):
                tx = ox + x
                if not 0 <= tx < self.box:
                    continue
                s = (y * img.w + x) * 4
                sa = src[s + 3]
                if sa == 0:
                    continue
                i = (ty * self.box + tx) * 4
                if sa == 255:
                    out[i:i + 4] = src[s:s + 4]
                    continue
                k = 255 - sa
                for ch in range(4):
                    out[i + ch] = min(255, src[s + ch] + (out[i + ch] * k + 127) // 255)
        return bytes(out)

    def _put_frame(self, frame: bytes, sync: bool = False) -> None:
        self._win.put_image(self._gc, 0, 0, self.box, self.box, self.X.ZPixmap, 32, 0, frame)
        if sync:
            self.d.sync()

    def _draw_theme(self) -> None:
        """Tema imleci, tek ARGB görüntü (yumuşak kenarlı)."""
        if self._cached_frame is None:
            self._cached_frame = self._compose_with_hot(self.theme)
        frame = self._cached_frame
        if self._dart and self._composited():
            if not self._bounding_done:
                try:
                    from Xlib.ext import shape
                    shape.rectangles(self._win, shape.SO.Set, shape.SK.Bounding,
                                     0, 0, 0, [(0, 0, self.box, self.box)])
                except Exception as e:
                    print(f"[cursor] shape: {e}", file=sys.stderr)
                self._bounding_done = True
            rest_bucket = (round(self._ac.DART_REST_DEG / 10.0) * 10) % 360
            self._dart_cache.setdefault(rest_bucket, frame)
            self._pose_bucket = rest_bucket
            self._put_frame(frame, sync=True)
            return

        if self._cached_rects is None:
            thr = 1 if self._composited() else 128
            self._cached_rects = alpha_spans(frame, self.box, thr) or [(0, 0, 1, 1)]
        try:
            from Xlib.ext import shape
            shape.rectangles(self._win, shape.SO.Set, shape.SK.Bounding, 0, 0, 0, self._cached_rects)
        except Exception as e:
            print(f"[cursor] shape: {e}", file=sys.stderr)
        self._put_frame(frame, sync=True)

    # ---------------------------------------------------------------- hareket
    def _set_pose(self, angle_deg: float) -> None:
        if not (self._dart and self._argb_visual is not None and self._composited()):
            return
        bucket = (round(angle_deg / 10.0) * 10) % 360
        if bucket == self._pose_bucket:
            return
        frame = self._dart_cache.get(bucket)
        if frame is None:
            dart = self._ac.smooth_dart(self._ac.COLOR, angle_deg=float(bucket),
                                        box=self.box, hot=self.hot)
            if dart is None:
                return
            frame = self._compose_with_hot(dart)
            self._dart_cache[bucket] = frame
        self._pose_bucket = bucket
        self._put_frame(frame, sync=False)

    def start_arrival_orb(self) -> None:
        if not (self._dart and self._argb_visual is not None and self._composited()):
            return
        self._orb_t0 = time.monotonic()
        self._orb_step = -1

    def cancel_effect(self) -> None:
        if self._orb_t0 is None:
            return
        self._orb_t0 = None
        self._orb_step = -1
        self._set_pose(self._ac.DART_REST_DEG)
        self.d.flush()

    def tick_effect(self) -> bool:
        if self._orb_t0 is None:
            return False
        elapsed = time.monotonic() - self._orb_t0
        dur = 0.22
        if elapsed >= dur:
            self._orb_t0 = None
            self._orb_step = -1
            self._set_pose(self._ac.DART_REST_DEG)
            self.d.flush()
            return False
        step = min(13, max(0, int((elapsed / dur) * 14)))
        if step != self._orb_step:
            self._orb_step = step
            frame = self._orb_cache.get(step)
            if frame is None:
                dart = self._ac.smooth_dart(
                    self._ac.COLOR, angle_deg=self._ac.DART_REST_DEG,
                    orb=(step + 1) / 14.0, box=self.box, hot=self.hot,
                )
                if dart is None:
                    self._orb_t0 = None
                    return False
                frame = self._compose_with_hot(dart)
                self._orb_cache[step] = frame
            self._pose_bucket = None
            self._put_frame(frame, sync=False)
            self.d.flush()
        return True

    def _end_move(self) -> None:
        self.d.sync()

    def _place(self, x: int, y: int) -> None:
        self.x, self.y = x, y
        try:
            self._win.configure(x=x - self.hot, y=y - self.hot)
        except Exception:
            return
        self.d.flush()          # sync değil: kare başına gidiş-dönüş beklemesi yok

    def set_visible(self, v):
        self._visible = v
        if not v:
            self._orb_t0 = None
            self._orb_step = -1
        try:
            (self._win.map if v else self._win.unmap)()
            if v:                # sonradan öne gelen pencerelerin altında kalmasın
                from Xlib import X
                self._win.configure(stack_mode=X.Above)
                self.d.sync()
                self._draw()     # unmap içeriği silmiş olabilir (backing store yok)
            self.d.sync()
        except Exception:
            pass

    def close(self):
        try:
            self._win.destroy()
            self.d.sync()
        except Exception:
            pass


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    display = os.environ.get("DISPLAY", ":0")
    for i, a in enumerate(argv):
        if a == "--display" and i + 1 < len(argv):
            display = argv[i + 1]
    serve(XAgentCursor(display=display))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
