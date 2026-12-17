"""Luftbild unter der Punktwolke, über GPS ausgerichtet.

Qt-frei. Das Luftbild (Geobasis NRW, DOP 10 cm) wird so in das Weltsystem der
Karte (LIO-Welt) gelegt, wie die GPS-Fixe es sagen. Dafür genügen drei Fixe:
zwei legen die Drehung fest, der dritte stützt beides ab. Genommen werden die
drei, die zusammen Lage UND Drehung am genauesten festlegen — nicht einfach die
drei kleinsten Unsicherheiten, denn drei genaue Fixe dicht beieinander sagen
über die Drehung fast nichts.

Ablauf (:func:`berechne`):

1. :func:`kandidaten` — brauchbare Fixe: mit Fix (3D, DGPS, RTK), bekannter
   horizontaler Unsicherheit ≤ 10 m und einer LIO-Pose zur selben Zeit. Die
   Unsicherheit wächst mit der Geschwindigkeit der Drohne, weil GPS- und
   LIO-Zeitstempel um bis zu ``_ZEITVERSATZ_S`` auseinanderliegen können.
2. :func:`beste_drei` — unter allen Dreiergruppen die mit dem kleinsten
   erwarteten Lagefehler über der Punktwolke: Verschiebung ``2/Σw`` plus
   Drehung ``E|x−c|²/Σw|d|²`` (w = 1/σ², d Abstand eines Fixes vom gewichteten
   Schwerpunkt c, x ein Punkt der Wolke). Die drei müssen ein echtes Dreieck
   bilden: je zwei mindestens ``_MIN_ABSTAND_ANTEIL`` der Flugausdehnung und
   ``_MIN_ZEITABSTAND_S`` auseinander. GPS-Fehler ändern sich nur langsam,
   zwei Fixe kurz nacheinander am selben Ort hätten fast denselben Fehler und
   stützten sich nicht gegenseitig ab.
3. :func:`ausrichten` — Gier und Verschiebung (2D-Umeyama ohne Maßstab,
   gewichtet) aus den drei Fixen; die übrigen brauchbaren Fixe dienen als
   Kontrolle, eine Lösung über alle Fixe als Vergleich.
4. :func:`bodenebene` — Ebene durch den Boden der Wolke; dort liegt das Bild.
   Davor, wo es Gebäude gibt: Feinausrichtung an ALKIS und nDOM (core.karte),
   übernommen nur, wenn sie eindeutig ist; :func:`als_georef` macht aus der
   Lage die Georeferenz für den LAS-Export (ETRS89/UTM 32N).
5. :func:`hole_dop` — Luftbild per WMS, Cache im Projektordner.
6. :func:`ecken_welt` — die Bildecken im Weltsystem der Karte.

Bezugssysteme: Das Luftbild steht in ETRS89/UTM 32N (EPSG:25832). GPS ohne
Korrekturdaten liefert Koordinaten im aktuellen ITRF (WGS84), das sich von
ETRS89 mit der Eurasischen Platte wegbewegt (2026 rund 0,9 m nach Südwest).
Mit Korrekturdaten von SAPOS (DGPS, RTK Float/Fixed, nachträglich per PPK)
steht ein Fix dagegen schon in ETRS89. :func:`fix_bezug` entscheidet das je
Fix: ``GPS_BEZUG`` ohne, ``KORREKTUR_BEZUG`` mit Korrekturen; ein Fix mit
eigenem Attribut ``bezug`` (PPK) bringt seinen Bezug selbst mit.
"""
from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import combinations
from typing import Sequence

import cv2
import numpy as np
from pyproj import Transformer

from core import georef
from core.gemeinsam import melde, pruefe_abbruch, write_json_atomic

#: Dienst und Ebene des Luftbilds (Geobasis NRW, Datenlizenz Deutschland Zero 2.0)
WMS_DOP = "https://www.wms.nrw.de/geobasis/wms_nw_dop"
WMS_EBENE = "nw_dop_rgb"
QUELLE = "Luftbild: Geobasis NRW (DOP), dl-de/zero-2.0"
EPSG_BILD = 25832
#: Bezugssystem der Fixe ohne Korrekturdaten (fix_type ≤ 3)
GPS_BEZUG = "ITRF2014"
#: Bezugssystem der Fixe mit Korrekturdaten (fix_type 4–6): SAPOS liefert ETRS89.
#: Mit einer eigenen RTK-Basis, deren Lage aus GPS gemittelt ist, wäre es ITRF.
KORREKTUR_BEZUG = "ETRS89"

_MAX_SIGMA_M = 10.0          # unsicherere Fixe kommen nicht in Frage
_ZEITVERSATZ_S = 0.1         # angenommener Versatz GPS- zu LIO-Zeitstempeln
_MAX_KANDIDATEN = 100        # Dreiergruppen: C(100, 3) = 161 700
_MIN_ABSTAND_ANTEIL = 0.25   # je zwei der drei Fixe: Anteil der Flugausdehnung
_MIN_ZEITABSTAND_S = 20.0    # je zwei der drei Fixe
_MAX_PRUEF_DREIER = 300      # so viele Dreiergruppen werden an den übrigen Fixen geprüft
_MIN_KONTROLLE = 5           # so viele übrige Fixe braucht die Prüfung
_RAND_M = 15.0               # Bildrand um die Wolke
_MAX_SEITE_M = 3000.0
_MAX_PIXEL = 5000            # Grenze des Dienstes je Seite
_RES_MIN_M = 0.1             # Bodenauflösung des DOP
_ZELLE_BODEN_M = 2.0
_BILD_UNTER_BODEN_M = 0.3    # Bild knapp unter den Boden, damit Bodenpunkte sichtbar bleiben
# grob NRW (Lon, Lat); außerhalb liefert der Dienst nur Weiß
_NRW_LON = (5.8, 9.5)
_NRW_LAT = (50.3, 52.6)
_KOPF = {"User-Agent": "Super360Studio"}

_T_ITRF_ETRS: Transformer | None = None
_T_UTM_ETRS: Transformer | None = None


def _itrf_etrs() -> Transformer:
    global _T_ITRF_ETRS
    if _T_ITRF_ETRS is None:
        _T_ITRF_ETRS = Transformer.from_crs("EPSG:7912", "EPSG:4937", always_xy=True)
    return _T_ITRF_ETRS


def _utm_etrs() -> Transformer:
    global _T_UTM_ETRS
    if _T_UTM_ETRS is None:
        _T_UTM_ETRS = Transformer.from_crs(f"EPSG:{EPSG_BILD}", "EPSG:4937",
                                           always_xy=True)
    return _T_UTM_ETRS


def epoche(stamp: float) -> float:
    """Unix-Zeit -> Dezimaljahr (für die zeitabhängige Datumsumrechnung)."""
    d = datetime.fromtimestamp(float(stamp), tz=timezone.utc)
    j0 = datetime(d.year, 1, 1, tzinfo=timezone.utc)
    j1 = datetime(d.year + 1, 1, 1, tzinfo=timezone.utc)
    return d.year + (d - j0).total_seconds() / (j1 - j0).total_seconds()


def nach_etrs89(lat, lon, h, stamp, bezug="ITRF2014") -> np.ndarray:
    """GPS-Koordinaten -> ETRS89 (N,3) [lat, lon, h].

    ``stamp`` und ``bezug`` ("ITRF2014" oder "ETRS89") je Punkt oder einer für alle.
    """
    lat = np.atleast_1d(np.asarray(lat, dtype=np.float64))
    lon = np.atleast_1d(np.asarray(lon, dtype=np.float64))
    h = np.atleast_1d(np.asarray(h, dtype=np.float64))
    bz = np.broadcast_to(np.asarray(bezug, dtype=object), lat.shape)
    unbekannt = set(bz) - {"ITRF2014", "ETRS89"}
    if unbekannt:
        raise ValueError(f"unbekannter GPS-Bezug: {sorted(unbekannt)}")
    out = np.column_stack([lat, lon, h])
    itrf = bz == "ITRF2014"
    if itrf.any():
        ep = np.broadcast_to(np.asarray([epoche(t) for t in np.atleast_1d(stamp)]),
                             lat.shape).astype(np.float64)
        lo, la, hh, _ = _itrf_etrs().transform(lon[itrf], lat[itrf], h[itrf], ep[itrf])
        out[itrf] = np.column_stack([la, lo, hh])
    return out


