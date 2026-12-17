"""Punktwolke an amtlichen Karten ausrichten (Gier + Ost/Nord), Geobasis NRW.

Qt-frei. Verfeinert die GPS-Lage des Luftbilds (core.luftbild) mit Karten,
die unabhängig vom GPS sind:

* **ALKIS-Gebäude** (WFS ``ave:GebaeudeBauwerk``): senkrechte Wandflächen der
  Wolke sollen auf Gebäudekanten liegen (Belohnung), Bodenpunkte nicht in
  Gebäuden (Strafe).
* **nDOM** (WCS, Höhe über Gelände, 0,5 m): kein Punkt soll höher über dem
  Boden schweben, als das Oberflächenmodell dort hoch ist (Strafe; fängt Bäume
  und Wände am falschen Ort).

Gesucht wird eine Drehung um die Mitte der Flugbahn über alle Gierwinkel (2°,
dann 0,25° fein) und je Winkel jede Verschiebung bis ±``SUCHE`` m per
FFT-Korrelation. Die Höhe bleibt unangetastet. Übernommen wird das Ergebnis nur,
wenn es eindeutig ist (:meth:`KartenAusrichtung.pruefe`): genug Wandtreffer,
längs der Hauptwand bestimmt und kein ähnlich guter anderer Winkel innerhalb
dessen, was die GPS-Drehung zulässt.

Alle Koordinaten: ENU um einen ETRS89-Ursprung wie in core.luftbild; die Karten
stehen in ETRS89/UTM 32N (EPSG:25832). Downloads landen im Projekt neben dem
Luftbild und werden je Ausschnitt einmal geholt. Aus der Auswertung vom
2026-12-09 (Skripte ausrichtung_karte.py und geodaten.py) übernommen.
"""
from __future__ import annotations

import math
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt, map_coordinates
from scipy.signal import fftconvolve

from core.gemeinsam import melde, pruefe_abbruch, write_json_atomic
from core.luftbild import EPSG_BILD, enu_nach_utm, utm_nach_enu

WCS_NDOM = "https://www.wcs.nrw.de/geobasis/wcs_nw_ndom"
WFS_ALKIS = "https://www.wfs.nrw.de/geobasis/wfs_nw_alkis_vereinfacht"
QUELLE = "Karten: Geobasis NRW (ALKIS, nDOM), dl-de/zero-2.0"
_KOPF = {"User-Agent": "Super360Studio"}

RES = 0.25          # Raster der Suche [m]
HALB = 70.0         # halbe Kantenlänge des Suchrasters um die Mitte der Flugbahn [m]
SUCHE = 25.0        # größte Verschiebung [m]
SIGMA_WAND = 0.4    # Breite der Wandbelohnung [m]
TOL_FREI = 1.5      # so weit darf ein Punkt über dem nDOM liegen [m]
BIN = 2.0           # Höhenklassen der Freiraum-Strafe [m]
GEW_FREI = 1.0
GEW_BODEN = 1.0

# Wann ein Ergebnis gilt (am Bag 2026-12-14: Score 0,45, Wand 0,69, zweitbester
# Winkel −0,06, längs der Hauptwand auf 0,25 m bestimmt)
MIN_SCORE = 0.15
MIN_WAND = 0.3
MIN_ABSTAND_ZWEITER = 0.1   # Score-Vorsprung vor dem besten anderen zulässigen Winkel
MAX_UNBESTIMMT_M = 2.0      # Breite des Bereichs längs der Hauptwand innerhalb 2 % der Spitze


# ------------------------------------------------------------ Downloads

def _laden(url: str, erwartet: str) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=_KOPF),
                                    timeout=120) as r:
            daten = r.read()
            typ = r.headers.get("Content-Type", "")
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"Kartendienst nicht erreichbar ({url.split('?')[0]}): {exc}") \
            from exc
    if erwartet not in typ:
        raise RuntimeError(f"Kartendienst lieferte {typ!r} statt {erwartet}: "
                           f"{daten[:200]!r}")
    return daten


