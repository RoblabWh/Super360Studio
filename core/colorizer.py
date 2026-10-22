"""Punktwolken-Einfaerbung aus Dual-Fisheye-Frames + Extrinsik-Werkzeuge.

- :func:`colorize`         faerbt die FAST-LIO-Punktwolke aus den zeitnaechsten
                           Kamera-Frames ein (Helligkeitsfilter, Himmelssaum-
                           Sperre, k Kandidaten, Rangfolge Linse/Rand/Blaulicht/
                           Himmel).
- :func:`blue_preview`     markiert im Bild, was der Blaulichtfilter als Blau
                           zurueckstellt.
- :func:`overlay_preview`  Pano + projizierte Lidar-Punkte (Tiefe->Turbo) zur
                           visuellen Extrinsik-Justage.
- :func:`auto_calibrate`   grobe Rotationssuche fuer T_imu_cam0 ueber
                           Gradienten-Korrelation Pano <-> Punktprojektion.
- :func:`check_extrinsic`  prueft eine vorhandene Extrinsik: sitzt sie auf einem
                           Gipfel der Foto-Konsistenz oder auf einer Flanke?

Konventionen (ARCHITECTURE.md):
  T_imu_cam0 = Pose von cam0 im IMU/Body-Frame  =>  p_imu = T_imu_cam0 @ p_cam0.
  T_cam0_cam1 aus calib (value0.T_imu_cam[1])   =>  p_cam1 = R01^T (p_cam0 - t01)
  (identisch zur Verwendung in core.stitcher::_build_luts).
  Pano-Strahl (cam0-Frame): [-sin(y)cos(x), -cos(y), sin(y)sin(x)],
  x = u/W*2pi - pi/2, y = v/H*pi  (wie stitcher::_pano_rays / refine_extrinsic).
Qt-frei, kein print (ausser Selbsttest).
"""

from __future__ import annotations

import functools
import itertools
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from core.gemeinsam import pruefe_abbruch as _check_cancel
from core.gemeinsam import write_json_atomic

from core.recording import Recording
from core.stitcher import SPLIT_X, DoubleSphereCamera, EquirectStitcher

# Fisheye-Bildkreis-Pruefung (ARCHITECTURE: Radius <= 740 px um Zentrum 760/760)
_CIRCLE_C = 760.0
_CIRCLE_R = 740.0
_FRAME_LRU = 24         # Frame-Haelften je colorize-Lauf (ein Frame dient Scans ueber +-0,8 s)
_SKY_CLIP_DEFAULT = 250  # alle Kanaele >= : Pixel ist ausgebrannt (Himmel)
_SKY_GROW_DEFAULT = 4    # px Saum um die ausgebrannte Flaeche, s. _blown_mask
_SKY_LUMA_DEFAULT = 200  # ab hier gilt eine Probe als himmelsartig hell
_SKY_SAT_DEFAULT = 0.15  # ... und muss zugleich so flau sein
_PROGRESS_EVERY = 10    # Scans zwischen progress_cb-Aufrufen

ProgressCb = Optional[Callable[[float, str], None]]


# ---------------------------------------------------------------- Basics

_EXPECTED_FRAME_SHAPE = (1520, 3040, 3)


def _check_camera_resolution(bag) -> None:
    """Frame 0 muss 3040x1520 BGR sein (Dual-Fisheye, s. ARCHITECTURE.md).

    Andere Aufloesungen passen nicht zur hinterlegten Kalibrierung
    (SPLIT_X/Bildkreis) und wuerden stillschweigend falsche Farben liefern.
    """
    img = bag.read_camera(0)
    shape = getattr(img, "shape", None)
    if shape == _EXPECTED_FRAME_SHAPE:
        return
    if shape is not None and len(shape) >= 2:
        got = f"{shape[1]}x{shape[0]}"
        if len(shape) != 3 or shape[2] != 3:
            got += " (kein 3-Kanal-Bild)"
    else:
        got = "unbekannt"
    raise RuntimeError(
        f"Unerwartete Kamera-Aufloesung {got} — erwartet 3040x1520 "
        "(Dual-Fisheye). Dieses Bag passt nicht zur hinterlegten "
        "Kalibrierung; Einfaerbung/Vorschau/Kamera-Kalibrierung sind "
        "nicht moeglich.")


def rec_fingerprint(rec) -> str:
    """Identitaets-Fingerprint einer Aufzeichnung (fuer den Farb-Cache).

    Format: "<n_scans>_<n_points>_<stamps[0]:.6f>_<stamps[-1]:.6f>".
    colorize() schreibt den Wert als "rec_fingerprint" in colors/meta.json;
    die UI vergleicht ihn beim Laden mit der aktuellen Aufzeichnung, damit
    Farben einer alten/anderen Aufzeichnung nicht wiederverwendet werden.
    """
    n_scans = int(rec.n_scans)
    n_points = int(rec.n_points)
    s0 = float(rec.stamps[0]) if n_scans > 0 else 0.0
    s1 = float(rec.stamps[-1]) if n_scans > 0 else 0.0
    return f"{n_scans}_{n_points}_{s0:.6f}_{s1:.6f}"


def _inv_rigid(T: np.ndarray) -> np.ndarray:
    """Inverse einer starren 4x4-Transformation."""
    R = T[:3, :3]
    out = np.eye(4, dtype=np.float64)
    out[:3, :3] = R.T
    out[:3, 3] = -R.T @ T[:3, 3]
    return out


@functools.lru_cache(maxsize=4)
def _get_stitcher(calib_json: str, width: int) -> EquirectStitcher:
    return EquirectStitcher(calib_json, width=width)


def _candidate_frames(cam_stamps: np.ndarray, t: float,
                      max_dt: float, k: int) -> list[int]:
    """Frame-Indizes nach |stamp - t| sortiert; nur |dt| <= max_dt, max. k."""
    j = int(np.searchsorted(cam_stamps, t))
    lo = max(0, j - k - 2)
    hi = min(len(cam_stamps), j + k + 2)
    idx = np.arange(lo, hi)
    dt = np.abs(cam_stamps[idx] - t)
    keep = dt <= max_dt
    idx, dt = idx[keep], dt[keep]
    order = np.argsort(dt, kind="stable")
    return idx[order][:k].tolist()


# cv2.remap verlangt Zielbreite/-hoehe < SHRT_MAX (32767); Punktlisten werden
# daher als 2D-Karte fester Breite angeordnet (auffuellen, danach abschneiden).
_REMAP_MAX_W = 16384


def _scan_candidates(cam_stamps: np.ndarray, t_scan: float, k_frames: int,
                     max_dt: float, blue_on: bool) -> list[int]:
    """Frames je Scan: k zeitnaechste, zwei Konsens-Frames (~+-0,8 s) und mit
    Blaulichtfilter vier weitere bei +-0,2/0,4 s. Leer, wenn kein Frame nah genug."""
    cands = _candidate_frames(cam_stamps, t_scan, max_dt, k_frames)
    if not cands:
        return cands
    for t_off in (-_CONSENSUS_SPREAD_S, _CONSENSUS_SPREAD_S):
        for f in _candidate_frames(cam_stamps, t_scan + t_off, 0.25, 1):
            if f not in cands:
                cands.append(f)
    if blue_on:
        for t_off in _BLUE_EXTRA_S:
            for f in _candidate_frames(cam_stamps, t_scan + t_off, 0.1, 1):
                if f not in cands:
                    cands.append(f)
    return cands


def linsen_lage(T_imu_cam0: np.ndarray, calib_json: str, oben=None) -> dict:
    """Welche Linse nach vorne schaut und welche Bildhaelfte kopfueber liegt.

    Vorne ist die Linse, deren Achse mehr in +x des IMU zeigt, die Flugrichtung
    der Drohne. Gemessen an 09-08, 09-25 und dem von Hand getragenen OP-Saal:
    immer Linse 1 (rechte Bildhaelfte), und dort zeigt auch die mittlere
    Bewegung hin; wer die Drohne vor sich hertraegt, steht in Linse 0.
    Kopfueber liegt eine Haelfte, wenn ihr Bild-unten (Kamera-y) nach oben
    zeigt; ``oben`` ist die Lotrechte im IMU-Frame (``gravity_level.up_body``),
    sonst +z.

    Rueckgabe ``{"vorne": 0|1, "hinten": 1|0, "kopfueber": (bool, bool)}``.
    """
    _, _, T01 = DoubleSphereCamera.from_calib(calib_json)
    R0 = np.asarray(T_imu_cam0, dtype=np.float64)[:3, :3]
    achsen = (R0, R0 @ np.asarray(T01, dtype=np.float64)[:3, :3])
    up = np.asarray(oben if oben is not None else (0.0, 0.0, 1.0), dtype=np.float64)
    vorne = int(np.argmax([R[0, 2] for R in achsen]))
    return {"vorne": vorne, "hinten": 1 - vorne,
            "kopfueber": tuple(bool(R[:, 1] @ up > 0.0) for R in achsen)}


def nur_linse(linsen: str, T_imu_cam0: np.ndarray, calib_json: str) -> int:
    """``linsen`` ("beide", "vorne", "hinten") als Linsennummer; -1 = beide."""
    if linsen == "beide":
        return -1
    if linsen not in ("vorne", "hinten"):
        raise ValueError(f"linsen muss beide, vorne oder hinten sein, nicht {linsen!r}.")
    return linsen_lage(T_imu_cam0, calib_json)[linsen]


def aufrecht(img_bgr: np.ndarray, kopfueber) -> np.ndarray:
    """Kamerabild (beide Fisheyes nebeneinander) mit jeder kopfueber liegenden
    Haelfte um 180° gedreht; jede Linse bleibt auf ihrer Seite."""
    out = img_bgr.copy()
    for li, dreh in enumerate(kopfueber):
        if dreh:
            sl = slice(li * SPLIT_X, (li + 1) * SPLIT_X)
            out[:, sl] = cv2.rotate(np.ascontiguousarray(img_bgr[:, sl]), cv2.ROTATE_180)
    return out


def _fern_kandidaten(cam_stamps: np.ndarray, t_scan: float) -> list[int]:
    """Frames bei +-1,5/2,5/3,5 s fuer Punkte, die nur die Drohne gesehen hat.

    Die k zeitnaechsten Frames und die Konsens-Frames (+-0,8 s) zeigen die Drohne
    fast in derselben Richtung; weiter weg hat sie sich gedreht oder bewegt.
    """
    out: list[int] = []
    for t_off in _FERN_S:
        for f in _candidate_frames(cam_stamps, t_scan + t_off, 0.25, 1):
            if f not in out:
                out.append(f)
    return out


def _teilaufzeichnung(rec, idx: np.ndarray) -> Recording:
    """Nur die Punkte ``idx`` (aufsteigend) der Aufzeichnung, Scans und Posen bleiben."""
    scan_of = np.searchsorted(rec.offsets, idx, side="right") - 1
    offsets = np.zeros(rec.n_scans + 1, dtype=np.int64)
    np.cumsum(np.bincount(scan_of, minlength=rec.n_scans), out=offsets[1:])
    return Recording(np.asarray(rec.points[idx]), np.asarray(rec.intensity[idx]),
                     offsets, rec.stamps, rec.poses, rec.meta, rec.gravity_level)