def fix_bezug(fix) -> str:
    """Bezugssystem eines Fixes: eigenes Attribut ``bezug``, sonst nach fix_type."""
    eigen = getattr(fix, "bezug", None)
    if eigen:
        return str(eigen)
    ft = getattr(fix, "fix_type", None)
    return KORREKTUR_BEZUG if ft is not None and 4 <= int(ft) <= 6 else GPS_BEZUG


def utm_nach_enu(e, n, origin_llh) -> np.ndarray:
    """ETRS89/UTM 32N (E, N) -> lokales ENU (N,3) um origin_llh (ETRS89)."""
    e = np.atleast_1d(np.asarray(e, dtype=np.float64))
    n = np.atleast_1d(np.asarray(n, dtype=np.float64))
    lon, lat, _h = _utm_etrs().transform(e, n, np.full(e.shape, origin_llh[2]))
    return georef.llh_to_enu(np.asarray(lat), np.asarray(lon),
                             np.full(e.shape, origin_llh[2]), origin_llh)


def enu_nach_utm(enu, origin_llh) -> np.ndarray:
    """Lokales ENU (ETRS89) -> ETRS89/UTM 32N (N,2) [E, N]."""
    llh = georef.enu_to_llh(np.atleast_2d(enu), origin_llh)
    e, n, _h = _utm_etrs().transform(llh[:, 1], llh[:, 0], llh[:, 2],
                                     direction="INVERSE")
    return np.column_stack([e, n])


# ------------------------------------------------------------ Fixe wählen

def sigma_h(fix) -> float | None:
    """Horizontale Unsicherheit (1σ je Achse) eines Fixes in m, sonst None.

    Zuerst die Kovarianz des NavSatFix (u-blox und mavros füllen sie aus hAcc),
    sonst eph_cm (beim u-blox-Empfänger hAcc, s. bag_reader.GpsFix).
    """
    ce = float(getattr(fix, "cov_east_m", float("nan")))
    cn = float(getattr(fix, "cov_north_m", float("nan")))
    if (int(getattr(fix, "cov_type", 0)) > 0 and np.isfinite(ce) and np.isfinite(cn)
            and 0.0 < max(ce, cn) < georef._COV_SENTINEL_M):
        return float(math.sqrt(0.5 * (ce * ce + cn * cn)))
    eph = getattr(fix, "eph_cm", None)
    if eph is not None and 0 < eph < georef._EPH_SENTINEL_CM:
        return float(eph) / 100.0
    return None


def fix_art(fix) -> str:
    """Kurzname der Fix-Art (RTK Fixed, 3D …) für Bericht und Tabelle."""
    ft = getattr(fix, "fix_type", None)
    if ft is None:
        return "Fix"
    return georef.FIX_TYPE_TEXT.get(int(ft), ("?", "?"))[0]


@dataclass
class Kandidaten:
    index: np.ndarray       # (K,) Index in der Fixliste
    stamp: np.ndarray       # (K,)
    sigma: np.ndarray       # (K,) σ des Empfängers [m]
    sigma_eff: np.ndarray   # (K,) mit Geschwindigkeitsanteil [m]
    tempo: np.ndarray       # (K,) Geschwindigkeit laut LIO [m/s]
    enu: np.ndarray         # (K,3) ENU (ETRS89) um origin_llh
    lio: np.ndarray         # (K,3) LIO-Weltposition zur Fixzeit
    origin_llh: tuple       # ETRS89
    bezug: list = field(default_factory=list)   # Bezug je Kandidat


def kandidaten(rec, fixes: Sequence, bezug: str | None = None) -> Kandidaten:
    """Brauchbare Fixe mit LIO-Pose zur selben Zeit (s. Modulkopf).

    ``bezug`` None: je Fix nach :func:`fix_bezug`, sonst für alle derselbe.
    """
    idx, sig, tempo, lio, llh, st, bz = [], [], [], [], [], [], []
    for i, f in enumerate(fixes):
        if getattr(f, "status", -1) < 0 or (float(f.lat) == 0.0 and float(f.lon) == 0.0):
            continue
        ft = getattr(f, "fix_type", None)
        if ft is not None and ft < 3:
            continue
        s = sigma_h(f)
        if s is None or s > _MAX_SIGMA_M:
            continue
        T = rec.interpolate_pose(float(f.stamp))
        if T is None:
            continue
        p = np.asarray(T, dtype=np.float64)[:3, 3]
        Ta = rec.interpolate_pose(float(f.stamp) - 0.1)
        Tb = rec.interpolate_pose(float(f.stamp) + 0.1)
        if Ta is not None and Tb is not None:
            v = float(np.linalg.norm(np.asarray(Tb)[:3, 3] - np.asarray(Ta)[:3, 3]) / 0.2)
        else:
            v = 0.0
        idx.append(i)
        sig.append(s)
        tempo.append(v)
        lio.append(p)
        llh.append((float(f.lat), float(f.lon), float(f.alt)))
        st.append(float(f.stamp))
        bz.append(bezug or fix_bezug(f))
    if len(idx) < 3:
        raise RuntimeError(
            f"Zu wenige brauchbare GPS-Fixe für das Luftbild: {len(idx)}, benötigt 3 "
            "(mit Fix, bekannter Genauigkeit ≤ 10 m und innerhalb der Kartenzeit).")
    llh = np.asarray(llh)
    st = np.asarray(st)
    # Datum je Fix zu seiner Epoche (die Umrechnung ändert sich über einen Flug
    # um Mikrometer, aber so stimmt es auch für zusammengeführte Flüge)
    etrs = nach_etrs89(llh[:, 0], llh[:, 1], llh[:, 2], st, np.asarray(bz, dtype=object))
    sig = np.asarray(sig)
    tempo = np.asarray(tempo)
    beste = int(np.argmin(sig))
    origin = (float(etrs[beste, 0]), float(etrs[beste, 1]), float(etrs[beste, 2]))
    enu = georef.llh_to_enu(etrs[:, 0], etrs[:, 1], etrs[:, 2], origin)
    return Kandidaten(index=np.asarray(idx), stamp=st, sigma=sig,
                      sigma_eff=np.sqrt(sig ** 2 + (tempo * _ZEITVERSATZ_S) ** 2),
                      tempo=tempo, enu=enu, lio=np.asarray(lio), origin_llh=origin,
                      bezug=bz)


def _vorauswahl(k: Kandidaten, n_max: int = _MAX_KANDIDATEN) -> np.ndarray:
    """Je Rasterzelle der beste Fix, davon höchstens n_max (Positionen in k)."""
    xy = k.lio[:, :2]
    ausdehnung = float(np.max(np.ptp(xy, axis=0))) if len(xy) > 1 else 0.0
    zelle = max(1.0, ausdehnung / 20.0)
    ij = np.floor((xy - xy.min(axis=0)) / zelle).astype(np.int64)
    schluessel = ij[:, 0] * 1_000_003 + ij[:, 1]
    ordnung = np.lexsort((k.sigma_eff, schluessel))
    erste = np.ones(len(ordnung), dtype=bool)
    erste[1:] = schluessel[ordnung][1:] != schluessel[ordnung][:-1]
    wahl = ordnung[erste]
    wahl = wahl[np.argsort(k.sigma_eff[wahl], kind="stable")][:n_max]
    if len(wahl) < 3:          # alles in einer Zelle: die drei genauesten
        wahl = np.argsort(k.sigma_eff, kind="stable")[:3]
    return wahl