def _runden(bbox, res):
    e0, n0, e1, n1 = bbox
    return (float(np.floor(e0 / res) * res), float(np.floor(n0 / res) * res),
            float(np.ceil(e1 / res) * res), float(np.ceil(n1 / res) * res))


def _merken(pfad: str, **info) -> None:
    info["abgerufen"] = datetime.now().isoformat(timespec="seconds")
    write_json_atomic(pfad + ".json", info)


def _schreiben(pfad: str, daten: bytes) -> None:
    tmp = pfad + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(daten)
    os.replace(tmp, pfad)


def hole_ndom(bbox, cache_dir: str) -> tuple[np.ndarray, tuple]:
    """nDOM (Höhe über Gelände) für den UTM-Ausschnitt: (Raster, bbox des Rasters)."""
    e0, n0, e1, n1 = _runden(bbox, 0.5)
    pfad = os.path.join(cache_dir, f"ndom_{e0:.1f}_{n0:.1f}_{e1:.1f}_{n1:.1f}.tif")
    if not os.path.isfile(pfad):
        q = (f"SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage&COVERAGEID=nw_ndom"
             f"&SUBSET=x({e0},{e1})&SUBSET=y({n0},{n1})&FORMAT=image/tiff")
        _schreiben(pfad, _laden(f"{WCS_NDOM}?{q}", "tiff"))
        _merken(pfad, dienst=WCS_NDOM, coverage="nw_ndom", epsg=EPSG_BILD,
                bbox=[e0, n0, e1, n1])
    with Image.open(pfad) as im:
        a = np.asarray(im, dtype=np.float32)
        # Lage aus dem TIFF (ModelTiepoint/ModelPixelScale), nicht aus der Anfrage
        tp, sc = im.tag_v2[33922], im.tag_v2[33550]
    be0, bn1 = tp[3], tp[4]
    return a, (be0, bn1 - a.shape[0] * sc[1], be0 + a.shape[1] * sc[0], bn1)


def hole_gebaeude(bbox, cache_dir: str) -> list[np.ndarray]:
    """ALKIS-Gebäudeumringe als (K,2)-Arrays in UTM (nur Außenringe)."""
    e0, n0, e1, n1 = _runden(bbox, 1.0)
    pfad = os.path.join(cache_dir, f"alkis_{e0:.0f}_{n0:.0f}_{e1:.0f}_{n1:.0f}.gml")
    if not os.path.isfile(pfad):
        q = (f"SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES=ave:GebaeudeBauwerk"
             f"&BBOX={e0},{n0},{e1},{n1},urn:ogc:def:crs:EPSG::{EPSG_BILD}")
        _schreiben(pfad, _laden(f"{WFS_ALKIS}?{q}", "xml"))
        _merken(pfad, dienst=WFS_ALKIS, typ="ave:GebaeudeBauwerk", epsg=EPSG_BILD,
                bbox=[e0, n0, e1, n1])
    with open(pfad, encoding="utf-8") as fh:
        gml = fh.read()
    ringe = []
    for block in re.findall(r"<gml:exterior>(.*?)</gml:exterior>", gml, flags=re.S):
        for pl in re.findall(r"<gml:posList[^>]*>([^<]+)</gml:posList>", block):
            ringe.append(np.array(pl.split(), dtype=float).reshape(-1, 2))
    return ringe


# ------------------------------------------------------------ Raster