def _blown_mask(img_half: np.ndarray, clip: int, grow: int) -> np.ndarray | None:
    """Ausgebrannte Flaechen (Himmel) plus Saum — dort ist keine Farbe zu holen.

    Der Himmel liefert keine Lidar-Punkte, jede Farbe von dort ist ein Fehlgriff.
    Reines Weiss faengt schon das Helligkeitsfenster ab; das eigentliche Problem
    ist der SAUM: an der Silhouette mischen Blur, JPEG-Ringing und der
    cyanfarbene Farbsaum Himmel und Objekt zu Grauweiss, das mit Luma 190-235
    unter der Obergrenze durchrutscht und Baumkronen weiss ueberzieht. Gemessen
    an den Fluegen: 2-5 px neben der ausgebrannten Flaeche liegt der Median noch
    bei Luma 187-250 und 26-74 %% davon passieren das Fenster; ab ~8-12 px ist es
    normales Bild. Deshalb wird die geklippte Flaeche um ``grow`` Pixel geweitet
    und alles darin verworfen.

    Gibt None zurueck, wenn nichts ausgebrannt ist (dann ist nichts zu tun).
    """
    if grow < 0 or clip > 255:
        return None
    # alle drei Kanaele >= clip; inRange statt img.min(axis=2) — das Numpy-
    # Minimum ueber die Kanalachse kostete ~28 ms je Bildhaelfte und damit
    # mehr als die Haelfte der ganzen Einfaerbung, inRange ~1 ms
    blown = cv2.inRange(img_half, (clip, clip, clip), (255, 255, 255))
    if cv2.countNonZero(blown) == 0:
        return None
    if grow > 0:
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))
        blown = cv2.dilate(blown, ker)
    return blown > 0


def _not_blown(mask: np.ndarray | None, uv: np.ndarray) -> np.ndarray:
    """True, wo das Sample NICHT in der Maske liegt (mask=None => alles frei).

    Fuer den Himmelssaum je Frame und die Drohnenteile je Bag
    (:mod:`core.drohnenmaske`), gerundet auf das naechste Pixel.
    """
    if mask is None:
        return np.ones(len(uv), dtype=bool)
    h, w = mask.shape
    u = np.clip(np.rint(uv[:, 0]).astype(np.int32), 0, w - 1)
    v = np.clip(np.rint(uv[:, 1]).astype(np.int32), 0, h - 1)
    return ~mask[v, u]


def _is_skyish(bgr: np.ndarray, luma: np.ndarray, luma_min: float,
               sat_max: float) -> np.ndarray:
    """Probe sieht aus wie ausgebrannter Himmel: hell UND flau."""
    if len(bgr) == 0:
        return np.zeros(0, dtype=bool)
    mx = bgr.max(axis=1)
    mn = bgr.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    return (luma >= luma_min) & (sat <= sat_max)


def _is_blue(bgr: np.ndarray, hue_lo: float, hue_hi: float, sat_min: float,
             val_min: float) -> np.ndarray:
    """Probe liegt im gewaehlten Blaubereich (Blaulicht).

    Farbton in Grad 0-360 (``hue_lo > hue_hi`` laeuft ueber 0 hinweg),
    Saettigung 0-1, Helligkeit (HSV-V) 0-255. Blaulicht strahlt Flaechen
    gesaettigt blau an; flaues Blaugrau (Daemmerung, Schatten) faellt ueber
    ``sat_min`` heraus.
    """
    if len(bgr) == 0:
        return np.zeros(0, dtype=bool)
    hsv = cv2.cvtColor((np.asarray(bgr, np.float32) / 255.0).reshape(-1, 1, 3),
                       cv2.COLOR_BGR2HSV).reshape(-1, 3)
    h, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2] * 255.0
    if hue_lo <= hue_hi:
        in_hue = (h >= hue_lo) & (h <= hue_hi)
    else:
        in_hue = (h >= hue_lo) | (h <= hue_hi)
    return in_hue & (sat >= sat_min) & (val >= val_min)


def neutralize_blue(colors_rgb: np.ndarray, valid: np.ndarray, hue_lo: float,
                    hue_hi: float, sat_min: float, val_min: float,
                    strength: float, chunk: int = 4_000_000) -> int:
    """Restblau entfernen: Farben im Blaubereich Richtung Grau ziehen (in place).

    Blaulicht, das eine Flaeche in allen Frames anstrahlt, kann die Rangfolge
    nicht ueberstimmen — es gibt keine andere Probe. Die wahre Farbe ist dort
    unbekannt; Grau gleicher Helligkeit (Luma) ist die neutrale Schaetzung.
    ``strength`` 0-1 mischt zwischen Originalfarbe und Grau. Nur gueltige
    Punkte, die Dichte bleibt. Rueckgabe: Zahl der geaenderten Punkte.
    """
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.0:
        return 0
    n = 0
    for a in range(0, len(colors_rgb), chunk):
        c = colors_rgb[a:a + chunk]
        v = valid[a:a + chunk] > 0
        idx = np.flatnonzero(v)
        if idx.size == 0:
            continue
        rgb = c[idx].astype(np.float32)
        m = _is_blue(rgb[:, ::-1], hue_lo, hue_hi, sat_min, val_min)
        if not m.any():
            continue
        x = rgb[m]
        y = 0.299 * x[:, 0] + 0.587 * x[:, 1] + 0.114 * x[:, 2]
        x += s * (y[:, None] - x)
        c[idx[m]] = np.clip(np.rint(x), 0, 255).astype(np.uint8)
        n += int(m.sum())
    return n


def blue_preview(img_bgr: np.ndarray, hue_lo: float, hue_hi: float,
                 sat_min: float, val_min: float) -> tuple[np.ndarray, float]:
    """Bild mit markiertem Blaulicht-Bereich (magenta) und dessen Anteil.

    Grundlage fuer die Einstellung des Blaufilters: was hier markiert ist,
    stellt :func:`colorize` hinter nicht-blaue Proben zurueck.
    """
    px = img_bgr.reshape(-1, 3).astype(np.float32)
    m = _is_blue(px, hue_lo, hue_hi, sat_min, val_min).reshape(img_bgr.shape[:2])
    out = (img_bgr.astype(np.float32) * 0.45).astype(np.uint8)
    out[m] = (255, 0, 255)
    return out, float(m.mean())