def beste_drei(k: Kandidaten, wolke_mitte: np.ndarray, wolke_streuung: float
               ) -> tuple[np.ndarray, float, float, float | None]:
    """Die drei Fixe mit dem kleinsten erwarteten Lagefehler über der Wolke.

    ``wolke_mitte`` (2,) und ``wolke_streuung`` = E|x−μ|² der Wolke in der
    Ebene (LIO-Welt). Liefert (Positionen in k, erwarteter RMS-Lagefehler [m],
    erwartete Gier-Unsicherheit [Grad], Stützung).

    Drei Fixe können sich nicht gegenseitig kontrollieren: einer mit
    Meterfehler, dessen σ zu klein angegeben ist, zöge das Bild mit. Darum
    werden die ``_MAX_PRUEF_DREIER`` Gruppen mit kleinstem Lagefehler an allen
    übrigen Fixen geprüft (Stützung = Median von Rest/σ, ideal 1,18): gewählt
    wird die mit kleinstem Lagefehler unter denen, die fast so gut gestützt sind
    wie die beste und deren eigene drei Fixe nicht über 3σ danebenliegen.
    """
    wahl = _vorauswahl(k)
    trip = np.asarray(list(combinations(range(len(wahl)), 3)), dtype=np.int64)
    trip = wahl[trip]                                     # (T,3) Positionen in k
    P = k.lio[trip][:, :, :2]                             # (T,3,2)
    # echtes Dreieck: kleinster Seitenabstand und Zeitabstand der drei
    seite = np.min([np.linalg.norm(P[:, a] - P[:, b], axis=1)
                    for a, b in ((0, 1), (0, 2), (1, 2))], axis=0)
    st = k.stamp[trip]
    zeit = np.min([np.abs(st[:, a] - st[:, b]) for a, b in ((0, 1), (0, 2), (1, 2))],
                  axis=0)
    ausdehnung = float(np.linalg.norm(np.ptp(k.lio[:, :2], axis=0)))
    d_min, t_min = _MIN_ABSTAND_ANTEIL * ausdehnung, _MIN_ZEITABSTAND_S
    ok = (seite >= d_min) & (zeit >= t_min)
    while not ok.any() and (d_min > 0.5 or t_min > 0.5):
        d_min, t_min = 0.5 * d_min, 0.5 * t_min     # kleiner Flug: Forderung lockern
        ok = (seite >= d_min) & (zeit >= t_min)
    if ok.any():
        trip, P = trip[ok], P[ok]
    w = 1.0 / k.sigma_eff[trip] ** 2                      # (T,3)
    W = w.sum(axis=1)
    c = (w[:, :, None] * P).sum(axis=1) / W[:, None]
    S = (w * ((P - c[:, None, :]) ** 2).sum(axis=2)).sum(axis=1)
    S = np.maximum(S, 1e-12)
    J = 2.0 / W + (wolke_streuung + ((c - wolke_mitte) ** 2).sum(axis=1)) / S
    folge = np.argsort(J, kind="stable")[:_MAX_PRUEF_DREIER]
    b, stuetz = int(folge[0]), None
    if len(k.index) - 3 >= _MIN_KONTROLLE:
        werte = []
        for j in folge:
            d = trip[j]
            g, t = starr_2d(k.lio[d, :2], k.enu[d, :2], 1.0 / k.sigma_eff[d] ** 2)
            cg, sg = math.cos(g), math.sin(g)
            r = np.linalg.norm(k.lio[:, :2] @ np.array([[cg, -sg], [sg, cg]]).T + t
                               - k.enu[:, :2], axis=1) / k.sigma_eff
            eigen = np.zeros(len(r), dtype=bool)
            eigen[d] = True
            werte.append((float(np.median(r[~eigen])), float(r[eigen].max())))
        beste = min(v[0] for v in werte)
        grenze = max(1.3 * beste, beste + 0.2)
        for j, (med, eig) in zip(folge, werte):
            if med <= grenze and eig <= 3.0:
                b, stuetz = int(j), med
                break
        else:
            b, stuetz = int(folge[0]), werte[0][0]
    return (trip[b], float(math.sqrt(J[b])), float(math.degrees(math.sqrt(1.0 / S[b]))),
            stuetz)


# ------------------------------------------------------------ Ausrichtung

def starr_2d(p: np.ndarray, q: np.ndarray, w: np.ndarray) -> tuple[float, np.ndarray]:
    """Gier und Verschiebung, die p (LIO, xy) gewichtet auf q (ENU, xy) legen."""
    w = w / w.sum()
    pm, qm = w @ p, w @ q
    pc, qc = p - pm, q - qm
    a = float(np.sum(w * (pc[:, 0] * qc[:, 0] + pc[:, 1] * qc[:, 1])))
    b = float(np.sum(w * (pc[:, 0] * qc[:, 1] - pc[:, 1] * qc[:, 0])))
    gier = math.atan2(b, a)
    c, s = math.cos(gier), math.sin(gier)
    R = np.array([[c, -s], [s, c]])
    return gier, qm - R @ pm


def _matrix(gier: float, t: np.ndarray, dz: float = 0.0) -> np.ndarray:
    c, s = math.cos(gier), math.sin(gier)
    T = np.eye(4)
    T[:2, :2] = [[c, -s], [s, c]]
    T[:2, 3] = t
    T[2, 3] = dz
    return T


@dataclass
class GewaehlterFix:
    index: int              # Index in der Fixliste des Bags
    stamp: float
    t_flug_s: float         # Sekunden ab Beginn der Karte
    art: str                # "RTK Fixed", "3D" …
    sigma_m: float          # Unsicherheit des Empfängers
    tempo_ms: float         # Geschwindigkeit laut LIO
    lio: np.ndarray         # (3,) LIO-Weltposition zur Fixzeit
    rest_m: float           # horizontale Restabweichung nach der Ausrichtung