class EnuGitter:
    """Regelmäßiges ENU-Raster (Zeile 0 = Norden) samt UTM-Lage jeder Zellmitte."""

    def __init__(self, mitte_en, halb_m: float, res_m: float, hoehe_m: float, origin_llh):
        self.res = res_m
        self.n = int(round(2 * halb_m / res_m))
        self.e0 = mitte_en[0] - halb_m
        self.n1 = mitte_en[1] + halb_m
        es = self.e0 + (np.arange(self.n) + 0.5) * res_m
        ns = self.n1 - (np.arange(self.n) + 0.5) * res_m
        E, N = np.meshgrid(es, ns)
        utm = enu_nach_utm(np.column_stack([E.ravel(), N.ravel(),
                                            np.full(E.size, hoehe_m)]), origin_llh)
        self.ue, self.un = utm[:, 0], utm[:, 1]

    def utm_bbox(self, rand: float = 3.0):
        return (self.ue.min() - rand, self.un.min() - rand,
                self.ue.max() + rand, self.un.max() + rand)

    def abtasten(self, raster: np.ndarray, bbox, order: int = 1) -> np.ndarray:
        """Raster in UTM (Zeile 0 = Norden, bbox e0 n0 e1 n1) auf dieses Gitter."""
        be0, bn0, be1, bn1 = bbox
        h, w = raster.shape[:2]
        spalte = (self.ue - be0) / (be1 - be0) * w - 0.5
        zeile = (bn1 - self.un) / (bn1 - bn0) * h - 0.5
        out = map_coordinates(raster.astype(np.float32), [zeile, spalte], order=order,
                              mode="nearest")
        return out.reshape(self.n, self.n)


def wandpunkte(p: np.ndarray, boden: float, max_ebenen: int = 30) -> tuple[np.ndarray, list]:
    """Punkte auf großen senkrechten Ebenen (RANSAC); Bäume bilden keine solchen."""
    import open3d as o3d

    m = (p[:, 2] > boden + 0.8) & (p[:, 2] < boden + 30)
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(p[m])).voxel_down_sample(0.08)
    rest, waende, info = pc, [], []
    o3d.utility.random.seed(1)
    for _ in range(max_ebenen):
        if len(rest.points) < 500:
            break
        (a, b, c, _d), inl = rest.segment_plane(distance_threshold=0.08, ransac_n=3,
                                                num_iterations=3000)
        q = np.asarray(rest.points)[inl]
        nh = np.array([a, b]) / max(math.hypot(a, b), 1e-9)
        tv = np.array([-nh[1], nh[0]])
        s = q[:, :2] @ tv
        laenge = np.percentile(s, 98) - np.percentile(s, 2)
        hoehe = np.percentile(q[:, 2], 98) - np.percentile(q[:, 2], 2)
        if abs(c) < 0.15 and laenge > 4 and hoehe > 2:
            waende.append(q)
            info.append(dict(n=len(q), richtung=math.degrees(math.atan2(tv[1], tv[0])) % 180,
                             laenge=float(laenge), hoehe=float(hoehe)))
        rest = rest.select_by_index(inl, invert=True)
    return (np.vstack(waende) if waende else np.zeros((0, 3))), info


def _dichte(xy, e0, n1, n, gewicht=None) -> np.ndarray:
    sp = np.floor((xy[:, 0] - e0) / RES).astype(int)
    ze = np.floor((n1 - xy[:, 1]) / RES).astype(int)
    ok = (sp >= 0) & (sp < n) & (ze >= 0) & (ze < n)
    d = np.zeros((n, n), dtype=np.float32)
    np.add.at(d, (ze[ok], sp[ok]), 1.0 if gewicht is None else gewicht[ok])
    return d


def _korr(F: np.ndarray, d: np.ndarray, k: int) -> np.ndarray:
    """c[i,j] = Σ_x d(x) · F(x + (i−k, j−k)) für Verschiebungen |·| ≤ k Pixel."""
    full = fftconvolve(F, d[::-1, ::-1], mode="full")
    mitte = d.shape[0] - 1
    return full[mitte - k:mitte + k + 1, mitte - k:mitte + k + 1]


# ------------------------------------------------------------ Suche