def _sample_bgr(img_half: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Bilineares Farbsampling: (N,2) float32-Pixel -> (N,3) float32 BGR."""
    n = int(uv.shape[0])
    if n == 0:
        return np.zeros((0, 3), dtype=np.float32)
    w = min(n, _REMAP_MAX_W)
    rows = -(-n // w)                       # ceil(n / w)
    pad = rows * w - n
    mapx = np.ascontiguousarray(uv[:, 0], dtype=np.float32)
    mapy = np.ascontiguousarray(uv[:, 1], dtype=np.float32)
    if pad:
        mapx = np.pad(mapx, (0, pad))
        mapy = np.pad(mapy, (0, pad))
    s = cv2.remap(img_half, mapx.reshape(rows, w), mapy.reshape(rows, w),
                  cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return s.reshape(rows * w, -1)[:n].astype(np.float32)


# Randzonen-Guard (2026-07-26): Punkte jenseits ~86 Grad Blickwinkel (>700 px
# vom Zentrum) nicht einfaerben — am Bildkreisrand sind die Intrinsik-
# Restfehler am groessten, dort sampeln Silhouettenpunkte Himmel.
_COLOR_RMAX = 700.0
# zeitlicher Versatz der zusaetzlichen Konsens-Frames (andere Drohnenpose)
_CONSENSUS_SPREAD_S = 0.8
# Mit Blaulichtfilter zusaetzlich: das Blaulicht blinkt mit ~0,3-0,5 s Periode
# (gemessen an rosbag_2026-09-19_02-52-40, Kamera ~11 fps). Die k zeitnaechsten
# Frames (80 ms) liegen oft alle in derselben Blinkphase; Frames bei +-0,2 und
# +-0,4 s treffen fast immer auch eine dunkle Phase, +-0,6 und +-1,2 s eine
# andere Blickrichtung auf angestrahlte Flaechen.
_BLUE_EXTRA_S = (-1.2, -0.6, -0.4, -0.2, 0.2, 0.4, 0.6, 1.2)
# Zweiter Durchgang fuer Punkte hinter Drohnenteilen, s. _fern_kandidaten
_FERN_S = (-1.5, 1.5, -2.5, 2.5, -3.5, 3.5)

# Rangfolge der Proben (Bitmaske, groesser = schlechter). Je Punkt zaehlen nur
# die Proben der besten vorhandenen Stufe fuer den Median — schlechtere werden
# zurueckgestellt, nie verworfen: gibt es nur schlechte, faerben sie trotzdem.
# Damit bleibt jeder Punkt eingefaerbt, der es ohne die Filter auch war.
_BAD_EDGE = 1   # Linsenrand: Vignettierung und Farbkippen, Intrinsik-Restfehler
_BAD_BLUE = 2   # im Blaubereich (Blaulicht)
_BAD_SKY = 4    # himmelsartig hell und flau


def _in_circle(uv: np.ndarray) -> np.ndarray:
    """Innerhalb des Fisheye-Bildkreises (und damit im Bild)."""
    du = uv[:, 0] - _CIRCLE_C
    dv = uv[:, 1] - _CIRCLE_C
    r = min(_CIRCLE_R, _COLOR_RMAX)
    return du * du + dv * dv <= r * r


def _equirect_uv(dirs_cam0: np.ndarray, norms: np.ndarray,
                 width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """Richtungen im cam0-Frame -> Equirect-Pixel (u float, v float).

    Exakte Umkehrung von stitcher::_pano_rays:
    ray = [-sin(y)cos(x), -cos(y), sin(y)sin(x)], x = u/W*2pi - pi/2, y = v/H*pi.
    """
    n = np.where(norms > 0.0, norms, 1.0)
    y = np.arccos(np.clip(-dirs_cam0[:, 1] / n, -1.0, 1.0))
    x = np.arctan2(dirs_cam0[:, 2], -dirs_cam0[:, 0])
    u = (x + np.pi / 2.0) / (2.0 * np.pi) * width
    v = y / np.pi * height
    return np.mod(u, width), np.clip(v, 0.0, height - 1e-3)


def _strided_world_points(rec, stride: int,
                          scan_lo: int = 0, scan_hi: int | None = None
                          ) -> tuple[np.ndarray, np.ndarray]:
    """Jeden stride-ten Punkt der Scans [scan_lo, scan_hi) ins Weltsystem.

    Rueckgabe: (Punkte float32 (M,3), globale Punktindizes int64 (M,)).
    """
    if scan_hi is None:
        scan_hi = rec.n_scans
    start = int(rec.offsets[scan_lo])
    stop = int(rec.offsets[scan_hi])
    stride = max(1, int(stride))
    gidx = np.arange(start, stop, stride, dtype=np.int64)
    if gidx.size == 0:
        return np.zeros((0, 3), dtype=np.float32), gidx
    pts = np.asarray(rec.points[gidx], dtype=np.float32)
    scan_of = np.searchsorted(rec.offsets, gidx, side="right") - 1
    R_all = Rotation.from_quat(rec.poses[:, 3:7]).as_matrix().astype(np.float32)
    t_all = rec.poses[:, 0:3].astype(np.float32)
    pw = np.einsum("nij,nj->ni", R_all[scan_of], pts) + t_all[scan_of]
    return pw, gidx


# ================================================================ colorize

@dataclass
class ColorizeParams:
    brightness_min: int = 20      # Graustufen-Schwelle: dunkler => ungueltig
    brightness_max: int = 235     # heller => ungueltig (ueberbelichtet)
    sky_clip: int = _SKY_CLIP_DEFAULT   # alle Kanaele >= : ausgebrannt
    sky_grow: int = _SKY_GROW_DEFAULT   # px Saum drumherum; 0 schaltet ab
    sky_prefer: bool = True             # himmelsartige Proben zurueckstellen
    sky_luma: int = _SKY_LUMA_DEFAULT
    sky_sat: float = _SKY_SAT_DEFAULT
    k_frames: int = 3             # bis zu K zeitnaechste Frames je Scan
    max_dt: float = 0.08          # s; Frames weiter weg ignorieren
    min_range: float = 0.5        # m; naeher an der Kamera nicht einfaerben
    # je Frame die Linse, die den Punkt naeher am Bildzentrum sieht (sonst
    # cam0 bis zum Rand und cam1 nur, wo cam0 nicht hinsieht)
    lens_best: bool = True
    # "beide", oder nur die Linse in Flugrichtung ("vorne") bzw. die andere
    # ("hinten"), s. linsen_lage — von Hand getragen steht man in der hinteren
    linsen: str = "beide"
    # Proben weiter als edge_r px vom Fisheye-Zentrum zurueckstellen;
    # >= _COLOR_RMAX (700) schaltet ab
    edge_r: float = 600.0
    blue_filter: bool = False     # Blaulicht-Proben zurueckstellen
    # Standardbereich iterativ am Nachtflug rosbag_2026-09-19_02-52-40
    # eingestellt, bis kein Blaulicht mehr zu sehen war: Blaulicht erscheint
    # in der Kamera cyanblau (180-200 am haeufigsten, ueberstrahlt bis 150,
    # weil Blau und Gruen zugleich saettigen), gemischt mit Rotlicht violett
    # bis 290; angestrahlte helle Flaechen sind nur blassblau (Saettigung ab
    # ~0,05). Gruen (Baeume, unter 150) bleibt unberuehrt.
    blue_hue_lo: float = 150.0    # Grad 0-360
    blue_hue_hi: float = 290.0
    blue_sat: float = 0.05        # Mindestsaettigung 0-1
    blue_val: float = 10.0        # Mindesthelligkeit (HSV-V) 0-255
    # gibt es fuer einen Punkt nur blaue Proben, zaehlt die am wenigsten blaue
    # (kleinster Blauueberschuss B - max(R, G)) statt des Medians aller
    blue_least: bool = True
    # Restblau: Punkte, deren Farbe am Ende im Blaubereich liegt, bei gleicher
    # Helligkeit um diesen Anteil Richtung Grau ziehen (0 = aus, 1 = ganz grau)
    blue_neutral: float = 1.0
    # Proben auf starren Drohnenteilen (Arme, Motoren, Kabel) verwerfen; die
    # Maske bestimmt core.drohnenmaske je Bag aus dessen Frames
    drone_mask: bool = True
    T_imu_cam0: np.ndarray = field(default_factory=lambda: np.eye(4))


def colorize(rec, bag, calib_json: str, params: ColorizeParams,
             out_dir: str, progress_cb: ProgressCb = None, cancel=None,
             parts: Sequence[tuple] | None = None, backend: str = "auto") -> dict:
    """Faerbt alle Punkte der Aufzeichnung aus den Kamera-Frames ein.

    Je Scan werden bis zu k zeitnaechste Frames plus zwei zeitversetzte
    Konsens-Frames (~+-0,8 s, andere Drohnenpose) gesampelt; je Punkt gewinnt
    der Farb-MEDIAN aller gueltigen Samples (Double-Sphere gueltig, im
    Bildkreis inkl. Randzonen-Guard, Distanz >= min_range, Grauwert im
    Helligkeitsfenster, ausserhalb des Himmelssaums s. :func:`_blown_mask`,
    mit ``drone_mask`` nicht auf einem Drohnenteil s. :mod:`core.drohnenmaske`).
    Mit ``linsen`` "vorne"/"hinten" zaehlt nur diese Linse (:func:`linsen_lage`).
    Punkte, die so keine Probe behalten, weil die Drohne davor stand, holt ein
    zweiter Durchgang aus Frames bei +-1,5 bis 3,5 s (:func:`_fern_kandidaten`).
    Der Median ueberstimmt einzelne Silhouetten-Fehlgriffe (Baumkrone/
    Dachkante sampelt Himmel durch Luecken), die beim frueheren
    Erster-Treffer-Verfahren dauerhaft in der Wolke landeten.

    Vor dem Median gilt eine Rangfolge (s. ``_BAD_*``): Proben vom Linsenrand,
    im Blaubereich (nur mit ``blue_filter``) oder himmelsartige zaehlen nur,
    wenn es fuer den Punkt keine bessere gibt. Der Anteil eingefaerbter Punkte
    sinkt dadurch nicht. Mit ``lens_best`` nimmt jeder Frame die Linse, die den
    Punkt naeher am Bildzentrum sieht; faellt dort die Probe durch, springt die
    andere Linse ein.
    Schreibt colors.bin (uint8 N x 3, RGB!), valid.bin (uint8 N), meta.json.

    ``parts`` bedient zusammengefuehrte Aufzeichnungen (s. core/merge.py):
    eine Liste ``(bag, scan_von, scan_bis)``, je Abschnitt die Kamera des
    zugehoerigen Bags. Ohne ``parts`` gilt ``bag`` fuer alle Scans.

    ``backend``: "auto" rechnet auf der Grafikkarte, wenn OpenCL da ist
    (:mod:`core.colorizer_gpu`, bitgleich zur CPU), sonst auf der CPU;
    "cpu" bzw. "gpu" erzwingen eins davon.
    """
    t_start = time.time()
    T = np.asarray(params.T_imu_cam0, dtype=np.float64)
    if T.shape != (4, 4):
        raise RuntimeError(f"T_imu_cam0 muss 4x4 sein, erhalten {T.shape}.")
    # Abschnitte: ohne parts ein einziger ueber die ganze Aufzeichnung
    if parts:
        teile = [(b, int(v), int(bis)) for b, v, bis in parts]
    else:
        teile = [(bag, 0, int(rec.n_scans))]
    for b, _, _ in teile:
        _check_camera_resolution(b)
    cam0, cam1, T_cam0_cam1 = DoubleSphereCamera.from_calib(calib_json)
    R01 = np.ascontiguousarray(T_cam0_cam1[:3, :3], dtype=np.float32)
    t01 = T_cam0_cam1[:3, 3].astype(np.float32)
    T_cam0_imu = _inv_rigid(T)

    teil_stamps = [t[0].camera_stamps() for t in teile]
    # Drohnenteile: je Abschnitt die Maske seines Bags, (Linse 0, Linse 1)
    drohne_info: list[dict] = []
    if params.drone_mask:
        from core import drohnenmaske
        if progress_cb is not None:
            progress_cb(0.0, "Suche die Drohnenteile im Kamerabild …")
        drohne_info = drohnenmaske.fuer_teile(rec, teile, cancel=cancel)
        drohne = [drohnenmaske.haelften(e["maske"]) for e in drohne_info]
    else:
        drohne = [(None, None)] * len(teile)
    N = rec.n_points

    bmin = float(params.brightness_min)
    bmax = float(params.brightness_max)
    min_r2 = float(params.min_range) ** 2
    sky_clip = int(params.sky_clip)
    sky_grow = int(params.sky_grow)
    sky_prefer = bool(params.sky_prefer)
    sky_luma = float(params.sky_luma)
    sky_sat = float(params.sky_sat)
    lens_best = bool(params.lens_best)
    linse = nur_linse(params.linsen, T, calib_json)
    edge_r = float(params.edge_r)
    blue_on = bool(params.blue_filter)
    blue_args = (float(params.blue_hue_lo), float(params.blue_hue_hi),
                 float(params.blue_sat), float(params.blue_val))
    # kleiner LRU fuer kontiguierliche Frame-Haelften (Dekodierung cacht BagReader)
    halves: OrderedDict[int, tuple[np.ndarray, np.ndarray]] = OrderedDict()

    def get_halves(key):
        """(half0, half1, sky0, sky1) — Bildhaelften plus Himmelssaum-Masken.

        ``key`` ist (Abschnitt, Frame-Index): bei zusammengefuehrten
        Aufzeichnungen zeigen gleiche Frame-Indizes verschiedener Bags auf
        verschiedene Bilder.
        """
        if key in halves:
            halves.move_to_end(key)
            return halves[key]
        ti_, fidx = key
        img = teile[ti_][0].read_camera(fidx)
        h0 = np.ascontiguousarray(img[:, :SPLIT_X])
        h1 = np.ascontiguousarray(img[:, SPLIT_X:2 * SPLIT_X])
        pair = (h0, h1,
                _blown_mask(h0, sky_clip, sky_grow),
                _blown_mask(h1, sky_clip, sky_grow))
        halves[key] = pair
        if len(halves) > _FRAME_LRU:
            halves.popitem(last=False)
        return pair

    gpu_name = None
    if backend not in ("auto", "cpu", "gpu"):
        raise ValueError(f"backend muss auto, cpu oder gpu sein, nicht {backend!r}.")
    if backend != "cpu":
        try:
            from . import colorizer_gpu
        except ImportError:  # pragma: no cover - Direktstart
            import colorizer_gpu  # type: ignore
        gpu_name = colorizer_gpu.available()
        if gpu_name is None and backend == "gpu":
            raise RuntimeError("Keine OpenCL-GPU gefunden (pyopencl installiert? "
                               "OpenCL-Treiber der Grafikkarte da?).")

    def durchgang(rec_d, kandidaten, kmax: int, fortschritt):
        """Ein Lauf ueber alle Scans von ``rec_d``, je Scan die Frames
        ``kandidaten(cam_stamps, t_scan)`` (hoechstens ``kmax``).

        Rueckgabe (colors RGB uint8 (n,3), valid uint8 (n,), gesperrt bool (n,)
        — mindestens eine Probe lag auf der Drohne —, Zaehler).
        """
        if gpu_name is not None:
            return colorizer_gpu.colorize_gpu(
                rec_d, teile, teil_stamps, cam0, cam1, R01, t01, T_cam0_imu, params,
                kandidaten, _inv_rigid, min(_CIRCLE_R, _COLOR_RMAX), kmax,
                drohne=[e["maske"] for e in drohne_info] or None, linse=linse,
                progress_cb=fortschritt, cancel=cancel, check_cancel=_check_cancel)
        N_d, S_d = rec_d.n_points, rec_d.n_scans
        colors = np.zeros((N_d, 3), dtype=np.uint8)
        valid = np.zeros(N_d, dtype=np.uint8)
        gesperrt = np.zeros(N_d, dtype=bool)
        n_valid = n_sky_blocked = n_drone_blocked = n_sky_outvoted = 0
        n_edge_outvoted = n_blue_outvoted = 0
        n_blue_kept = 0          # Punkte, fuer die nur blaue Proben da waren
        n_cam1 = 0               # Proben aus cam1 (Linsenwahl sichtbar machen)
        R_all = Rotation.from_quat(rec_d.poses[:, 3:7]).as_matrix()

        ti = 0
        for i in range(S_d):
            _check_cancel(cancel)
            s, e = int(rec_d.offsets[i]), int(rec_d.offsets[i + 1])
            if e <= s:
                continue
            while ti + 1 < len(teile) and i >= teile[ti][2]:
                ti += 1
            cam_stamps = teil_stamps[ti]
            if len(cam_stamps) == 0:
                continue
            t_scan = float(rec_d.stamps[i])
            cands = kandidaten(cam_stamps, t_scan)
            if not cands:
                continue
            p_body = np.asarray(rec_d.points[s:e], dtype=np.float32)
            p_world = p_body @ R_all[i].T.astype(np.float32) \
                + rec_d.poses[i, 0:3].astype(np.float32)

            sample_ok: list[np.ndarray] = []
            sample_col: list[np.ndarray] = []
            sample_bad: list[np.ndarray] = []
            for fidx in cands:
                T_wi = rec_d.interpolate_pose(float(cam_stamps[fidx]))
                if T_wi is None:
                    continue
                M = (T_cam0_imu @ _inv_rigid(T_wi)).astype(np.float32)
                pc0 = p_world @ M[:3, :3].T + M[:3, 3]
                r2 = np.einsum("ni,ni->n", pc0, pc0)
                rng_ok = r2 >= min_r2

                uv0, geo0 = cam0.project(pc0)
                geo0 &= rng_ok
                geo0 &= _in_circle(uv0)
                if linse == 1:
                    geo0[:] = False

                # cam1 fuer alle Punkte (Linsenwahl) oder nur, wo cam0 nicht hinsieht
                need1 = rng_ok.copy() if lens_best else ~geo0 & rng_ok
                if linse == 0:
                    need1[:] = False
                pc1 = (pc0[need1] - t01) @ R01     # p_cam1 = R01^T (p_cam0 - t01)
                uv1, geo1 = cam1.project(pc1)
                geo1 &= _in_circle(uv1)

                half0, half1, sky0, sky1 = get_halves((ti, fidx))
                dr0, dr1 = drohne[ti]
                n = len(p_world)
                ok = np.zeros(n, dtype=bool)
                col = np.zeros((n, 3), dtype=np.float32)
                bad = np.zeros(n, dtype=np.uint8)
                # Rang je Punkt: erst die Stufe, dann der Abstand zum Bildzentrum
                key = np.full(n, np.inf, dtype=np.float32)

                for sel, uv, half, sky, dr, lens in (
                        (np.flatnonzero(geo0), uv0[geo0], half0, sky0, dr0, 0),
                        (np.flatnonzero(need1)[geo1], uv1[geo1], half1, sky1, dr1, 1)):
                    if sel.size == 0:
                        continue
                    bgr = _sample_bgr(half, uv)
                    g = 0.299 * bgr[:, 2] + 0.587 * bgr[:, 1] + 0.114 * bgr[:, 0]
                    bright = (g >= bmin) & (g <= bmax)
                    # Drohnenteil: die Probe zeigt die Drohne, nie den Punkt
                    nicht_drohne = _not_blown(dr, uv)
                    n_drone_blocked += int((~nicht_drohne).sum())
                    gesperrt[s + sel[~nicht_drohne]] = True
                    free = _not_blown(sky, uv)
                    n_sky_blocked += int((bright & ~free & nicht_drohne).sum())
                    keep = bright & free & nicht_drohne
                    sel, uv, bgr, g = sel[keep], uv[keep], bgr[keep], g[keep]
                    rad = np.hypot(uv[:, 0] - _CIRCLE_C, uv[:, 1] - _CIRCLE_C)
                    b = np.where(rad > edge_r, _BAD_EDGE, 0).astype(np.uint8)
                    if sky_prefer:
                        b |= np.where(_is_skyish(bgr, g, sky_luma, sky_sat),
                                      _BAD_SKY, 0).astype(np.uint8)
                    if blue_on:
                        b |= np.where(_is_blue(bgr, *blue_args),
                                      _BAD_BLUE, 0).astype(np.uint8)
                    k = b.astype(np.float32) * 1000.0 + rad.astype(np.float32)
                    better = k < key[sel]
                    sel = sel[better]
                    key[sel] = k[better]
                    col[sel] = bgr[better]
                    bad[sel] = b[better]
                    ok[sel] = True
                    if lens == 1:
                        n_cam1 += int(better.sum())
                if ok.any():
                    sample_ok.append(ok)
                    sample_col.append(col)
                    sample_bad.append(bad)

            if sample_ok:
                O = np.stack(sample_ok)                     # (k,n)
                C = np.stack(sample_col)                    # (k,n,3)
                B = np.stack(sample_bad)                    # (k,n)
                # Nur die Proben der besten vorhandenen Stufe bestimmen den Median.
                # Der Himmel liefert keine Lidar-Punkte, Blaulicht blinkt, der
                # Linsenrand ist vignettiert: gibt es fuer einen Punkt eine bessere
                # Probe, ist sie die glaubwuerdigere. Gibt es nur schlechte (echte
                # helle Flaeche, blaues Auto), bleiben sie gueltig.
                best = np.where(O, B, 255).min(axis=0)
                use = O & (B == best[None, :])
                if blue_on and bool(params.blue_least):
                    # nur blaue Proben: die am wenigsten blaue zaehlt (bei
                    # Gleichstand der Median der gleich blauen)
                    E = C[..., 0] - np.maximum(C[..., 1], C[..., 2])
                    emin = np.where(use, E, np.inf).min(axis=0)
                    nur_blau = (best & _BAD_BLUE) > 0
                    use &= ~(nur_blau[None, :] & (E > emin[None, :]))
                drop = O & ~use
                n_sky_outvoted += int((drop & (B & _BAD_SKY > 0)).sum())
                n_blue_outvoted += int((drop & (B & _BAD_BLUE > 0)).sum())
                n_edge_outvoted += int((drop & (B & _BAD_EDGE > 0)).sum())
                C[~use] = np.nan
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    med = np.nanmedian(C, axis=0)           # (n,3) BGR
                any_ok = use.any(axis=0)
                n_blue_kept += int((any_ok & (best & _BAD_BLUE > 0)).sum())
                gsel = np.flatnonzero(any_ok) + s
                colors[gsel] = np.nan_to_num(
                    med[any_ok])[:, ::-1].astype(np.uint8)  # BGR -> RGB
                valid[gsel] = 1
                n_valid += int(any_ok.sum())

            if fortschritt is not None and (i % _PROGRESS_EVERY == 0 or i == S_d - 1):
                fortschritt((i + 1) / S_d, f"Faerbe Scan {i + 1}/{S_d}")
        return colors, valid, gesperrt, {
            "n_valid": n_valid, "n_sky_blocked": n_sky_blocked,
            "n_drone_blocked": n_drone_blocked, "n_sky_outvoted": n_sky_outvoted,
            "n_edge_outvoted": n_edge_outvoted, "n_blue_outvoted": n_blue_outvoted,
            "n_blue_kept": n_blue_kept, "n_cam1": n_cam1}

    if gpu_name is not None and progress_cb is not None:
        progress_cb(0.0, f"Färbe auf der GPU ({gpu_name}) …")
    kmax = int(params.k_frames) + 2 + (len(_BLUE_EXTRA_S) if blue_on else 0)
    colors, valid, gesperrt, st = durchgang(
        rec, lambda cs, t: _scan_candidates(cs, t, params.k_frames, params.max_dt,
                                            blue_on),
        kmax, progress_cb)

    # Hinter den Drohnenteilen: Punkte, deren Proben alle auf der Drohne lagen
    # oder sonst durchfielen, aus Frames mit anderer Drohnenpose nachholen.
    # Gemessen an vier Fluegen waren das 0,1-3 % der Punkte; ihre Farbe ohne
    # Maske wich rund doppelt so weit von unabhaengigen Ansichten ab wie sonst.
    nach = np.flatnonzero(gesperrt & (valid == 0))
    n_nachgeholt = 0
    if nach.size:
        fort2 = None if progress_cb is None else (
            lambda f, m: progress_cb(f, f"Hinter den Drohnenteilen: {m}"))
        c2, v2, _, _ = durchgang(_teilaufzeichnung(rec, nach), _fern_kandidaten,
                                 len(_FERN_S), fort2)
        ok2 = v2 > 0
        colors[nach[ok2]] = c2[ok2]
        valid[nach[ok2]] = 1
        n_nachgeholt = int(ok2.sum())
    n_valid = st["n_valid"] + n_nachgeholt
    n_sky_blocked, n_sky_outvoted = st["n_sky_blocked"], st["n_sky_outvoted"]
    n_drone_blocked = st["n_drone_blocked"]
    n_edge_outvoted, n_blue_outvoted = st["n_edge_outvoted"], st["n_blue_outvoted"]
    n_blue_kept, n_cam1 = st["n_blue_kept"], st["n_cam1"]

    n_blue_neutral = 0
    if blue_on and float(params.blue_neutral) > 0.0:
        n_blue_neutral = neutralize_blue(colors, valid, *blue_args,
                                         float(params.blue_neutral))

    os.makedirs(out_dir, exist_ok=True)
    colors.tofile(os.path.join(out_dir, "colors.bin"))
    valid.tofile(os.path.join(out_dir, "valid.bin"))
    frac = float(n_valid) / max(N, 1)
    meta = {
        "extrinsic": T.tolist(),
        "brightness_min": params.brightness_min,
        "brightness_max": params.brightness_max,
        "sky_clip": params.sky_clip,
        "sky_grow": params.sky_grow,
        "sky_prefer": params.sky_prefer,
        "sky_luma": params.sky_luma,
        "sky_sat": params.sky_sat,
        "n_sky_blocked": int(n_sky_blocked),
        "n_sky_outvoted": int(n_sky_outvoted),
        "drone_mask": bool(params.drone_mask),
        "drohnenmaske": [{k: e[k] for k in ("anteil", "frames", "grund")}
                         for e in drohne_info],
        "n_drone_blocked": int(n_drone_blocked),
        "n_drone_nachgeholt": n_nachgeholt,
        "n_drone_ungefaerbt": int(nach.size) - n_nachgeholt,
        "lens_best": lens_best,
        "linsen": params.linsen,
        "linse": linse,
        "edge_r": edge_r,
        "blue_filter": blue_on,
        "blue_hue_lo": blue_args[0],
        "blue_hue_hi": blue_args[1],
        "blue_sat": blue_args[2],
        "blue_val": blue_args[3],
        "n_edge_outvoted": int(n_edge_outvoted),
        "n_blue_outvoted": int(n_blue_outvoted),
        "n_blue_kept": int(n_blue_kept),
        "blue_least": bool(params.blue_least),
        "blue_neutral": float(params.blue_neutral),
        "n_blue_neutral": int(n_blue_neutral),
        "n_cam1_samples": int(n_cam1),
        "backend": "gpu" if gpu_name else "cpu",
        "gpu": gpu_name,
        "k_frames": params.k_frames,
        "max_dt": params.max_dt,
        "min_range": params.min_range,
        "calib_json": str(calib_json),
        "bag": getattr(teile[0][0], "bag_path", None),
        "bags": [getattr(b, "bag_path", None) for b, _, _ in teile],
        "rec_fingerprint": rec_fingerprint(rec),
        "n_points": int(N),
        "n_valid": int(n_valid),
        "frac_valid": frac,
        "runtime_s": round(time.time() - t_start, 2),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    write_json_atomic(os.path.join(out_dir, "meta.json"), meta)
    if progress_cb is not None:
        progress_cb(1.0, f"Einfaerbung fertig: {n_valid}/{N} Punkte gueltig")
    return {"n_valid": int(n_valid), "frac_valid": frac, "out_dir": out_dir,
            "n_sky_blocked": int(n_sky_blocked),
            "n_drone_blocked": int(n_drone_blocked),
            "n_drone_nachgeholt": n_nachgeholt,
            "n_drone_ungefaerbt": int(nach.size) - n_nachgeholt,
            "drohnenmaske": [{k: e[k] for k in ("anteil", "frames", "grund")}
                             for e in drohne_info],
            "n_sky_outvoted": int(n_sky_outvoted),
            "n_edge_outvoted": int(n_edge_outvoted),
            "n_blue_outvoted": int(n_blue_outvoted),
            "n_blue_kept": int(n_blue_kept),
            "n_blue_neutral": int(n_blue_neutral),
            "gpu": gpu_name}


def abschnittsquote(rec, valid, parts) -> list[tuple]:
    """Anteil gueltiger Punkte je Abschnitt einer zusammengefuehrten Karte.

    ``parts`` wie bei :func:`colorize`: ``(bag, von, bis)`` mit Scan-Grenzen.
    Rueckgabe je nicht leerem Abschnitt ``(teil, bag, a, b, anteil)`` mit der
    Abschnittsnummer ab 1, dem Punktbereich ``a:b`` und dem Anteil gueltiger
    Punkte darin; leere Abschnitte fallen weg, ohne die Nummern zu verschieben.
    Ohne ``parts`` oder ``valid`` eine leere Liste.
    """
    if not parts or valid is None:
        return []
    out = []
    for teil, (proxy, von, bis) in enumerate(parts, start=1):
        a = int(rec.offsets[von])
        b = int(rec.offsets[min(bis, rec.n_scans)])
        if b <= a:
            continue
        out.append((teil, proxy, a, b, float(valid[a:b].mean())))
    return out


# ========================================================== overlay_preview

def overlay_preview(rec, bag, calib_json: str, T_imu_cam0: np.ndarray,
                    frame_idx: int, stride: int = 50) -> np.ndarray:
    """Pano (1920x960) + projizierte Karte (Tiefe->Turbo, alpha 0.7), BGR."""
    T = np.asarray(T_imu_cam0, dtype=np.float64)
    if T.shape != (4, 4):
        raise RuntimeError(f"T_imu_cam0 muss 4x4 sein, erhalten {T.shape}.")
    _check_camera_resolution(bag)
    st = _get_stitcher(str(calib_json), 1920)
    W, H = st.width, st.height

    cam_stamps = bag.camera_stamps()
    if not 0 <= int(frame_idx) < len(cam_stamps):
        raise RuntimeError(f"Frame {frame_idx} ausserhalb 0..{len(cam_stamps) - 1}.")
    t_frame = float(cam_stamps[int(frame_idx)])
    T_wi = rec.interpolate_pose(t_frame)
    if T_wi is None:
        raise RuntimeError(
            f"Keine LIO-Pose zum Frame-Zeitpunkt t={t_frame:.3f} s "
            "(Frame liegt ausserhalb der Aufzeichnung).")

    pano = st.stitch(bag.read_camera(int(frame_idx)))

    pw, _ = _strided_world_points(rec, stride)
    M = (_inv_rigid(T) @ _inv_rigid(T_wi)).astype(np.float32)
    pc = pw @ M[:3, :3].T + M[:3, 3]
    d = np.linalg.norm(pc, axis=1)
    keep = d > 0.3
    pc, d = pc[keep], d[keep]
    if pc.shape[0] == 0:
        return pano

    u, v = _equirect_uv(pc, d, W, H)
    order = np.argsort(-d)                     # fern zuerst, nah uebermalt
    u = u[order].astype(np.int32)
    v = v[order].astype(np.int32)
    d = d[order]

    lo, hi = np.percentile(d, [2.0, 98.0])
    dn = np.clip((d - lo) / max(hi - lo, 1e-6), 0.0, 1.0)
    turbo = cv2.applyColorMap((dn * 255).astype(np.uint8).reshape(-1, 1),
                              cv2.COLORMAP_TURBO).reshape(-1, 3)

    canvas = np.zeros_like(pano)
    mask = np.zeros((H, W), dtype=bool)
    for du, dv in ((0, 0), (1, 0), (0, 1), (1, 1)):    # 2x2-px-Punkte
        uu = (u + du) % W
        vv = np.minimum(v + dv, H - 1)
        canvas[vv, uu] = turbo
        mask[vv, uu] = True

    out = pano.copy()
    out[mask] = (0.7 * canvas[mask] + 0.3 * pano[mask]).astype(np.uint8)
    return out


# =========================================================== auto_calibrate

_AC_MAX_RANGE = 40.0            # m


def _rot_distance_deg(Ra: Rotation, Rb: Rotation) -> float:
    return float(np.degrees((Ra.inv() * Rb).magnitude()))


def _top_distinct(scored: list[tuple[float, Rotation]], k: int,
                  min_sep_deg: float) -> list[tuple[float, Rotation]]:
    """Beste k Kandidaten mit paarweisem Winkelabstand >= min_sep_deg."""
    out: list[tuple[float, Rotation]] = []
    for sc, rot in sorted(scored, key=lambda x: -x[0]):
        if all(_rot_distance_deg(rot, r) >= min_sep_deg for _, r in out):
            out.append((sc, rot))
            if len(out) >= k:
                break
    return out


def _default_score_frames(rec, bag, n: int = 5, parts=None) -> list:
    """~n gleichverteilte Kamera-Frames innerhalb der Aufzeichnung (mit Rand).

    Mit ``parts`` (zusammengefuehrte Aufzeichnung, s. :func:`colorize`) s.
    :func:`_teil_score_frames`; ``bag`` bleibt dann unbenutzt.
    """
    if parts:
        return _teil_score_frames(rec, parts, n)
    cs = bag.camera_stamps()
    t0 = float(rec.stamps[0]) + 2.0
    t1 = float(rec.stamps[-1]) - 2.0
    if t1 <= t0:
        t0, t1 = float(rec.stamps[0]), float(rec.stamps[-1])
    targets = np.linspace(t0, t1, n)
    idx = sorted({int(np.clip(np.searchsorted(cs, t), 0, len(cs) - 1))
                  for t in targets})
    return idx


def _teil_score_frames(rec, parts, n: int) -> list[tuple[int, int]]:
    """Anker-Frames einer zusammengefuehrten Aufzeichnung als ``(Abschnitt, Frame)``.

    Die ~n Frames werden nach Flugdauer auf die Abschnitte verteilt (je
    Abschnitt mindestens zwei, mit Rand) und in der Kamera des jeweiligen Bags
    gesucht. Ueber die ganze Aufzeichnung verteilt fielen sie sonst in die Pause
    zwischen den Fluegen und in den zweiten Flug, fuer den das erste Bag keine
    Frames hat; dort sammelten sie sich am letzten Frame des ersten Bags.
    """
    spannen = []
    for ti, (_, von, bis) in enumerate(parts):
        bis = min(int(bis), int(rec.n_scans))
        if bis > int(von):
            spannen.append((ti, float(rec.stamps[int(von)]), float(rec.stamps[bis - 1])))
    gesamt = sum(b - a for _, a, b in spannen)
    idx: set[tuple[int, int]] = set()
    for ti, a, b in spannen:
        cs = parts[ti][0].camera_stamps()
        if len(cs) == 0:
            continue
        anteil = (b - a) / gesamt if gesamt > 0.0 else 1.0 / len(spannen)
        k = max(2, int(round(n * anteil)))
        t0, t1 = a + 2.0, b - 2.0
        if t1 <= t0:
            t0, t1 = a, b
        idx.update((ti, int(np.clip(np.searchsorted(cs, t), 0, len(cs) - 1)))
                   for t in np.linspace(t0, t1, k))
    return sorted(idx)


def _zwischen_frames(frames) -> list:
    """Validierungs-Anker: zeitliche Zwischenpunkte benachbarter Anker-Frames.

    Anker als ``(Abschnitt, Frame)`` mitteln nur innerhalb ihres Abschnitts.
    """
    if len(frames) and isinstance(frames[0], tuple):
        fr = sorted((int(ti), int(f)) for ti, f in frames)
        return sorted({(ta, (a + b) // 2) for (ta, a), (tb, b) in zip(fr[:-1], fr[1:])
                       if ta == tb and (ta, (a + b) // 2) not in fr})
    fr = sorted(int(f) for f in frames)
    return sorted({(a + b) // 2 for a, b in zip(fr[:-1], fr[1:])
                   if (a + b) // 2 not in fr})


def _score_kontext(rec, bag, calib_json: str, frames, cancel, parts, drone_mask=True):
    """:class:`_PhotoScoreContext`; ``parts`` nur fuer zusammengefuehrte Aufzeichnungen."""
    if parts:
        return _PhotoScoreContext(rec, bag, calib_json, frames, cancel=cancel,
                                  parts=parts, drone_mask=drone_mask)
    return _PhotoScoreContext(rec, bag, calib_json, frames, cancel=cancel,
                              drone_mask=drone_mask)


_PC_DOWNSCALE = 2               # Fisheye-Graubilder 1/2-aufgeloest
_PC_PTS_PER_PAIR = 20000
_PC_MIN_SAMPLES = 3000          # Mindestpunkte je Paar fuer gueltige ZNCC
_PC_GRAY_LO, _PC_GRAY_HI = 15.0, 245.0
_PC_PARTNER_DT = (0.8, 2.6)     # s; Partner-Frame-Suchfenster


class _PhotoScoreContext:
    """Foto-Konsistenz-Score fuer die Rotationssuche (primaere Metrik).

    Fuer Frame-Paare (a, b) mit deutlicher Relativbewegung werden dieselben
    Lidar-Weltpunkte in beide Kamerabilder projiziert (cam0, sonst cam1) und
    die Grauwerte verglichen. Nur die korrekte Extrinsik trifft in beiden
    Frames dieselbe Oberflaeche -> hohe ZNCC. Score = Mittel ueber Paare.

    ``parts`` bedient zusammengefuehrte Aufzeichnungen wie bei :func:`colorize`;
    die Anker sind dann ``(Abschnitt, Frame)``. Jedes Paar bleibt in seinem
    Abschnitt: Bild aus dessen Bag, Posen und Partnersuche nur innerhalb der
    Scan-Zeitspanne des Fluges (in der Pause dazwischen interpoliert
    ``interpolate_pose`` sonst zwischen den Fluegen), Lidar-Punkte nur aus
    dessen Scans.

    ``drone_mask``: Proben auf starren Drohnenteilen zaehlen nicht (Maske je
    Bag aus :mod:`core.drohnenmaske`). Sie sehen in beiden Frames eines Paares
    gleich aus, egal welcher Punkt dahinter liegt.
    """

    def __init__(self, rec, bag, calib_json: str,
                 anchor_frames: Sequence, cancel=None, parts=None, drone_mask=True):
        self.cam0, self.cam1, T01 = DoubleSphereCamera.from_calib(calib_json)
        self._R01 = np.ascontiguousarray(T01[:3, :3], dtype=np.float32)
        self._t01 = T01[:3, 3].astype(np.float32)
        if parts:
            teile = [(b, int(v), min(int(bis), int(rec.n_scans))) for b, v, bis in parts]
            anker = [(int(ti), int(f)) for ti, f in anchor_frames]
        else:
            teile = [(bag, None, None)]
            anker = [(0, int(f)) for f in anchor_frames]
        teil_stamps = [t[0].camera_stamps() for t in teile]
        if drone_mask:
            from core import drohnenmaske
            drohne = [drohnenmaske.haelften(e["maske"]) for e in drohnenmaske.fuer_teile(
                rec, [(b, v or 0, rec.n_scans if bis is None else bis) for b, v, bis in teile],
                cancel=cancel)]
        else:
            drohne = [(None, None)] * len(teile)

        def gray_halves(bag, fidx: int) -> tuple[np.ndarray, np.ndarray]:
            img = bag.read_camera(fidx)
            out = []
            for sl in (img[:, :SPLIT_X], img[:, SPLIT_X:2 * SPLIT_X]):
                g = cv2.cvtColor(sl, cv2.COLOR_BGR2GRAY)
                out.append(cv2.resize(
                    g, None, fx=1.0 / _PC_DOWNSCALE, fy=1.0 / _PC_DOWNSCALE,
                    interpolation=cv2.INTER_AREA).astype(np.float32))
            return out[0], out[1]

        self.pairs: list[dict] = []
        self.pair_frames: list[tuple] = []
        for ti, fa in anker:
            _check_cancel(cancel)
            bag_t, von, bis = teile[ti]
            cs = teil_stamps[ti]
            if von is None:
                lo, hi = -np.inf, np.inf
            else:
                lo, hi = float(rec.stamps[von]), float(rec.stamps[bis - 1])
            t_a = float(cs[fa])
            T_a = rec.interpolate_pose(t_a) if lo <= t_a <= hi else None
            if T_a is None:
                continue
            # Partner mit maximaler Relativbewegung (Rotation bevorzugt)
            rot_a = Rotation.from_matrix(T_a[:3, :3])
            best: tuple[float, float] | None = None
            for dt in np.arange(*_PC_PARTNER_DT, 0.2):
                if t_a + dt > hi:
                    break
                T_b = rec.interpolate_pose(t_a + dt)
                if T_b is None:
                    continue
                rel = np.degrees((rot_a.inv()
                                  * Rotation.from_matrix(T_b[:3, :3])).magnitude())
                q = rel + 20.0 * float(np.linalg.norm(T_b[:3, 3] - T_a[:3, 3]))
                if best is None or q > best[0]:
                    best = (q, t_a + dt)
            if best is None:
                continue
            fb = int(np.clip(np.searchsorted(cs, best[1]), 0, len(cs) - 1))
            t_b = float(cs[fb])
            T_b = rec.interpolate_pose(t_b) if lo <= t_b <= hi else None
            if T_b is None or fb == fa:
                continue

            a = int(np.searchsorted(rec.stamps, min(t_a, t_b) - 0.5))
            b = max(int(np.searchsorted(rec.stamps, max(t_a, t_b) + 0.5)), a + 1)
            if von is not None:
                a = min(max(a, von), bis - 1)
                b = min(max(b, a + 1), bis)
            stride = max(1, int(rec.offsets[b] - rec.offsets[a]) // _PC_PTS_PER_PAIR)
            pw, _ = _strided_world_points(rec, stride, a, b)
            Ma = _inv_rigid(T_a).astype(np.float32)
            Mb = _inv_rigid(T_b).astype(np.float32)
            qa = pw @ Ma[:3, :3].T + Ma[:3, 3]
            qb = pw @ Mb[:3, :3].T + Mb[:3, 3]
            keep = ((np.linalg.norm(qa, axis=1) > 0.7)
                    & (np.linalg.norm(qb, axis=1) > 0.7)
                    & (np.linalg.norm(qa, axis=1) < _AC_MAX_RANGE))
            ga = gray_halves(bag_t, fa)
            gb = gray_halves(bag_t, fb)
            self.pairs.append(dict(
                qa=np.ascontiguousarray(qa[keep]),
                qb=np.ascontiguousarray(qb[keep]), ga=ga, gb=gb, dm=drohne[ti]))
            self.pair_frames.append(((ti, fa), (ti, fb)) if parts else (fa, fb))
        if len(self.pairs) < 3:
            raise RuntimeError(
                "Kamera-Kalibrierung: zu wenige Frame-Paare mit gueltiger LIO-Pose.")

    @staticmethod
    def _bilinear(g: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        u = np.clip(u, 0.0, g.shape[1] - 1.001)
        v = np.clip(v, 0.0, g.shape[0] - 1.001)
        u0 = u.astype(np.int32)
        v0 = v.astype(np.int32)
        fu = u - u0
        fv = v - v0
        return (g[v0, u0] * (1 - fu) * (1 - fv) + g[v0, u0 + 1] * fu * (1 - fv)
                + g[v0 + 1, u0] * (1 - fu) * fv + g[v0 + 1, u0 + 1] * fu * fv)

    def _sample(self, gs: tuple[np.ndarray, np.ndarray], pc0: np.ndarray,
                dm=(None, None)) -> tuple[np.ndarray, np.ndarray]:
        """Grauwerte fuer Punkte im cam0-Frame; cam0 zuerst, sonst cam1.

        ``dm``: Drohnenmaske je Linse (volle Aufloesung) oder None.
        """
        uv0, val0 = self.cam0.project(pc0)
        val0 &= _in_circle(uv0)
        if dm[0] is not None:
            val0 &= _not_blown(dm[0], uv0)
        s = np.zeros(pc0.shape[0], dtype=np.float32)
        val = val0.copy()
        if val0.any():
            s[val0] = self._bilinear(gs[0], uv0[val0, 0] / _PC_DOWNSCALE,
                                     uv0[val0, 1] / _PC_DOWNSCALE)
        rest = ~val0
        pc1 = (pc0[rest] - self._t01) @ self._R01
        uv1, val1 = self.cam1.project(pc1)
        val1 &= _in_circle(uv1)
        if dm[1] is not None:
            val1 &= _not_blown(dm[1], uv1)
        idx = np.flatnonzero(rest)[val1]
        if idx.size:
            s[idx] = self._bilinear(gs[1], uv1[val1, 0] / _PC_DOWNSCALE,
                                    uv1[val1, 1] / _PC_DOWNSCALE)
        val[idx] = True
        val &= (s > _PC_GRAY_LO) & (s < _PC_GRAY_HI)
        return s, val

    def score(self, R_imu_cam0: np.ndarray) -> float:
        R = np.ascontiguousarray(R_imu_cam0, dtype=np.float32)
        total = 0.0
        n_ok = 0
        for pd in self.pairs:
            sa, va = self._sample(pd["ga"], pd["qa"] @ R, pd["dm"])
            sb, vb = self._sample(pd["gb"], pd["qb"] @ R, pd["dm"])
            m = va & vb
            if int(m.sum()) < _PC_MIN_SAMPLES:
                continue
            a = sa[m] - sa[m].mean()
            b = sb[m] - sb[m].mean()
            den = np.sqrt(float((a * a).sum()) * float((b * b).sum()))
            if den <= 0.0:
                continue
            total += float((a * b).sum()) / den
            n_ok += 1
        if n_ok < max(3, len(self.pairs) // 2):
            return -1.0      # zu wenig Abdeckung: Kandidat nicht bewertbar
        return total / n_ok


def _hillclimb(ctx, start_rot: Rotation, start_score: float, max_iter: int,
               cancel, schritt_cb: Callable[[int, float], None] | None = None
               ) -> tuple[float, Rotation]:
    """Koordinaten-Hillclimb ueber Yaw/Pitch/Roll mit Schrittweiten 10/3/1 deg.

    Je Runde werden alle 26 Nachbarn der laufend besten Rotation bewertet
    (Reihenfolge von itertools.product); ein Kandidat gewinnt nur bei echt
    hoeherem Score. Hoechstens ``max_iter`` Runden je Schrittweite.
    ``schritt_cb(i, step)`` meldet den Beginn jeder Schrittweite.
    """
    best, best_rot = start_score, start_rot
    for step_i, step in enumerate((10.0, 3.0, 1.0)):
        if schritt_cb is not None:
            schritt_cb(step_i, step)
        for _ in range(max_iter):
            _check_cancel(cancel)
            improved = False
            for dy, dp, dr in itertools.product((-step, 0.0, step), repeat=3):
                if dy == dp == dr == 0.0:
                    continue
                cand = best_rot * Rotation.from_euler(
                    "ZYX", [dy, dp, dr], degrees=True)
                sc = ctx.score(cand.as_matrix())
                if sc > best:
                    best, best_rot, improved = sc, cand, True
            if not improved:
                break
    return best, best_rot


# Schwellen gemessen, nicht geraten: bei +0.044 ZNCC / 2.5 Grad Abstand sinkt die
# Farbstreuung um 3 %, bei +0.143 / 15.7 Grad um 26 %. Nur der zweite Fall ist es
# wert, einen laufenden Einfaerbe-Lauf dafuer abzubrechen; der erste wird
# protokolliert und nicht angemahnt.
_CHECK_MIN_GAIN = 0.08   # ZNCC-Vorsprung, ab dem die Extrinsik als schief gilt
_CHECK_MIN_DEG = 5.0     # ... und so weit muss der bessere Wert weg liegen


def check_extrinsic(rec, bag, calib_json: str, T: np.ndarray,
                    frames: Sequence | None = None, cancel=None,
                    parts: Sequence[tuple] | None = None,
                    drone_mask: bool = True) -> dict:
    """Sitzt ``T`` auf einem Gipfel der Foto-Konsistenz oder auf einer Flanke?

    Ein kurzer Hillclimb (10/3/1 Grad) startet bei ``T``. Bleibt er dort, ist die
    Extrinsik so gut wie das Verfahren sie finden kann. Laeuft er deutlich weg,
    stimmt die gespeicherte Extrinsik nicht — das faellt sonst niemandem auf,
    weil der absolute Score zwischen Fluegen nicht vergleichbar ist (ein um
    16 Grad verdrehter Wert erreichte 0.71, waehrend 0.84 moeglich waren, und
    kostete 26 % Farbqualitaet).

    Absichtlich nur lokal: das volle Gitter von :func:`auto_calibrate` dauert
    rund eine Minute, dieser Test wenige Sekunden und laeuft deshalb vor jeder
    Einfaerbung mit.

    ``parts`` wie bei :func:`colorize` (zusammengefuehrte Aufzeichnung): jeder
    Flug wird fuer sich geprueft, mit eigenen Paaren aus der Kamera seines Bags
    und so vielen wie ein Einzelflug, denn die Schwellen sind an Einzelfluegen
    gemessen; gemischte Paare verduennten einen schiefen Flug. ``frames`` dann
    als ``(Abschnitt, Frame)``. ``suspect``, sobald ein Flug die Schwelle reisst;
    die uebrigen Werte stammen vom schlechtesten Flug (verdaechtig vor
    unverdaechtig, dann groesster Vorsprung ``best_score - score`` — der absolute
    Score ist zwischen Fluegen nicht vergleichbar). Dazu ``teil`` (dessen
    Abschnitt ab 1) und ``teile``: je Flug ``teil`` und dieselben Werte, oder
    ``teil`` und ``fehler``, wenn er zu wenige Frame-Paare hatte.

    ``drone_mask`` s. :class:`_PhotoScoreContext`.

    Rueckgabe: ``{"score", "best_score", "best_T", "dist_deg", "suspect"}``.
    """
    T = np.asarray(T, dtype=np.float64)
    if T.shape != (4, 4):
        raise RuntimeError(f"T muss 4x4 sein, erhalten {T.shape}.")
    if parts:
        return _check_je_flug(rec, calib_json, T, frames, cancel, parts, drone_mask)
    if frames is None:
        frames = _default_score_frames(rec, bag, 8)
    ctx = _PhotoScoreContext(rec, bag, calib_json, frames, cancel=cancel,
                             drone_mask=drone_mask)
    return _check_lage(ctx, T, cancel)


def _check_lage(ctx, T: np.ndarray, cancel) -> dict:
    """Hillclimb ab ``T`` auf einem Paar-Kontext, s. :func:`check_extrinsic`."""
    cur = Rotation.from_matrix(T[:3, :3])
    score = ctx.score(cur.as_matrix())
    best, best_rot = _hillclimb(ctx, cur, score, 20, cancel)
    dist = _rot_distance_deg(cur, best_rot)
    best_T = T.copy()
    best_T[:3, :3] = best_rot.as_matrix()
    return {
        "score": float(score),
        "best_score": float(best),
        "best_T": best_T,
        "dist_deg": float(dist),
        "suspect": bool(best - score >= _CHECK_MIN_GAIN and dist >= _CHECK_MIN_DEG),
    }


def _check_je_flug(rec, calib_json: str, T: np.ndarray, frames, cancel,
                   parts, drone_mask=True) -> dict:
    """:func:`check_extrinsic` fuer eine zusammengefuehrte Aufzeichnung, je Flug."""
    teile: list[dict] = []
    for ti, teil in enumerate(parts):
        _check_cancel(cancel)
        if frames is None:
            fr = _teil_score_frames(rec, [teil], 8)
        else:
            fr = [(0, int(f)) for t, f in frames if int(t) == ti]
        try:
            ctx = _PhotoScoreContext(rec, teil[0], calib_json, fr, cancel=cancel,
                                     parts=[teil], drone_mask=drone_mask)
        except RuntimeError as exc:
            _check_cancel(cancel)
            teile.append({"teil": ti + 1, "fehler": str(exc)})
            continue
        teile.append({"teil": ti + 1, **_check_lage(ctx, T, cancel)})
    gepr = [e for e in teile if "fehler" not in e]
    if not gepr:
        raise RuntimeError(
            "Kamera-Kalibrierung: in keinem Flug genug Frame-Paare mit gueltiger LIO-Pose.")
    schlecht = max(gepr, key=lambda e: (e["suspect"], e["best_score"] - e["score"]))
    return {**schlecht, "teile": teile}


def auto_calibrate(rec, bag, calib_json: str, T_init: np.ndarray | None = None,
                   frames: list | None = None,
                   progress_cb: ProgressCb = None, cancel=None,
                   parts: Sequence[tuple] | None = None,
                   drone_mask: bool = True) -> tuple[np.ndarray, float]:
    """Grobe Rotationssuche fuer T_imu_cam0 (Translation = 0).

    Stufen: volles SO(3)-Gitter (30 deg, plus Prior-Seeds fuer die kopfueber
    montierte Kamera) -> Top-5 -> Koordinaten-Hillclimb mit Schrittweiten
    10/3/1 deg. Score = Foto-Konsistenz (ZNCC der Grauwerte derselben
    Lidar-Punkte, reprojiziert in Frame-Paare mit Relativbewegung); ``frames``
    dient als Anker-Frames der Paare. Die verfeinerten Finalisten werden auf
    einem unabhaengigen Validierungs-Paarsatz bewertet (gegen Overfitting);
    zurueckgegeben wird (T_imu_cam0 4x4, Validierungs-Score). Score < ~0.3
    bedeutet schwache/unsichere Ausrichtung -> UI warnt.

    ``parts`` und ``drone_mask`` wie bei :func:`check_extrinsic`.
    """
    for b in ([p[0] for p in parts] if parts else [bag]):
        _check_camera_resolution(b)
    if frames is None:
        frames = _default_score_frames(rec, bag, 10, parts=parts)
    if progress_cb is not None:
        progress_cb(0.0, "Kamera-Kalibrierung: bereite Frame-Paare vor")
    ctx = _score_kontext(rec, bag, calib_json, frames, cancel, parts, drone_mask)
    # Validierungs-Anker: zeitliche Zwischenpunkte der Optimierungs-Anker
    val_frames = _zwischen_frames(frames)
    try:
        vctx: _PhotoScoreContext | None = _score_kontext(
            rec, bag, calib_json, val_frames, cancel, parts, drone_mask)
    except RuntimeError:
        vctx = None

    def evaluate(rotations: list[Rotation], stage: str, frac0: float,
                 frac1: float) -> list[tuple[float, Rotation]]:
        scored: list[tuple[float, Rotation]] = []
        n = len(rotations)
        for i, rot in enumerate(rotations):
            if i % 16 == 0:
                _check_cancel(cancel)
                if progress_cb is not None:
                    progress_cb(frac0 + (frac1 - frac0) * i / max(n, 1),
                                f"Kamera-Kalibrierung: {stage} ({i + 1}/{n})")
            scored.append((ctx.score(rot.as_matrix()), rot))
        return scored

    # ---- Stufe 1: grobes SO(3)-Gitter (30 deg) + Seeds ----------------------
    grid: list[Rotation] = []
    for yaw in range(-180, 180, 30):
        for pitch in range(-90, 91, 30):
            for roll in range(-180, 180, 30):
                grid.append(Rotation.from_euler(
                    "ZYX", [yaw, pitch, roll], degrees=True))
    # Prioren: Kamera kopfueber montiert -> Identitaet, Roll 180 und die
    # Seitwaerts-Familien Roll +-90, jeweils mit Yaw 0/90/180/270.
    for yaw in (0, 90, 180, 270):
        for roll in (0, 90, 180, -90):
            grid.append(Rotation.from_euler(
                "ZYX", [yaw, 0, roll], degrees=True))
    if T_init is not None:
        Ti = np.asarray(T_init, dtype=np.float64)
        if Ti.shape != (4, 4):
            raise RuntimeError(f"T_init muss 4x4 sein, erhalten {Ti.shape}.")
        grid.append(Rotation.from_matrix(Ti[:3, :3]))

    scored = evaluate(grid, "Grobsuche 30°", 0.02, 0.5)
    top = _top_distinct(scored, 5, 20.0)

    # ---- Stufe 2-4: Koordinaten-Hillclimb (10/3/1 deg) um die Top-5 ----------
    finalists: list[tuple[float, Rotation]] = []
    n_top = len(top)
    for ci, (sc, rot) in enumerate(top):
        _check_cancel(cancel)

        def schritt(step_i: int, step: float, ci: int = ci) -> None:
            if progress_cb is not None:
                frac = 0.5 + 0.45 * (ci * 3 + step_i) / (n_top * 3)
                progress_cb(frac, (f"Kamera-Kalibrierung: Verfeinerung "
                                   f"Kandidat {ci + 1}/{n_top}, {step:.0f}°"))

        # 40 Runden je Schrittweite als Sicherheitslimit
        finalists.append(_hillclimb(ctx, rot, sc, 40, cancel, schritt_cb=schritt))

    # ---- Auswahl auf unabhaengigen Validierungs-Paaren (gegen Overfitting) ---
    if progress_cb is not None:
        progress_cb(0.96, "Kamera-Kalibrierung: Validierung der Finalisten")
    best_sc = -np.inf
    best_rot = finalists[0][1]
    for opt_sc, rot in finalists:
        _check_cancel(cancel)
        sc = vctx.score(rot.as_matrix()) if vctx is not None else opt_sc
        if sc > best_sc:
            best_sc, best_rot = sc, rot

    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = best_rot.as_matrix()
    if progress_cb is not None:
        ypr = best_rot.as_euler("ZYX", degrees=True)
        progress_cb(1.0, (f"Kamera-Kalibrierung fertig: Gier {ypr[0]:.1f}°, "
                          f"Nick {ypr[1]:.1f}°, Roll {ypr[2]:.1f}°, "
                          f"Score={best_sc:.3f}"))
    return T, float(best_sc)


# ======================================================================
# Selbsttest (gegen seg0, siehe ARCHITECTURE.md / Teststrategie)
# ======================================================================
if __name__ == "__main__":
    import sys

    if __package__ in (None, ""):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core.bag_reader import BagReader
    from core.project import Project

    EVID = ("/tmp/super360_modtests/"
            "colorizer")
    BAG = "/home/lena/RosBagSuper_Gui/rosbag_2026-07-11_15-37-07_seg0"
    CALIB = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "calib", "calib_new_vign.json")
    CACHE = "/home/lena/RosBagSuper_Gui/rosbag_suite/cache/rosbag_2026-07-11_15-37-07_seg0"
    os.makedirs(EVID, exist_ok=True)

    rec = Recording.load(os.path.join(CACHE, "recording"))
    bag = BagReader(BAG)
    print(f"recording: {rec.n_scans} scans, {rec.n_points} points; "
          f"bag: {len(bag.camera_stamps())} frames")

    # ---------- Test 0: Himmelssaum-Maske (rein synthetisch) ----------
    print("== Test 0: Himmelssaum-Maske ==")
    img = np.full((60, 60, 3), 100, np.uint8)
    img[10:20, 10:20] = 255                       # ausgebrannte Flaeche
    img[20:22, 10:20] = 220                       # Saum darunter, unter bmax=235
    m0 = _blown_mask(img, 250, 0)
    m4 = _blown_mask(img, 250, 4)
    assert m0 is not None and m0.sum() == 100, m0.sum()
    assert m4.sum() > m0.sum(), "Dilatation hat nicht geweitet"
    assert m4[21, 15] and not m0[21, 15], "Saum wird nicht erfasst"
    assert not m4[10, 40], "Dilatation greift zu weit"
    assert _blown_mask(np.zeros((8, 8, 3), np.uint8), 250, 4) is None
    uv = np.array([[15.0, 21.0], [40.0, 10.0], [-5.0, 999.0]])
    frei = _not_blown(m4, uv)
    assert not frei[0] and frei[1], frei
    assert _not_blown(None, uv).all(), "ohne Maske muss alles frei sein"
    print(f"  geklippt={m0.sum()} px, mit 4 px Saum={m4.sum()} px, "
          f"Saumpixel gesperrt={not frei[0]}, ausserhalb frei={frei[1]}")

    # ---------- Test 0a: Blaulicht-Test (rein synthetisch) ----------
    print("== Test 0a: Blaulicht ==")
    proben = np.array([[230, 90, 20],     # Blaulicht (BGR), Farbton ~218 Grad
                       [140, 120, 110],   # blaugrau, zu flau
                       [20, 20, 200],     # rot
                       [50, 8, 4]],       # blau, aber zu dunkel
                      np.float32)
    blau = _is_blue(proben, 200, 240, 0.4, 60)
    assert blau.tolist() == [True, False, False, False], blau
    rot = _is_blue(proben, 340, 20, 0.4, 60)          # Bereich ueber 0 Grad
    assert rot.tolist() == [False, False, True, False], rot
    bild = np.zeros((4, 4, 3), np.uint8)
    bild[:2] = (230, 90, 20)
    _, anteil = blue_preview(bild, 200, 240, 0.4, 60)
    assert abs(anteil - 0.5) < 1e-9, anteil
    print(f"  Blau erkannt {blau.tolist()}, Umlauf ueber Rot {rot.tolist()}, "
          f"Vorschau-Anteil {anteil:.2f}")
    farben = np.array([[20, 90, 230], [200, 40, 30], [20, 90, 230]], np.uint8)  # RGB
    gueltig = np.array([1, 1, 0], np.uint8)
    n_neu = neutralize_blue(farben, gueltig, 170, 250, 0.25, 40, 1.0)
    assert n_neu == 1, n_neu
    assert np.ptp(farben[0].astype(int)) <= 1, farben[0]        # grau
    assert farben[1].tolist() == [200, 40, 30], "Rot darf nicht neutralisiert werden"
    assert farben[2].tolist() == [20, 90, 230], "ungueltige Punkte bleiben"
    print(f"  Restblau: {n_neu} Punkt grau {farben[0].tolist()}, Rot und ungueltige bleiben")

    # ---------- Test 0b: check_extrinsic ----------
    print("== Test 0b: check_extrinsic ==")
    T_ref = np.eye(4)
    T_ref[:3, :3] = Rotation.from_euler("ZYX", [-92.0, 0.0, 90.0],
                                        degrees=True).as_matrix()
    chk_ref = check_extrinsic(rec, bag, CALIB, T_ref)
    # dieselbe Extrinsik um 12 Grad verdreht muss auffallen
    T_bad = T_ref.copy()
    T_bad[:3, :3] = (Rotation.from_matrix(T_ref[:3, :3])
                     * Rotation.from_euler("ZYX", [12.0, 0.0, 0.0],
                                           degrees=True)).as_matrix()
    chk_bad = check_extrinsic(rec, bag, CALIB, T_bad)
    print(f"  Referenz:  Guete {chk_ref['score']:.3f} -> {chk_ref['best_score']:.3f}, "
          f"{chk_ref['dist_deg']:.1f} Grad, verdaechtig={chk_ref['suspect']}")
    print(f"  12 Grad verdreht: Guete {chk_bad['score']:.3f} -> {chk_bad['best_score']:.3f}, "
          f"{chk_bad['dist_deg']:.1f} Grad, verdaechtig={chk_bad['suspect']}")
    assert chk_bad["suspect"], "verdrehte Extrinsik wurde nicht erkannt"
    assert chk_bad["best_score"] > chk_bad["score"]
    assert chk_bad["dist_deg"] > 5.0

    # ---------- Test 1: auto_calibrate ----------
    print("== Test 1: auto_calibrate ==")
    last_msg = [""]

    def prog(f, m):
        if m != last_msg[0]:
            last_msg[0] = m
            print(f"  [{f * 100:5.1f}%] {m}")

    t0 = time.perf_counter()
    T_found, score = auto_calibrate(rec, bag, CALIB, progress_cb=prog)
    rt_calib = time.perf_counter() - t0
    ypr = Rotation.from_matrix(T_found[:3, :3]).as_euler("ZYX", degrees=True)
    print(f"  found: yaw={ypr[0]:.2f} pitch={ypr[1]:.2f} roll={ypr[2]:.2f} deg  "
          f"score={score:.4f}  runtime={rt_calib:.1f} s")
    print(f"  T_imu_cam0=\n{np.array_str(T_found, precision=4, suppress_small=True)}")

    # Vergleichs-Scores der Foto-Konsistenz
    frames6 = _default_score_frames(rec, bag, 6)
    pctx = _PhotoScoreContext(rec, bag, CALIB, frames6)
    s_id = pctx.score(np.eye(3))
    s_roll180 = pctx.score(Rotation.from_euler("ZYX", [0, 0, 180], degrees=True).as_matrix())
    s_found = pctx.score(T_found[:3, :3])
    print(f"  Foto-ZNCC: identity={s_id:.4f}  roll180={s_roll180:.4f}  "
          f"found={s_found:.4f}")
    frames5 = _default_score_frames(rec, bag, 5)

    # Overlays: 3 Frames, gefundene Extrinsik vs. Identitaet
    ov_frames = [frames5[0], frames5[len(frames5) // 2], frames5[-1]]
    for f in ov_frames:
        ov = overlay_preview(rec, bag, CALIB, T_found, f, stride=50)
        cv2.imwrite(os.path.join(EVID, f"overlay_found_f{f:06d}.png"), ov)
        ov_id = overlay_preview(rec, bag, CALIB, np.eye(4), f, stride=50)
        cv2.imwrite(os.path.join(EVID, f"overlay_identity_f{f:06d}.png"), ov_id)
    print(f"  overlays -> {EVID}/overlay_{{found,identity}}_f*.png")

    # ---------- Test 2: colorize (voll) ----------
    print("== Test 2: colorize seg0 (voll, k=3, Helligkeit 20..235) ==")
    params = ColorizeParams(T_imu_cam0=T_found)
    colors_dir = os.path.join(CACHE, "colors")
    t0 = time.perf_counter()
    res = colorize(rec, bag, CALIB, params, colors_dir, progress_cb=None)
    rt_col = time.perf_counter() - t0
    print(f"  n_valid={res['n_valid']}  frac_valid={res['frac_valid']:.4f}  "
          f"runtime={rt_col:.1f} s  out={res['out_dir']}")

    # ---------- Test 3: Beweis-Render ----------
    print("== Test 3: kolorierte Wolke (Voxel 5 cm) ==")
    import open3d as o3d

    colors_rgb = np.fromfile(os.path.join(colors_dir, "colors.bin"),
                             dtype=np.uint8).reshape(-1, 3)
    valid_mask = np.fromfile(os.path.join(colors_dir, "valid.bin"),
                             dtype=np.uint8).astype(bool)
    world = rec.world_points()
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(world[valid_mask].astype(np.float64))
    pcd.colors = o3d.utility.Vector3dVector(colors_rgb[valid_mask] / 255.0)
    pcd = pcd.voxel_down_sample(0.05)
    ply_path = os.path.join(EVID, "colored_voxel5cm.ply")
    o3d.io.write_point_cloud(ply_path, pcd)
    print(f"  PLY: {ply_path}  ({len(pcd.points)} Punkte)")

    P = np.asarray(pcd.points)
    C = (np.asarray(pcd.colors) * 255).astype(np.uint8)

    rendered = False
    try:
        from open3d.visualization import rendering
        r = rendering.OffscreenRenderer(1280, 960)
        r.scene.set_background([0.12, 0.12, 0.14, 1.0])
        mat = rendering.MaterialRecord()
        mat.shader = "defaultUnlit"
        mat.point_size = 3.0
        # Decke ausblenden, sonst verdeckt sie die Innenansicht
        zcut = np.percentile(P[:, 2], 88.0)
        keep = P[:, 2] < zcut
        pcd_view = o3d.geometry.PointCloud()
        pcd_view.points = o3d.utility.Vector3dVector(P[keep])
        pcd_view.colors = o3d.utility.Vector3dVector(C[keep] / 255.0)
        r.scene.add_geometry("pcd", pcd_view, mat)
        med = np.median(P[keep], axis=0)
        views = [  # Uebersicht schraeg von oben + Innenansicht (Halle)
            ("persp1", med + np.array([8.0, -10.0, 7.0]), med),
            ("persp2", med + np.array([1.4, -2.2, 3.3]),
             med + np.array([-4.6, 2.8, -0.2]))]
        for name, eye, ctr in views:
            r.setup_camera(70.0, ctr.astype(np.float32), eye.astype(np.float32),
                           np.array([0.0, 0.0, 1.0], dtype=np.float32))
            img = np.asarray(r.render_to_image())
            cv2.imwrite(os.path.join(EVID, f"render_{name}.png"),
                        cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        rendered = True
        print(f"  OffscreenRenderer: render_persp1/2.png -> {EVID}")
    except Exception as exc:  # noqa: BLE001 - Renderer optional
        print(f"  OffscreenRenderer nicht verfuegbar ({exc}); nutze Ortho-Fallback")

    def ortho_png(P, C, au, av, aheight, flip_v, path, res=0.03, drop_top=None):
        pp, cc = P, C
        if drop_top is not None:
            zmax = np.percentile(pp[:, drop_top], 88.0)
            keep = pp[:, drop_top] < zmax
            pp, cc = pp[keep], cc[keep]
        order = np.argsort(pp[:, aheight])       # hoechste zuletzt gemalt
        pp, cc = pp[order], cc[order]
        u = ((pp[:, au] - pp[:, au].min()) / res).astype(np.int32)
        v = ((pp[:, av] - pp[:, av].min()) / res).astype(np.int32)
        img = np.zeros((v.max() + 1, u.max() + 1, 3), dtype=np.uint8)
        img[v, u] = cc[:, ::-1]                  # RGB -> BGR
        if flip_v:
            img = img[::-1]
        cv2.imwrite(path, img)
        return img.shape

    sh1 = ortho_png(P, C, 0, 1, 2, True,
                    os.path.join(EVID, "ortho_top.png"), drop_top=2)
    sh2 = ortho_png(P, C, 0, 2, 1, True,
                    os.path.join(EVID, "ortho_side.png"))
    print(f"  Ortho-Fallback: top {sh1}, side {sh2} -> {EVID}")

    # ---------- Test 4: Extrinsik speichern ----------
    prj = Project(BAG)
    prj.save_extrinsic(T_found)
    T_back = prj.load_extrinsic()
    assert T_back is not None and np.abs(T_back - T_found).max() < 1e-12
    print(f"== Test 4: extrinsic.json gespeichert: {prj.extrinsic_json()}")

    with open(os.path.join(EVID, "selftest_metrics.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"auto_calibrate: ypr={np.round(ypr, 2).tolist()} score={score:.4f} "
                 f"runtime={rt_calib:.1f}s\n")
        fh.write(f"photo_zncc identity={s_id:.4f} roll180={s_roll180:.4f} "
                 f"found={s_found:.4f}\n")
        fh.write(f"colorize: n_valid={res['n_valid']} frac={res['frac_valid']:.4f} "
                 f"runtime={rt_col:.1f}s\n")
        fh.write(f"offscreen_render={'ok' if rendered else 'fallback'}\n")
    bag.close()
    print("colorizer SELFTEST OK")