@dataclass
class LuftbildLage:
    """Ausrichtung LIO-Welt -> ENU (ETRS89) aus drei Fixen, nur Gier und Ost/Nord."""

    T_enu_world: np.ndarray            # 4×4
    origin_llh: tuple                  # ETRS89 [lat, lon, h]
    bezug: str                         # Bezug der drei Fixe, z. B. "ETRS89" oder gemischt
    fixe: list[GewaehlterFix]
    gier_grad: float                   # Drehung LIO-x -> Ost, gegen den Uhrzeigersinn
    sigma_gier_grad: float             # erwartet
    sigma_lage_m: float                # erwarteter RMS-Lagefehler über der Wolke
    n_kandidaten: int
    kontrolle_median_m: float | None   # Abweichung der übrigen Fixe (Median)
    kontrolle_sigma_m: float | None    # deren typische Unsicherheit (Median)
    gier_alle_grad: float | None       # Vergleich: Lösung über alle Fixe
    versatz_alle_m: float | None       # Abstand beider Lösungen in der Wolkenmitte
    hinweise: list[str] = field(default_factory=list)
    karte: object | None = None        # core.karte.KartenAusrichtung, falls gesucht

    def welt_nach_enu(self, p: np.ndarray) -> np.ndarray:
        p = np.atleast_2d(np.asarray(p, dtype=np.float64))
        return p @ self.T_enu_world[:3, :3].T + self.T_enu_world[:3, 3]

    def enu_nach_welt_xy(self, q: np.ndarray) -> np.ndarray:
        """ENU (…,2|3) -> Weltposition in der Ebene (…,2)."""
        q = np.atleast_2d(np.asarray(q, dtype=np.float64))[:, :2]
        R = self.T_enu_world[:2, :2]
        return (q - self.T_enu_world[:2, 3]) @ R

    def an_karte(self) -> bool:
        """Ob die Lage an ALKIS/nDOM ausgerichtet ist (nicht nur am GPS)."""
        return self.karte is not None and bool(getattr(self.karte, "gilt", False))

    def bericht(self) -> list[str]:
        """Zeilen fürs Protokoll (deutsch)."""
        if self.an_karte():
            z = [f"Luftbild-Ausrichtung an der Karte (ALKIS, nDOM): Gier "
                 f"{self.gier_grad:.2f}°. Startwert aus {len(self.fixe)} von "
                 f"{self.n_kandidaten} GPS-Fixen (allein ±{self.sigma_gier_grad:.2f}°, "
                 f"±{self.sigma_lage_m:.2f} m); Bezug der drei: {self.bezug}. Rest unten: "
                 "Abstand der Fixe zur Kartenlage."]
        else:
            z = [f"Luftbild-Ausrichtung aus {len(self.fixe)} von {self.n_kandidaten} "
                 f"brauchbaren GPS-Fixen: Gier {self.gier_grad:.2f}° "
                 f"(erwartet ±{self.sigma_gier_grad:.2f}°), Lage über der Wolke "
                 f"erwartet ±{self.sigma_lage_m:.2f} m; Bezug der drei: {self.bezug}."]
        for i, f in enumerate(self.fixe, 1):
            z.append(f"  Fix {i}: {f.t_flug_s:.1f} s nach Start, {f.art}, σ {f.sigma_m:.2f} m, "
                     f"{f.tempo_ms:.1f} m/s, Rest {f.rest_m:.2f} m")
        if self.kontrolle_median_m is not None:
            z.append(f"  Kontrolle an den übrigen Fixen: Abweichung im Median "
                     f"{self.kontrolle_median_m:.2f} m (deren σ im Median "
                     f"{self.kontrolle_sigma_m:.2f} m).")
        if self.gier_alle_grad is not None:
            z.append(f"  Vergleich, Lösung über alle Fixe: Gier "
                     f"{self.gier_alle_grad:.2f}°, Versatz in der Wolkenmitte "
                     f"{self.versatz_alle_m:.2f} m.")
        z.extend(f"  Hinweis: {h}" for h in self.hinweise)
        if self.karte is not None:
            z.extend("  " + zeile for zeile in self.karte.bericht())
        return z


def ausrichten(rec, fixes: Sequence, wolke_xy: np.ndarray, bezug: str | None = None
               ) -> LuftbildLage:
    """Gier + Ost/Nord aus den drei besten Fixen (s. Modulkopf).

    ``wolke_xy``: Stichprobe der Wolke in der Ebene (LIO-Welt, (M,2)), sie
    gewichtet die Wahl dorthin, wo das Bild stimmen soll.
    """
    k = kandidaten(rec, fixes, bezug)
    xy = np.asarray(wolke_xy, dtype=np.float64)
    if len(xy) == 0:
        xy = k.lio[:, :2]
    mitte = xy.mean(axis=0)
    streuung = float(np.mean(((xy - mitte) ** 2).sum(axis=1)))
    drei, sigma_lage, sigma_gier, stuetzung = beste_drei(k, mitte, streuung)

    w3 = 1.0 / k.sigma_eff[drei] ** 2
    gier, t = starr_2d(k.lio[drei, :2], k.enu[drei, :2], w3)
    dz = float(np.median(k.enu[:, 2] - k.lio[:, 2]))    # Höhe: alle Fixe, robust
    T = _matrix(gier, t, dz)

    def rest(pos):
        q = k.lio[pos] @ T[:3, :3].T + T[:3, 3]
        return np.linalg.norm((q - k.enu[pos])[:, :2], axis=1)

    rest3 = rest(drei)
    stamps = getattr(rec, "stamps", None)
    start = float(stamps[0]) if stamps is not None and len(stamps) else float(k.stamp.min())
    fixe = [GewaehlterFix(index=int(k.index[j]), stamp=float(k.stamp[j]),
                          t_flug_s=float(k.stamp[j]) - start,
                          art=fix_art(fixes[int(k.index[j])]), sigma_m=float(k.sigma[j]),
                          tempo_ms=float(k.tempo[j]), lio=k.lio[j].copy(),
                          rest_m=float(r)) for j, r in zip(drei, rest3)]
    fixe.sort(key=lambda f: f.stamp)

    uebrige = np.setdiff1d(np.arange(len(k.index)), drei)
    kontrolle = kontrolle_sigma = gier_alle = versatz_alle = None
    if len(uebrige):
        kontrolle = float(np.median(rest(uebrige)))
        kontrolle_sigma = float(np.median(k.sigma[uebrige]))
        if len(k.index) >= 5:
            g_a, t_a = starr_2d(k.lio[:, :2], k.enu[:, :2], 1.0 / k.sigma_eff ** 2)
            T_a = _matrix(g_a, t_a)
            gier_alle = math.degrees(g_a)
            m3 = np.array([mitte[0], mitte[1], 0.0])
            versatz_alle = float(np.linalg.norm(
                (T[:3, :3] @ m3 + T[:3, 3] - (T_a[:3, :3] @ m3 + T_a[:3, 3]))[:2]))

    hinweise = []
    if not any(f.art.startswith("RTK") for f in fixe):
        lo, hi = (f"{x:.1f}" for x in (min(f.sigma_m for f in fixe),
                                       max(f.sigma_m for f in fixe)))
        hinweise.append("keiner der drei Fixe ist RTK – die Lage ist nur so genau "
                        f"wie das GPS (σ {lo if lo == hi else lo + '–' + hi} m).")
    if stuetzung is not None and stuetzung > 2.0:
        hinweise.append(f"die übrigen Fixe stützen die Lösung schlecht (Rest im Median "
                        f"{stuetzung:.1f} σ statt ~1,2 σ) — die angegebenen "
                        "Unsicherheiten der Fixe sind zu klein.")
    if sigma_gier > 5.0:
        hinweise.append(f"die Drehung ist unsicher (±{sigma_gier:.1f}°): die "
                        "brauchbaren Fixe liegen zu dicht beieinander.")
    bez3 = sorted({k.bezug[j] for j in drei})
    return LuftbildLage(T_enu_world=T, origin_llh=k.origin_llh, bezug=" + ".join(bez3),
                        fixe=fixe,
                        gier_grad=math.degrees(gier), sigma_gier_grad=sigma_gier,
                        sigma_lage_m=sigma_lage, n_kandidaten=len(k.index),
                        kontrolle_median_m=kontrolle, kontrolle_sigma_m=kontrolle_sigma,
                        gier_alle_grad=gier_alle, versatz_alle_m=versatz_alle,
                        hinweise=hinweise)


def nachpruefen(lage: LuftbildLage, rec, fixes: Sequence, bezug: str | None = None) -> None:
    """Rest der drei Fixe und Kontrolle neu gegen die (geänderte) Lage rechnen."""
    k = kandidaten(rec, fixes, bezug)
    enu = k.enu
    if tuple(k.origin_llh) != tuple(lage.origin_llh):
        llh = georef.enu_to_llh(k.enu, k.origin_llh)
        enu = georef.llh_to_enu(llh[:, 0], llh[:, 1], llh[:, 2], lage.origin_llh)
    rest = np.linalg.norm((lage.welt_nach_enu(k.lio) - enu)[:, :2], axis=1)
    pos = {int(i): j for j, i in enumerate(k.index)}
    eigen = np.zeros(len(rest), dtype=bool)
    for f in lage.fixe:
        if f.index in pos:
            f.rest_m = float(rest[pos[f.index]])
            eigen[pos[f.index]] = True
    if (~eigen).any():
        lage.kontrolle_median_m = float(np.median(rest[~eigen]))