@dataclass
class KartenAusrichtung:
    dpsi_deg: float                 # zusätzliche Drehung um pivot
    t_en: np.ndarray                # zusätzliche Verschiebung (Ost, Nord)
    pivot: np.ndarray               # Drehpunkt (Ost, Nord)
    score: float
    anteil_wand: float              # Wandpunkte nahe einer Gebäudekante
    anteil_frei: float              # Punkte über nDOM + Toleranz
    anteil_boden: float             # Bodenpunkte im Gebäude
    n_waende: int
    winkel_kurve: np.ndarray        # (K,2) bester Score je Gierwinkel (2°-Raster)
    unbestimmt_m: float | None      # Breite längs der Hauptwand innerhalb 2 % der Spitze
    zweitbester: dict = field(default_factory=dict)
    gilt: bool = False
    grund: str = ""

    def matrix(self) -> np.ndarray:
        """4×4, wirkt auf ENU-Punkte der GPS-Ausrichtung."""
        c, s = math.cos(math.radians(self.dpsi_deg)), math.sin(math.radians(self.dpsi_deg))
        R = np.array([[c, -s], [s, c]])
        T = np.eye(4)
        T[:2, :2] = R
        T[:2, 3] = self.pivot - R @ self.pivot + self.t_en
        return T

    def pruefe(self, sigma_gier_deg: float) -> None:
        """Setzt ``gilt`` und ``grund``; zulässig sind Winkel bis 3σ der GPS-Drehung."""
        fenster = max(3.0 * sigma_gier_deg, 3.0)
        kv = self.winkel_kurve
        rel = (kv[:, 0] - self.dpsi_deg + 180.0) % 360.0 - 180.0
        andere = (np.abs(rel) > 4.0) & (np.abs((kv[:, 0] + 180.0) % 360.0 - 180.0) <= fenster)
        zweit = float(kv[andere, 1].max()) if andere.any() else None
        self.zweitbester = {"score": zweit, "fenster_deg": fenster}
        if self.n_waende == 0:
            self.gilt, self.grund = False, "keine Wände in der Wolke"
        elif self.anteil_wand < MIN_WAND or self.score < MIN_SCORE:
            self.gilt, self.grund = False, (f"zu wenig Übereinstimmung mit den Gebäuden "
                                           f"(Score {self.score:.2f}, Wand {self.anteil_wand:.2f})")
        elif abs((self.dpsi_deg + 180.0) % 360.0 - 180.0) > fenster:
            self.gilt, self.grund = False, (f"Drehung {self.dpsi_deg:+.1f}° passt nicht zur "
                                           f"GPS-Drehung (±{fenster:.1f}°)")
        elif zweit is not None and self.score - zweit < MIN_ABSTAND_ZWEITER:
            self.gilt, self.grund = False, (f"nicht eindeutig: anderer Winkel fast so gut "
                                           f"({zweit:.2f} gegen {self.score:.2f})")
        elif self.unbestimmt_m is not None and self.unbestimmt_m > MAX_UNBESTIMMT_M:
            self.gilt, self.grund = False, (f"längs der Hauptwand unbestimmt "
                                           f"({self.unbestimmt_m:.1f} m)")
        else:
            self.gilt, self.grund = True, ""

    def bericht(self) -> list[str]:
        z = [f"Kartenausrichtung (ALKIS + nDOM): Drehung {self.dpsi_deg:+.2f}°, Verschiebung "
             f"Ost {self.t_en[0]:+.2f} m, Nord {self.t_en[1]:+.2f} m "
             f"({float(np.linalg.norm(self.t_en)):.2f} m); Score {self.score:.2f} "
             f"(Wand {self.anteil_wand:.2f}, frei {self.anteil_frei:.3f}, Boden im Gebäude "
             f"{self.anteil_boden:.3f}), {self.n_waende} Wände."]
        z.append("  übernommen." if self.gilt else f"  nicht übernommen: {self.grund}.")
        return z


def ausrichten(wolke_enu: np.ndarray, bahn_enu: np.ndarray, boden: float, origin_llh,
               cache_dir: str, progress_cb=None, cancel=None, log=None) -> KartenAusrichtung:
    """Zusätzliche Drehung + Verschiebung, die die Wolke an die Karten legt.

    ``wolke_enu``: Punkte (N,3) im ENU der GPS-Ausrichtung (Stichprobe genügt,
    ~1,5 Mio.), ``bahn_enu`` die Flugbahn darin, ``boden`` die Geländehöhe (ENU-z).
    Lädt nDOM und ALKIS für das Suchraster und ruft :func:`suche`.
    """
    os.makedirs(cache_dir, exist_ok=True)
    pivot = np.asarray(bahn_enu)[:, :2].mean(axis=0)
    melde(progress_cb, 0.02, "Kartenraster anlegen …")
    gitter = EnuGitter(pivot, HALB, RES, boden, origin_llh)
    melde(progress_cb, 0.06, "nDOM laden …")
    ndom, bbox_nd = hole_ndom(gitter.utm_bbox(), cache_dir)
    ndom = np.nan_to_num(ndom, nan=0.0)
    ndom[ndom < -50] = 0.0
    ndom_g = gitter.abtasten(ndom, bbox_nd, order=0)
    melde(progress_cb, 0.1, "ALKIS-Gebäude laden …")
    ringe = [utm_nach_enu(r[:, 0], r[:, 1], origin_llh)[:, :2]
             for r in hole_gebaeude(gitter.utm_bbox(), cache_dir)]
    return suche(wolke_enu, pivot, boden, gitter.e0, gitter.n1, gitter.n, ndom_g, ringe,
                 progress_cb, cancel, log)