def als_georef(lage: LuftbildLage) -> georef.GeorefResult:
    """Georeferenz aus der Luftbild-Lage (ETRS89/UTM 32N), z. B. für den LAS-Export."""
    utm = enu_nach_utm(np.zeros((1, 3)), lage.origin_llh)[0]
    return georef.GeorefResult(T_enu_world=lage.T_enu_world.copy(),
                               origin_llh=tuple(lage.origin_llh), utm_epsg=EPSG_BILD,
                               rms_m=float(lage.kontrolle_median_m or 0.0),
                               n_used=int(lage.n_kandidaten),
                               utm_offset=(float(utm[0]), float(utm[1])))


# ------------------------------------------------------------ Boden

def bodenebene(punkte: np.ndarray, zelle: float = _ZELLE_BODEN_M,
               max_punkte: int = 400_000, seed: int = 0) -> dict:
    """Ebene z = a·x + b·y + c durch den Boden der Wolke.

    Je Rasterzelle die Höhe am unteren Rand (5 %-Quantil), dann eine Ebene,
    die Dächer, Bäume und Wände (Zellen weit über ihr) schrittweise ausschließt.
    """
    P = np.asarray(punkte)
    if len(P) > max_punkte:
        P = P[np.random.default_rng(seed).choice(len(P), max_punkte, replace=False)]
    P = np.asarray(P, dtype=np.float64)
    if len(P) < 10:
        raise RuntimeError("Zu wenige Punkte in der Wolke für den Boden des Luftbilds.")
    ij = np.floor(P[:, :2] / zelle).astype(np.int64)
    ij -= ij.min(axis=0)
    key = ij[:, 0] * (int(ij[:, 1].max()) + 1) + ij[:, 1]
    o = np.lexsort((P[:, 2], key))
    key_s = key[o]
    start = np.flatnonzero(np.r_[True, key_s[1:] != key_s[:-1]])
    anzahl = np.diff(np.r_[start, len(o)])
    gut = anzahl >= 5
    rang = start + (0.05 * (anzahl - 1)).astype(np.int64)
    Z = P[o[rang[gut]]]
    if len(Z) < 3:
        Z = P[o[start]]
    X = np.column_stack([Z[:, 0], Z[:, 1], np.ones(len(Z))])
    maske = np.ones(len(Z), dtype=bool)
    koef = np.array([0.0, 0.0, float(np.median(Z[:, 2]))])
    for _ in range(10):
        if maske.sum() < 3:
            break
        koef = np.linalg.lstsq(X[maske], Z[maske, 2], rcond=None)[0]
        r = Z[:, 2] - X @ koef
        s = 1.4826 * float(np.median(np.abs(r[maske]))) + 1e-6
        neu = (r < max(0.5, 2.0 * s)) & (r > -max(1.0, 3.0 * s))
        if np.array_equal(neu, maske):
            break
        maske = neu
    a, b, c = (float(v) for v in koef)
    r = Z[maske, 2] - X[maske] @ koef
    return {"a": a, "b": b, "c": c,
            "neigung_grad": float(math.degrees(math.atan(math.hypot(a, b)))),
            "n_zellen": int(maske.sum()), "rms_m": float(np.sqrt(np.mean(r ** 2)))
            if len(r) else 0.0}


def _boden_z(ebene: dict, xy: np.ndarray) -> np.ndarray:
    xy = np.atleast_2d(xy)
    return ebene["a"] * xy[:, 0] + ebene["b"] * xy[:, 1] + ebene["c"]


# ------------------------------------------------------------ Luftbild holen

def bild_bereich(lage: LuftbildLage, wolke_xy: np.ndarray, rand: float = _RAND_M
                 ) -> tuple[tuple[float, float, float, float], float]:
    """UTM-Ausschnitt (e0, n0, e1, n1) über der Wolke und die Auflösung [m/px]."""
    xy = np.asarray(wolke_xy, dtype=np.float64)
    lo = np.percentile(xy, 0.5, axis=0) - rand
    hi = np.percentile(xy, 99.5, axis=0) + rand
    ecken = np.array([[lo[0], lo[1], 0.0], [hi[0], lo[1], 0.0],
                      [hi[0], hi[1], 0.0], [lo[0], hi[1], 0.0]])
    utm = enu_nach_utm(lage.welt_nach_enu(ecken), lage.origin_llh)
    # auf 10 m runden: eine neue Ausrichtung trifft so meist den Cache
    e0, n0 = np.floor(utm.min(axis=0) / 10.0) * 10.0
    e1, n1 = np.ceil(utm.max(axis=0) / 10.0) * 10.0
    seite = max(e1 - e0, n1 - n0)
    if seite > _MAX_SEITE_M:
        raise RuntimeError(f"Die Punktwolke ist für ein Luftbild zu ausgedehnt "
                           f"({seite:.0f} m, höchstens {_MAX_SEITE_M:.0f} m).")
    res = max(_RES_MIN_M, math.ceil(seite / _MAX_PIXEL / 0.05) * 0.05)
    return (float(e0), float(n0), float(e1), float(n1)), float(res)


def hole_dop(bbox: tuple, res: float, cache_dir: str, cancel=None) -> tuple[np.ndarray, str]:
    """Luftbild (BGR uint8) für den UTM-Ausschnitt; (Bild, Dateipfad).

    Wird je Ausschnitt einmal abgerufen und unter ``cache_dir`` gehalten.
    """
    e0, n0, e1, n1 = bbox
    w = int(round((e1 - e0) / res))
    h = int(round((n1 - n0) / res))
    os.makedirs(cache_dir, exist_ok=True)
    pfad = os.path.join(cache_dir, f"dop_{e0:.0f}_{n0:.0f}_{e1:.0f}_{n1:.0f}_{res:.2f}.jpg")
    if not os.path.isfile(pfad):
        pruefe_abbruch(cancel)
        q = urllib.parse.urlencode({
            "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap",
            "LAYERS": WMS_EBENE, "STYLES": "", "CRS": f"EPSG:{EPSG_BILD}",
            "BBOX": f"{e0},{n0},{e1},{n1}", "WIDTH": w, "HEIGHT": h,
            "FORMAT": "image/jpeg"})
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{WMS_DOP}?{q}",
                                                               headers=_KOPF),
                                        timeout=180) as r:
                daten = r.read()
                typ = r.headers.get("Content-Type", "")
        except (urllib.error.URLError, OSError) as exc:
            raise RuntimeError(f"Luftbild konnte nicht geladen werden ({WMS_DOP}): "
                               f"{exc}") from exc
        pruefe_abbruch(cancel)
        if not typ.startswith("image/"):
            raise RuntimeError(f"Der Luftbild-Dienst lieferte kein Bild ({typ}): "
                               f"{daten[:200].decode('utf-8', 'replace')}")
        bild = cv2.imdecode(np.frombuffer(daten, np.uint8), cv2.IMREAD_COLOR)
        if bild is None:
            raise RuntimeError("Das Luftbild ließ sich nicht dekodieren.")
        if float(bild.std()) < 2.0:
            raise RuntimeError("Für diesen Ort liefert Geobasis NRW kein Luftbild "
                               "(der Dienst deckt nur Nordrhein-Westfalen ab).")
        tmp = pfad + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(daten)
        os.replace(tmp, pfad)
        write_json_atomic(pfad + ".json", {
            "dienst": WMS_DOP, "ebene": WMS_EBENE, "epsg": EPSG_BILD,
            "bbox": [e0, n0, e1, n1], "aufloesung_m": res, "quelle": QUELLE,
            "abgerufen": datetime.now().isoformat(timespec="seconds")})
    bild = cv2.imread(pfad, cv2.IMREAD_COLOR)
    if bild is None:
        raise RuntimeError(f"Luftbild im Cache unlesbar: {pfad}")
    return bild, pfad