def suche(wolke_enu: np.ndarray, pivot: np.ndarray, boden: float, e0: float, n1: float,
          n: int, ndom_g: np.ndarray, ringe_enu: list, progress_cb=None, cancel=None,
          log=None) -> KartenAusrichtung:
    """Die Suche selbst auf einem n×n-Raster (Zelle ``RES``, links oben e0/n1).

    ``ndom_g`` (n,n) Höhe über Gelände je Zelle, ``ringe_enu`` Gebäudeumringe als
    (K,2) in ENU.
    """
    maske = Image.new("L", (n, n), 0)
    kanten = Image.new("L", (n, n), 0)
    dm, dk = ImageDraw.Draw(maske), ImageDraw.Draw(kanten)
    for r in ringe_enu:
        px = [((x - e0) / RES, (n1 - y) / RES) for x, y in np.asarray(r)[:, :2]]
        dm.polygon(px, fill=1)
        dk.line(px, fill=1, width=1)
    maske = np.asarray(maske, dtype=np.float32)
    abst = distance_transform_edt(np.asarray(kanten) == 0) * RES
    k_wand = np.exp(-0.5 * (abst / SIGMA_WAND) ** 2).astype(np.float32)

    melde(progress_cb, 0.15, "Wände in der Wolke suchen …")
    rng = np.random.default_rng(3)
    z_rel = wolke_enu[:, 2] - boden
    W, w_info = wandpunkte(wolke_enu, boden)
    if log is not None:
        log(f"  {len(w_info)} Wandflächen: " +
            ", ".join(f"{i['richtung']:.0f}°/{i['laenge']:.0f} m" for i in w_info))
    if len(W) > 6000:
        W = W[rng.choice(len(W), 6000, replace=False)]
    hi = np.flatnonzero(z_rel > TOL_FREI + 0.5)
    lo = np.flatnonzero(np.abs(z_rel) < 0.3)
    if len(W) == 0 or len(hi) == 0 or len(lo) == 0:
        leer = KartenAusrichtung(0.0, np.zeros(2), pivot, 0.0, 0.0, 0.0, 0.0, len(w_info),
                                 np.array([[0.0, 0.0]]), None)
        leer.gilt, leer.grund = False, "keine Wände oder kein Boden in der Wolke"
        return leer
    H = wolke_enu[rng.choice(hi, min(40000, len(hi)), replace=False)]
    G = wolke_enu[rng.choice(lo, min(8000, len(lo)), replace=False)]
    H_rel = H[:, 2] - boden

    k = int(round(SUCHE / RES))
    bins = np.arange(TOL_FREI + 0.5, H_rel.max() + BIN, BIN)
    frei_masken = [(ndom_g < b - TOL_FREI).astype(np.float32) for b in bins[:-1]]
    h_bin = np.clip(np.digitize(H_rel, bins) - 1, 0, len(bins) - 2)

    def bewerte(dpsi_deg):
        c, s = math.cos(math.radians(dpsi_deg)), math.sin(math.radians(dpsi_deg))
        R = np.array([[c, -s], [s, c]])

        def dreh(p):
            return (p[:, :2] - pivot) @ R.T + pivot

        sw = _korr(k_wand, _dichte(dreh(W), e0, n1, n), k) / len(W)
        Hd = dreh(H)
        sf = np.zeros_like(sw)
        for b in range(len(bins) - 1):
            sel = h_bin == b
            if sel.any():
                sf += _korr(frei_masken[b], _dichte(Hd[sel], e0, n1, n), k)
        sf /= len(H)
        sb = _korr(maske, _dichte(dreh(G), e0, n1, n), k) / len(G)
        return sw - GEW_FREI * sf - GEW_BODEN * sb, sw, sf, sb

    def bestes(score):
        i, j = np.unravel_index(np.argmax(score), score.shape)
        # Verschiebung der Punkte: Zeile nach unten = Süden
        return float(score[i, j]), np.array([(j - k) * RES, -(i - k) * RES]), (i, j)

    winkel = np.arange(-180.0, 180.0, 2.0)
    kurve = []
    for z, dpsi in enumerate(winkel):
        pruefe_abbruch(cancel)
        melde(progress_cb, 0.2 + 0.65 * z / len(winkel), f"Kartenausrichtung: {dpsi:+.0f}° …")
        kurve.append((dpsi, float(bewerte(dpsi)[0].max())))
    kurve = np.array(kurve)
    grob = kurve[np.argmax(kurve[:, 1]), 0]
    fein = []
    for dpsi in np.arange(grob - 2.0, grob + 2.01, 0.25):
        pruefe_abbruch(cancel)
        sc, sw, sf, sb = bewerte(dpsi)
        val, t, ij = bestes(sc)
        fein.append((val, float(dpsi), t, ij, sw[ij], sf[ij], sb[ij], sc))
    melde(progress_cb, 0.95, "Kartenausrichtung: Eindeutigkeit prüfen …")
    val, dpsi, t, ij, a_w, a_f, a_b, sc = max(fein, key=lambda x: x[0])

    # Entlang der Hauptwand (nach der Drehung): ist die Lage dort bestimmt?
    unbestimmt = None
    if w_info:
        richt = math.radians(max(w_info, key=lambda i: i["n"])["richtung"] + dpsi)
        u = np.array([math.cos(richt), math.sin(richt)])
        prof = []
        for schritt in np.arange(-SUCHE, SUCHE + 0.01, RES):
            tt = t + schritt * u
            jj = int(round(tt[0] / RES)) + k
            ii = int(round(-tt[1] / RES)) + k
            if 0 <= ii < sc.shape[0] and 0 <= jj < sc.shape[1]:
                prof.append((schritt, sc[ii, jj]))
        prof = np.array(prof)
        nah = prof[:, 1] >= val - 0.02 * abs(val)
        unbestimmt = float(prof[nah, 0].max() - prof[nah, 0].min())
    return KartenAusrichtung(dpsi_deg=float(dpsi), t_en=t, pivot=pivot, score=float(val),
                             anteil_wand=float(a_w), anteil_frei=float(a_f),
                             anteil_boden=float(a_b), n_waende=len(w_info),
                             winkel_kurve=kurve, unbestimmt_m=unbestimmt)