def ecken_welt(bbox: tuple, lage: LuftbildLage, ebene: dict,
               unter_boden: float = _BILD_UNTER_BODEN_M) -> np.ndarray:
    """Bildecken im Weltsystem: (3,3) [unten links, unten rechts, oben links].

    Unten = Süden des UTM-Gitters. UTM -> ENU ist auf wenigen Kilometern
    affin (Meridiankonvergenz und Maßstab), drei Ecken legen das Bild fest;
    die vierte liegt dann bei unten rechts + oben links − unten links.
    """
    e0, n0, e1, n1 = bbox
    enu = utm_nach_enu([e0, e1, e0], [n0, n0, n1], lage.origin_llh)
    xy = lage.enu_nach_welt_xy(enu)
    z = _boden_z(ebene, xy) - unter_boden
    return np.column_stack([xy, z])


# ------------------------------------------------------------ alles zusammen

@dataclass
class Luftbild:
    bild: np.ndarray               # BGR uint8 (H,W,3), Zeile 0 = Norden
    ecken: np.ndarray              # (3,3) Welt: unten links, unten rechts, oben links
    lage: LuftbildLage
    boden: dict                    # s. bodenebene
    bbox_utm: tuple                # (e0, n0, e1, n1) EPSG:25832
    res_m: float
    datei: str
    quelle: str = QUELLE

    def bericht(self) -> list[str]:
        h, w = self.bild.shape[:2]
        e0, n0, e1, n1 = self.bbox_utm
        z = self.lage.bericht()
        z.append(f"  Bild {w}×{h} px, {self.res_m:.2f} m/px, UTM 32N "
                 f"E {e0:.0f}–{e1:.0f}, N {n0:.0f}–{n1:.0f} "
                 f"({(e1 - e0):.0f} × {(n1 - n0):.0f} m); {self.quelle}.")
        z.append(f"  Boden: Ebene aus {self.boden['n_zellen']} Zellen, Neigung "
                 f"{self.boden['neigung_grad']:.2f}°, Streuung {self.boden['rms_m']:.2f} m.")
        return z


def _an_karte(lage: LuftbildLage, rec, fixes, welt, cache_dir, bezug, progress_cb,
             cancel) -> None:
    """Feinausrichtung an ALKIS/nDOM; ändert ``lage`` nur, wenn sie eindeutig ist."""
    from core import karte as karte_mod   # karte braucht die Koordinaten dieses Moduls

    melde(progress_cb, 0.2, "An den Karten ausrichten (ALKIS, nDOM) …")
    try:
        enu = lage.welt_nach_enu(_wolke_probe(welt, 1_500_000, seed=4))
        bahn = lage.welt_nach_enu(rec.path_positions())
        eb = bodenebene(enu)
        boden = float(np.median(_boden_z(eb, bahn[:, :2])))
        erg = karte_mod.ausrichten(
            enu, bahn, boden, lage.origin_llh, cache_dir, cancel=cancel,
            progress_cb=lambda f, m: melde(progress_cb, 0.2 + 0.5 * f, m))
    except Exception as exc:  # noqa: BLE001 — Karten sind eine Zugabe
        if isinstance(exc, RuntimeError) and str(exc) == "Abgebrochen":
            raise
        lage.hinweise.append(f"Kartenausrichtung übersprungen: {exc}")
        return
    erg.pruefe(lage.sigma_gier_grad)
    lage.karte = erg
    if erg.gilt:
        lage.T_enu_world = erg.matrix() @ lage.T_enu_world
        lage.gier_grad += erg.dpsi_deg
        nachpruefen(lage, rec, fixes, bezug)
        # was nur für die GPS-Lage galt
        lage.hinweise = [h for h in lage.hinweise
                         if not h.startswith(("keiner der drei Fixe", "die Drehung ist",
                                              "die übrigen Fixe stützen"))]


def _wolke_probe(welt: np.ndarray, n: int = 200_000, seed: int = 0) -> np.ndarray:
    welt = np.asarray(welt)
    if len(welt) > n:
        welt = welt[np.sort(np.random.default_rng(seed).choice(len(welt), n, replace=False))]
    return np.asarray(welt, dtype=np.float64)


def berechne(rec, fixes: Sequence, welt: np.ndarray, cache_dir: str,
             progress_cb=None, cancel=None, bezug: str | None = None,
             karte: bool = True) -> Luftbild:
    """Luftbild ausrichten, holen und ins Weltsystem legen (s. Modulkopf).

    ``welt``: Punkte der Karte (N,3, LIO-Welt), ``cache_dir``: Ordner für
    Luftbild, Karten und Ausrichtung im Projekt. ``karte=False`` lässt die
    Feinausrichtung an ALKIS/nDOM aus (Selbsttest ohne Netz).
    """
    if not fixes:
        raise RuntimeError("Keine GPS-Fixe im Bag — kein Luftbild möglich.")
    melde(progress_cb, 0.05, "Wolke abtasten …")
    probe = _wolke_probe(welt)
    pruefe_abbruch(cancel)
    melde(progress_cb, 0.15, "Die drei besten GPS-Fixe wählen …")
    lage = ausrichten(rec, fixes, probe[:, :2], bezug)
    lat, lon = lage.origin_llh[0], lage.origin_llh[1]
    if not (_NRW_LON[0] <= lon <= _NRW_LON[1] and _NRW_LAT[0] <= lat <= _NRW_LAT[1]):
        raise RuntimeError(f"Luftbilder gibt es nur für Nordrhein-Westfalen (Geobasis "
                           f"NRW); der Flug liegt bei {lat:.4f}° N, {lon:.4f}° O.")
    pruefe_abbruch(cancel)
    if karte:
        _an_karte(lage, rec, fixes, welt, cache_dir, bezug, progress_cb, cancel)
    pruefe_abbruch(cancel)
    melde(progress_cb, 0.72, "Boden der Wolke bestimmen …")
    ebene = bodenebene(probe)
    pruefe_abbruch(cancel)
    bbox, res = bild_bereich(lage, probe[:, :2])
    w = int(round((bbox[2] - bbox[0]) / res))
    h = int(round((bbox[3] - bbox[1]) / res))
    melde(progress_cb, 0.75, f"Luftbild laden ({w}×{h} px, {res:.2f} m/px) …")
    bild, datei = hole_dop(bbox, res, cache_dir, cancel)
    melde(progress_cb, 0.9, "Luftbild in die Karte legen …")
    ecken = ecken_welt(bbox, lage, ebene)
    erg = Luftbild(bild=bild, ecken=ecken, lage=lage, boden=ebene, bbox_utm=bbox,
                   res_m=res, datei=datei)
    write_json_atomic(os.path.join(cache_dir, "ausrichtung.json"), {
        "T_enu_world": lage.T_enu_world.tolist(), "origin_llh_etrs89": list(lage.origin_llh),
        "gps_bezug": lage.bezug, "gier_grad": lage.gier_grad,
        "sigma_gier_grad": lage.sigma_gier_grad, "sigma_lage_m": lage.sigma_lage_m,
        "fixe": [{"index": f.index, "stamp": f.stamp, "t_flug_s": f.t_flug_s,
                  "art": f.art, "sigma_m": f.sigma_m,
                  "tempo_ms": f.tempo_ms, "lio": f.lio.tolist(), "rest_m": f.rest_m}
                 for f in lage.fixe],
        "kontrolle_median_m": lage.kontrolle_median_m,
        "gier_alle_grad": lage.gier_alle_grad, "versatz_alle_m": lage.versatz_alle_m,
        "karte": None if lage.karte is None else {
            "dpsi_grad": lage.karte.dpsi_deg, "t_en": [float(v) for v in lage.karte.t_en],
            "pivot": [float(v) for v in lage.karte.pivot], "score": lage.karte.score,
            "anteil_wand": lage.karte.anteil_wand, "gilt": lage.karte.gilt,
            "grund": lage.karte.grund},
        "boden": ebene, "bbox_utm": list(bbox), "aufloesung_m": res,
        "bild": os.path.basename(datei), "ecken_welt": ecken.tolist()})
    melde(progress_cb, 1.0, "Luftbild ausgerichtet")
    return erg