# --------------------------------------------------------------------------
if __name__ == "__main__":
    # Suche ohne Netz: zwei Gebäude (Wände in zwei Richtungen), Boden, ein Baum;
    # die Wolke liegt um eine bekannte Drehung und Verschiebung daneben.
    rng = np.random.default_rng(11)

    def rechteck(x0, y0, x1, y1):
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]], float)

    gebaeude = [rechteck(-20, 5, 15, 17), rechteck(5, -25, 14, -2)]

    def wolke_aus(geb, mit_boden=True):
        teile = []
        for r in geb:
            for a, b in zip(r[:-1], r[1:]):
                n_p = int(np.linalg.norm(b - a) * 60)
                s_ = rng.uniform(0, 1, n_p)[:, None]
                xy = a + s_ * (b - a)
                teile.append(np.column_stack([xy, rng.uniform(0.0, 9.0, n_p)]))
        if mit_boden:
            g = rng.uniform(-30, 30, (40000, 2))
            drin = np.zeros(len(g), bool)
            for r in geb:
                drin |= ((g[:, 0] > r[:, 0].min()) & (g[:, 0] < r[:, 0].max())
                         & (g[:, 1] > r[:, 1].min()) & (g[:, 1] < r[:, 1].max()))
            g = g[~drin]
            teile.append(np.column_stack([g, rng.normal(0, 0.03, len(g))]))
            baum = rng.normal([-12, -12], 1.2, (3000, 2))
            teile.append(np.column_stack([baum, rng.uniform(2, 7, len(baum))]))
        return np.vstack(teile)

    halb, n = 32.0, int(round(2 * 32.0 / RES))
    pivot = np.zeros(2)
    e0, n1 = -halb, halb
    # nDOM: Gebäude 9 m, Baum 7 m, sonst 0
    es = e0 + (np.arange(n) + 0.5) * RES
    ns = n1 - (np.arange(n) + 0.5) * RES
    E, N = np.meshgrid(es, ns)
    ndom_g = np.zeros((n, n), np.float32)
    for r in gebaeude:
        ndom_g[(E >= r[:, 0].min()) & (E <= r[:, 0].max())
               & (N >= r[:, 1].min()) & (N <= r[:, 1].max())] = 9.0
    ndom_g[np.hypot(E + 12, N + 12) < 3.5] = 7.0

    wahr_dpsi, wahr_t = 1.5, np.array([-2.0, 3.0])          # was die Suche finden soll
    w = wolke_aus(gebaeude)
    c, s_ = math.cos(math.radians(-wahr_dpsi)), math.sin(math.radians(-wahr_dpsi))
    Rinv = np.array([[c, -s_], [s_, c]])
    w_falsch = w.copy()
    w_falsch[:, :2] = (w[:, :2] - wahr_t - pivot) @ Rinv.T + pivot   # Umkehrung der Korrektur
    erg = suche(w_falsch, pivot, 0.0, e0, n1, n, ndom_g, gebaeude)
    erg.pruefe(sigma_gier_deg=1.0)
    print("\n".join(erg.bericht()))
    fehler_t = float(np.linalg.norm(erg.t_en - wahr_t))
    print(f"Drehung {erg.dpsi_deg:+.2f}° (wahr {wahr_dpsi:+.2f}°), Verschiebung um "
          f"{fehler_t:.2f} m daneben, längs der Hauptwand bestimmt auf {erg.unbestimmt_m} m")
    assert abs(erg.dpsi_deg - wahr_dpsi) <= 0.25 and fehler_t <= 0.5 and erg.gilt, erg.grund
    M = erg.matrix()
    zurueck = (w_falsch[:, :2] @ M[:2, :2].T + M[:2, 3])
    assert float(np.median(np.linalg.norm(zurueck - w[:, :2], axis=1))) < 0.5

    # Nur eine lange Wand, länger als das Suchfeld: längs der Wand nicht bestimmt
    eine = [rechteck(-80.0, 0.0, 80.0, 0.4)]
    w1 = wolke_aus([rechteck(-25.0, 0.0, 25.0, 0.4)], mit_boden=False)
    w1 = w1[np.abs(w1[:, 1]) < 0.05]                      # nur die Südseite
    g1 = rng.uniform(-30, 30, (20000, 2))
    g1 = g1[(g1[:, 1] < -0.5) | (g1[:, 1] > 1.0)]
    w1 = np.vstack([w1, np.column_stack([g1, np.zeros(len(g1))])])
    nd1 = np.zeros((n, n), np.float32)
    nd1[(N >= -0.2) & (N <= 0.6)] = 9.0
    erg1 = suche(w1, pivot, 0.0, e0, n1, n, nd1, eine)
    erg1.pruefe(sigma_gier_deg=1.0)
    print("\n".join(erg1.bericht()))
    assert not erg1.gilt and "unbestimmt" in erg1.grund, erg1.grund
    print("ALLE KARTEN-SELBSTTESTS BESTANDEN")