# --------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile
    from types import SimpleNamespace

    EVID = ("/tmp/super360_modtests/"
            "luftbild")
    os.makedirs(EVID, exist_ok=True)
    zeilen: list[str] = []

    def log(*a):
        z = " ".join(str(x) for x in a)
        print(z)
        zeilen.append(z)

    rng = np.random.default_rng(7)

    class StubRec:
        """Duck-typed Recording: Posen nur mit Position."""

        def __init__(self, stamps, pos):
            self.stamps, self.pos = stamps, pos

        def interpolate_pose(self, t):
            if t < self.stamps[0] - 0.15 or t > self.stamps[-1] + 0.15:
                return None
            T = np.eye(4)
            T[:3, 3] = [np.interp(t, self.stamps, self.pos[:, k]) for k in range(3)]
            return T

    # Flug: Rechteck 120 m × 80 m in 30 m Höhe, 300 s, Start am Boden
    t0 = 1797249750.0
    S = 3000
    st = t0 + np.linspace(0.0, 300.0, S)
    u = np.linspace(0.0, 1.0, S)
    ecken_r = np.array([[0, 0], [120, 0], [120, 80], [0, 80], [0, 0]], dtype=float)
    seg = np.minimum((u * 4).astype(int), 3)
    f = u * 4 - seg
    xy = ecken_r[seg] * (1 - f)[:, None] + ecken_r[seg + 1] * f[:, None]
    pos = np.column_stack([xy, np.full(S, 30.0)])
    rec = StubRec(st, pos)

    gier_w = math.radians(37.0)
    t_w = np.array([12.0, -5.0])
    origin_w = (51.5738, 7.0275, 96.0)            # ETRS89, Gelsenkirchen

    def wahr_enu(p):
        c, s = math.cos(gier_w), math.sin(gier_w)
        q = np.atleast_2d(p)[:, :2] @ np.array([[c, -s], [s, c]]).T + t_w
        return np.column_stack([q, np.atleast_2d(p)[:, 2] + 50.0])

    def fix_bei(t, sigma, ft, rausch):
        p = rec.interpolate_pose(t)[:3, 3]
        q = wahr_enu(p)[0] + np.r_[rng.normal(0, rausch, 2), 0.0]
        llh_e = georef.enu_to_llh(q, origin_w)[0]           # ETRS89
        if ft >= 4:          # mit SAPOS-Korrekturen: der Empfänger liefert ETRS89
            la, lo, hh = llh_e
        else:                # ohne: ITRF der Messepoche, das Modul rechnet zurück
            lo, la, hh, _ = _itrf_etrs().transform(llh_e[1], llh_e[0], llh_e[2],
                                                   epoche(t), direction="INVERSE")
        return SimpleNamespace(stamp=float(t), lat=float(la), lon=float(lo), alt=float(hh),
                               status=0, service=1, cov_east_m=sigma, cov_north_m=sigma,
                               cov_up_m=2 * sigma, cov_type=2, fix_type=ft,
                               eph_cm=int(sigma * 100), epv_cm=None, satellites=20)

    # ---------- 1: drei RTK-Fixe an weit getrennten Stellen unter vielen ungenauen
    log("=== 1: RTK-Fixe werden gewählt, Gier und Lage exakt ===")
    fixes = [fix_bei(t, 3.0, 3, 3.0) for t in t0 + np.arange(0.3, 300.0, 1.0)]
    rtk_t = [t0 + 2.0, t0 + 75.0, t0 + 150.0, t0 + 151.0]   # die beiden letzten dicht
    rtk = [fix_bei(t, 0.014, 6, 0.01) for t in rtk_t]
    fixes += rtk
    fixes += [SimpleNamespace(stamp=t0 + 50, lat=0.0, lon=0.0, alt=0.0, status=-1,
                              service=0, cov_east_m=1e9, cov_north_m=1e9, cov_up_m=1e9,
                              cov_type=0, fix_type=0, eph_cm=9999, epv_cm=None,
                              satellites=0)]
    fixes.sort(key=lambda x: x.stamp)
    lage = ausrichten(rec, fixes, pos[:, :2])
    for z in lage.bericht():
        log(z)
    gew = sorted(f.stamp - t0 for f in lage.fixe)
    assert all(f.art == "RTK Fixed" for f in lage.fixe), [f.art for f in lage.fixe]
    assert len({round(g) for g in gew} & {150, 151}) == 1, f"dichtes Paar gewählt: {gew}"
    g = math.radians(lage.gier_grad)
    assert abs(math.degrees(g - gier_w)) < 0.05, lage.gier_grad
    # Lage prüfen: Weltpunkt -> ENU des Moduls -> ETRS89 gegen die Wahrheit
    probe = np.array([[0.0, 0.0, 0.0], [120.0, 80.0, 0.0], [60.0, -40.0, 0.0]])
    llh_m = georef.enu_to_llh(lage.welt_nach_enu(probe), lage.origin_llh)
    llh_t = georef.enu_to_llh(wahr_enu(probe), origin_w)
    d = georef.llh_to_enu(llh_m[:, 0], llh_m[:, 1], llh_m[:, 2], origin_w) \
        - georef.llh_to_enu(llh_t[:, 0], llh_t[:, 1], llh_t[:, 2], origin_w)
    fehler = float(np.max(np.linalg.norm(d[:, :2], axis=1)))
    log(f"Gierfehler {lage.gier_grad - 37.0:+.4f}°, Lagefehler max {fehler * 100:.1f} cm")
    assert fehler < 0.05, fehler
    assert max(f.rest_m for f in lage.fixe) < 0.05
    assert lage.kontrolle_median_m is not None and 2.0 < lage.kontrolle_median_m < 6.0
    assert not lage.hinweise, lage.hinweise
    assert lage.bezug == "ETRS89", lage.bezug
    # Bezug je Fix zählt: alles als ITRF gerechnet, lägen die RTK-Fixe 0,9 m daneben
    lage_i = ausrichten(rec, fixes, pos[:, :2], bezug="ITRF2014")
    llh_i = georef.enu_to_llh(lage_i.welt_nach_enu(probe), lage_i.origin_llh)
    d_i = georef.llh_to_enu(llh_i[:, 0], llh_i[:, 1], llh_i[:, 2], origin_w) \
        - georef.llh_to_enu(llh_t[:, 0], llh_t[:, 1], llh_t[:, 2], origin_w)
    fehler_i = float(np.median(np.linalg.norm(d_i[:, :2], axis=1)))
    log(f"alle als ITRF gerechnet: Lagefehler {fehler_i:.2f} m (je Fix: {fehler * 100:.1f} cm)")
    assert 0.8 < fehler_i < 1.0, fehler_i

    # ---------- 1b: ein falscher „RTK-Fix“ (σ 2 cm, 8 m daneben) wird nicht gewählt
    log("=== 1b: falscher RTK-Fix ===")
    falsch = fix_bei(t0 + 230.0, 0.02, 6, 0.0)
    q_f = georef.llh_to_enu(np.r_[falsch.lat], np.r_[falsch.lon], np.r_[falsch.alt],
                            origin_w)[0] + np.array([6.0, -5.3, 0.0])
    falsch.lat, falsch.lon, falsch.alt = georef.enu_to_llh(q_f, origin_w)[0]
    lage_f = ausrichten(rec, sorted(fixes + [falsch], key=lambda x: x.stamp), pos[:, :2])
    gew_f = sorted(round(f.stamp - t0) for f in lage_f.fixe)
    log(f"gewählt bei {gew_f} s, Gierfehler {lage_f.gier_grad - 37.0:+.4f}°")
    assert 230 not in gew_f, gew_f
    assert abs(lage_f.gier_grad - 37.0) < 0.05

    # ---------- 2: nur GPS, alle Fixe auf engem Raum -> Hinweis auf unsichere Drehung
    log("=== 2: Fixe dicht beieinander ===")
    eng = [fix_bei(t, 3.0, 3, 3.0) for t in t0 + np.arange(0.3, 3.0, 0.2)]
    lage2 = ausrichten(rec, eng, pos[:, :2])
    for z in lage2.bericht():
        log(z)
    assert lage2.sigma_gier_grad > 5.0 and any("Drehung ist unsicher" in h
                                                for h in lage2.hinweise)
    assert any("keiner der drei Fixe ist RTK" in h for h in lage2.hinweise)
    try:
        ausrichten(rec, eng[:2], pos[:, :2])
        raise AssertionError("zwei Fixe dürfen nicht reichen")
    except RuntimeError as exc:
        assert "Zu wenige brauchbare GPS-Fixe" in str(exc)

    # ---------- 3: Bodenebene unter Dächern und Bäumen
    log("=== 3: Bodenebene ===")
    n = 300_000
    B = rng.uniform([-50, -50], [200, 150], size=(n, 2))
    zb = 0.02 * B[:, 0] - 0.01 * B[:, 1] + 1.0 + rng.normal(0, 0.03, n)
    dach = (B[:, 0] > 20) & (B[:, 0] < 60) & (B[:, 1] > 10) & (B[:, 1] < 50)
    zb[dach] += 12.0                                 # Gebäude ohne Boden darunter
    baum = rng.random(n) < 0.15
    zb[baum] += rng.uniform(0.5, 15.0, baum.sum())   # Vegetation über Boden
    ebene = bodenebene(np.column_stack([B, zb]))
    log(f"Ebene a={ebene['a']:.4f} b={ebene['b']:.4f} c={ebene['c']:.3f}, "
        f"Neigung {ebene['neigung_grad']:.3f}°, {ebene['n_zellen']} Zellen, "
        f"Streuung {ebene['rms_m']:.3f} m")
    assert abs(ebene["a"] - 0.02) < 0.002 and abs(ebene["b"] + 0.01) < 0.002
    assert abs(ebene["c"] - 1.0) < 0.15

    # ---------- 4: Bildecken: Pixel -> Welt über die Ecken = Pixel -> UTM -> Welt
    log("=== 4: Ecken und Textur-Konvention ===")
    bbox, res = bild_bereich(lage, pos[:, :2])
    e0, n0, e1, n1 = bbox
    W, H = int(round((e1 - e0) / res)), int(round((n1 - n0) / res))
    E = ecken_welt(bbox, lage, ebene, unter_boden=0.0)
    vierte_affin = E[1] + E[2] - E[0]
    vierte = np.r_[lage.enu_nach_welt_xy(utm_nach_enu([e1], [n1], lage.origin_llh))[0],
                   0.0]
    d4 = float(np.linalg.norm((vierte_affin - vierte)[:2]))
    log(f"Bild {W}×{H} px, {res:.2f} m/px; vierte Ecke affin vs. direkt: {d4 * 1000:.2f} mm")
    assert d4 < 0.01
    spalte = rng.uniform(0, W, 50)
    zeile = rng.uniform(0, H, 50)
    s_, t_ = spalte / W, 1.0 - zeile / H        # VTK: t=0 unten, Bildzeile 0 oben
    ueber_ecken = E[0] + s_[:, None] * (E[1] - E[0]) + t_[:, None] * (E[2] - E[0])
    direkt = lage.enu_nach_welt_xy(utm_nach_enu(e0 + spalte * res, n1 - zeile * res,
                                                lage.origin_llh))
    dp = float(np.max(np.linalg.norm(ueber_ecken[:, :2] - direkt, axis=1)))
    log(f"Pixel -> Welt über die Ecken vs. direkt: max {dp * 1000:.2f} mm")
    assert dp < 0.01
    assert np.allclose(ueber_ecken[:, 2], _boden_z(ebene, ueber_ecken[:, :2]), atol=1e-6)

    # ---------- 5: Datum ITRF2014 -> ETRS89 in Gelsenkirchen Ende 2026
    log("=== 5: Datumsübergang ===")
    assert [fix_bezug(SimpleNamespace(fix_type=ft)) for ft in (None, 1, 3, 4, 5, 6)] \
        == ["ITRF2014"] * 3 + ["ETRS89"] * 3
    assert fix_bezug(SimpleNamespace(fix_type=3, bezug="ETRS89")) == "ETRS89"
    gem = nach_etrs89([51.5738, 51.5738], [7.0275, 7.0275], [96.0, 96.0], t0,
                      np.array(["ITRF2014", "ETRS89"], dtype=object))
    assert np.allclose(gem[1], [51.5738, 7.0275, 96.0]) and not np.allclose(gem[0], gem[1])
    a = nach_etrs89(51.5738, 7.0275, 96.0, t0)[0]
    dv = georef.llh_to_enu(np.r_[a[0]], np.r_[a[1]], np.r_[a[2]], (51.5738, 7.0275, 96.0))[0]
    az = math.degrees(math.atan2(dv[0], dv[1])) % 360
    log(f"ITRF2014 -> ETRS89 {epoche(t0):.2f}: {np.hypot(dv[0], dv[1]):.3f} m nach {az:.0f}°")
    assert 0.8 < np.hypot(dv[0], dv[1]) < 1.0 and 200 < az < 250
    b = nach_etrs89(51.5738, 7.0275, 96.0, t0, bezug="ETRS89")[0]
    assert np.allclose(b, [51.5738, 7.0275, 96.0])

    # ---------- 6: berechne ganz, offline aus einem vorbereiteten Cache
    log("=== 6: berechne mit Bild aus dem Cache ===")
    with tempfile.TemporaryDirectory(dir=EVID) as cache:
        welt = np.column_stack([B[:, 0] * 0.6, B[:, 1] * 0.6 - 10, zb])
        bb, rr = bild_bereich(ausrichten(rec, fixes, welt[:, :2]), welt[:, :2])
        w_, h_ = int(round((bb[2] - bb[0]) / rr)), int(round((bb[3] - bb[1]) / rr))
        kunst = np.zeros((h_, w_, 3), np.uint8)
        kunst[: h_ // 2] = (0, 0, 255)                 # Norden rot (BGR)
        name = f"dop_{bb[0]:.0f}_{bb[1]:.0f}_{bb[2]:.0f}_{bb[3]:.0f}_{rr:.2f}.jpg"
        cv2.imwrite(os.path.join(cache, name), kunst)
        erg = berechne(rec, fixes, welt, cache, karte=False)
        for z in erg.bericht():
            log(z)
        assert erg.bild.shape == (h_, w_, 3) and erg.datei.endswith(name)
        assert erg.bild[5, 5, 2] > 200 and erg.bild[-5, 5, 2] < 50, "Norden oben"
        with open(os.path.join(cache, "ausrichtung.json"), encoding="utf-8") as fh:
            aj = json.load(fh)
        assert len(aj["fixe"]) == 3 and aj["bild"] == name

    # ---------- 7: außerhalb von NRW kein Abruf
    log("=== 7: außerhalb NRW ===")
    origin_w = (48.137, 11.575, 560.0)                 # München
    fern = [fix_bei(t, 0.02, 6, 0.01) for t in t0 + np.arange(1.0, 300.0, 10.0)]
    try:
        berechne(rec, fern, pos, os.path.join(EVID, "nie"), karte=False)
        raise AssertionError("München darf kein NRW-Luftbild laden")
    except RuntimeError as exc:
        assert "Nordrhein-Westfalen" in str(exc), exc
        log(f"Meldung: {exc}")
    assert not os.path.exists(os.path.join(EVID, "nie"))

    log("\nALLE LUFTBILD-SELBSTTESTS BESTANDEN")
    with open(os.path.join(EVID, "metrics.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(zeilen) + "\n")
