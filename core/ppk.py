"""Nachträgliche RTK-Auswertung (PPK) der u-blox-Rohdaten eines Bags gegen SAPOS.

Qt-frei. Ablauf (:func:`rechne`):

1. Den rohen UBX-Strom des F9P aus dem Bag (``BagReader.read_ubx``) mit
   RTKLIB ``convbin`` nach RINEX wandeln (Beobachtungen + Bahndaten).
2. Die nächste SAPOS-Referenzstation zum Flug wählen und ihre Tagesdaten aus
   dem offenen Archiv holen (core.sapos, 15 s, ETRS89/DREF91).
3. Mit RTKLIB ``rnx2rtkp`` kinematisch rechnen (:data:`KONFIG`, vorwärts und
   rückwärts, Basis an der Sitelog-Koordinate mit ARP-Höhe).
4. Jede Epoche über die GPS-Wochenzeit (``GpsFix.itow_ms``) ihrem Fix zuordnen:
   Q1 → RTK Fixed (6), Q2 → RTK Float (5), Q4 → DGPS (4); Einzellösungen (Q5)
   bleiben beim Original. Nachgerechnete Fixe stehen in ETRS89 (``bezug``).
5. **Ehrliche Unsicherheit:** RTKLIB gibt bei schlechtem Empfang Float-σ von
   0,3 m an, während die Lösung Meter daneben liegt (Bag 2026-12-14: Rest
   gegen die LiDAR-Bahn 3–4 m). :func:`lio_pruefung` richtet die
   nachgerechneten Positionen robust an der LiDAR-Bahn aus und setzt je Epoche
   σ auf mindestens den typischen Rest der Nachbarepochen (±10 s). Was mit der
   Bahn nicht zusammenpasst, zählt so in Georeferenz und Luftbild weniger.

RTKLIB: rtklibexplorer demo5 (b34k), gebaut in ``~/rtklib-b34k/bin`` (s. README);
:func:`werkzeuge` sucht dort, in ``$SUPER360_RTKLIB`` und im PATH.

Ergebnis und Arbeitsdateien liegen im Projekt unter ``ppk/``; :func:`laden`
wendet ein gespeichertes Ergebnis beim nächsten Öffnen wieder an.
"""
from __future__ import annotations

import copy
import json
import math
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Sequence

import numpy as np

from core import georef, sapos
from core.gemeinsam import melde, pruefe_abbruch, write_json_atomic
from core.luftbild import starr_2d

#: rnx2rtkp-Einstellungen (geprüft am Bag 2026-12-14; GLONASS ohne Mehrdeutigkeit,
#: weil Empfänger verschiedener Hersteller verschiedene Kanalversätze haben)
KONFIG = {
    "pos1-posmode": "kinematic",
    "pos1-frequency": "l1+l2",
    "pos1-soltype": "combined",
    "pos1-elmask": "15",
    "pos1-dynamics": "on",
    "pos1-tidecorr": "off",
    "pos1-ionoopt": "brdc",
    "pos1-tropopt": "saas",
    "pos1-sateph": "brdc",
    "pos1-navsys": "45",            # GPS + GLONASS + Galileo + BeiDou
    "pos2-armode": "fix-and-hold",
    "pos2-gloarmode": "off",
    "pos2-bdsarmode": "on",
    "pos2-arthres": "3",
    "pos2-arlockcnt": "0",
    "pos2-arelmask": "15",
    "pos2-minfixsats": "4",
    "pos2-elmaskhold": "15",
    "misc-timeinterp": "on",        # Basis im 15-s-Takt auf die Rover-Epochen
    "out-solformat": "llh",
    "out-timesys": "gpst",
    "out-timeform": "tow",
    "out-height": "ellipsoidal",
}
#: RTKLIB-Qualität -> fix_type wie GPSRAW; Q5 (Einzellösung) wird nicht übernommen
Q_FIX_TYPE = {1: 6, 2: 5, 3: 4, 4: 4}
Q_TEXT = {1: "Fixed", 2: "Float", 3: "SBAS", 4: "DGPS", 5: "Einzel"}
_FENSTER_S = 10.0             # Nachbarepochen für die Prüfung an der LiDAR-Bahn
_RAYLEIGH_MEDIAN = 1.1774     # Median von |2D-Normal| in Einheiten von σ


def werkzeuge() -> tuple[str, str] | None:
    """(convbin, rnx2rtkp) oder None, wenn RTKLIB fehlt."""
    orte = [os.environ.get("SUPER360_RTKLIB", ""),
            os.path.join(os.path.expanduser("~"), "rtklib-b34k", "bin")]
    for ort in orte:
        if ort:
            a, b = os.path.join(ort, "convbin"), os.path.join(ort, "rnx2rtkp")
            if os.access(a, os.X_OK) and os.access(b, os.X_OK):
                return a, b
    a, b = shutil.which("convbin"), shutil.which("rnx2rtkp")
    return (a, b) if a and b else None


# ------------------------------------------------------------ Dateien

def schreibe_konfig(pfad: str, basis_xyz, arp=(0.0, 0.0, 0.0), extra: dict | None = None
                    ) -> None:
    werte = dict(KONFIG)
    werte.update({"ant2-postype": "xyz", "ant2-pos1": f"{basis_xyz[0]:.4f}",
                  "ant2-pos2": f"{basis_xyz[1]:.4f}", "ant2-pos3": f"{basis_xyz[2]:.4f}",
                  "ant2-antdelu": f"{arp[0]:.4f}", "ant2-antdeln": f"{arp[1]:.4f}",
                  "ant2-antdele": f"{arp[2]:.4f}"})
    werte.update(extra or {})
    with open(pfad, "w", encoding="ascii") as fh:
        for k, v in werte.items():
            fh.write(f"{k:19s}={v}\n")


def lies_pos(pfad: str) -> dict[int, dict]:
    """RTKLIB-.pos (GPST, Wochenzeit) -> {itow_ms: {lat, lon, h, q, ns, sdn, sde, sdu}}."""
    out: dict[int, dict] = {}
    with open(pfad, encoding="ascii", errors="replace") as fh:
        for z in fh:
            if z.startswith("%") or not z.strip():
                continue
            t = z.split()
            if len(t) < 10:
                continue
            out[int(round(float(t[1]) * 1000.0))] = {
                "woche": int(t[0]), "lat": float(t[2]), "lon": float(t[3]),
                "h": float(t[4]), "q": int(t[5]), "ns": int(t[6]),
                "sdn": float(t[7]), "sde": float(t[8]), "sdu": float(t[9])}
    return out


def obs_zeitraum(pfad: str) -> tuple[float, float]:
    """TIME OF FIRST/LAST OBS einer RINEX-Datei als Unix-Zeit (GPS ≈ UTC + 18 s)."""
    werte = {}
    with open(pfad, encoding="ascii", errors="replace") as fh:
        for z in fh:
            for marke in ("TIME OF FIRST OBS", "TIME OF LAST OBS"):
                if marke in z[60:]:
                    j, mo, d, h, mi = (int(x) for x in z[:30].split()[:5])
                    s = float(z[30:43])
                    werte[marke] = datetime(j, mo, d, h, mi, tzinfo=timezone.utc
                                            ).timestamp() + s - 18.0
            if "END OF HEADER" in z[60:]:
                break
    if len(werte) < 2:
        raise RuntimeError("convbin lieferte keine Beobachtungen (RXM-RAWX fehlt im "
                           "UBX-Strom?).")
    return werte["TIME OF FIRST OBS"], werte["TIME OF LAST OBS"]


def cn0_median(pfad: str, signal: str = "S1C", system: str = "G") -> float | None:
    """Median der Signalstärke (dB-Hz) eines Signals in einer RINEX-3-Datei."""
    werte, typen, kopf = [], [], True
    with open(pfad, encoding="ascii", errors="replace") as fh:
        for z in fh:
            if kopf:
                if z.startswith(system) and "SYS / # / OBS TYPES" in z[60:]:
                    typen = z[7:58].split()
                if "END OF HEADER" in z[60:]:
                    kopf = False
                continue
            if signal not in typen or not z.startswith(system):
                continue
            i = typen.index(signal)
            f = z[3 + 16 * i: 3 + 16 * i + 14]
            if f.strip():
                werte.append(float(f))
    return float(np.median(werte)) if werte else None


def _laufen(befehl: list, cwd: str, cancel) -> None:
    pruefe_abbruch(cancel)
    r = subprocess.run(befehl, cwd=cwd, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"{os.path.basename(befehl[0])} fehlgeschlagen "
                           f"(Exit {r.returncode}): "
                           f"{r.stderr.decode('ascii', 'replace')[-300:]}")


# ------------------------------------------------------------ Prüfung an der Bahn

def lio_pruefung(rec, stamps: np.ndarray, enu: np.ndarray, sigma_rtk: np.ndarray,
                 fenster_s: float = _FENSTER_S) -> dict:
    """Nachgerechnete Positionen gegen die LiDAR-Bahn halten.

    Robuste 2D-Ausrichtung (Gier + Ost/Nord, Cauchy-Gewichte) aller Epochen an
    die Bahn, dann je Epoche σ = max(σ von RTKLIB, Median des Rests der
    Epochen im Fenster ±fenster_s / 1,1774). Liefert {sigma, rest, mit_bahn,
    rest_median}; ohne Pose zur Zeit einer Epoche bleibt ihre σ und mit_bahn False.
    """
    n = len(stamps)
    lio = np.full((n, 3), np.nan)
    for i, t in enumerate(stamps):
        T = rec.interpolate_pose(float(t))
        if T is not None:
            lio[i] = np.asarray(T)[:3, 3]
    ok = np.isfinite(lio[:, 0])
    sigma = np.asarray(sigma_rtk, dtype=np.float64).copy()
    rest = np.full(n, np.nan)
    if ok.sum() < 5:
        return {"sigma": sigma, "rest": rest, "mit_bahn": ok, "rest_median": None}
    p, q = lio[ok, :2], np.asarray(enu)[ok, :2]
    w = np.ones(len(p))
    for _ in range(15):
        g, t = starr_2d(p, q, w)
        c, s = math.cos(g), math.sin(g)
        r = np.linalg.norm(p @ np.array([[c, -s], [s, c]]).T + t - q, axis=1)
        skala = max(1.4826 * float(np.median(r)), 0.02)
        w = 1.0 / (1.0 + (r / (2.0 * skala)) ** 2)
    rest[ok] = r
    st = np.asarray(stamps, dtype=np.float64)
    st_ok = st[ok]
    folge = np.argsort(st_ok, kind="stable")       # Fenster über die Zeit
    st_s, r_s = st_ok[folge], r[folge]
    for i in np.flatnonzero(ok):
        lo = np.searchsorted(st_s, st[i] - fenster_s, side="left")
        hi = np.searchsorted(st_s, st[i] + fenster_s, side="right")
        sigma[i] = max(sigma[i], float(np.median(r_s[lo:hi])) / _RAYLEIGH_MEDIAN)
    return {"sigma": sigma, "rest": rest, "mit_bahn": ok,
            "rest_median": float(np.median(r))}


# ------------------------------------------------------------ Fixe

def wende_an(fixes: Sequence, epochen: dict[int, dict]) -> list:
    """Kopien der Fixe mit nachgerechneter Lage, wo es eine Epoche dazu gibt.

    ``epochen``: {itow_ms: {lat, lon, h, q, sigma}}; Fixe ohne passende Epoche
    (oder mit Einzellösung) bleiben unverändert in der Liste.
    """
    out = []
    for f in fixes:
        e = epochen.get(getattr(f, "itow_ms", None))
        if e is None or e["q"] not in Q_FIX_TYPE:
            out.append(f)
            continue
        g = copy.copy(f)
        g.lat, g.lon, g.alt = e["lat"], e["lon"], e["h"]
        g.status = 0
        g.fix_type = Q_FIX_TYPE[e["q"]]
        g.cov_east_m = g.cov_north_m = float(e["sigma"])
        g.cov_up_m = float(e.get("sigma_up", 2.0 * e["sigma"]))
        g.cov_type = 2
        g.eph_cm = int(min(round(e["sigma"] * 100.0), 65534))
        g.bezug = "ETRS89"
        g.ppk_q = int(e["q"])
        out.append(g)
    return out


@dataclass
class PpkErgebnis:
    epochen: dict                     # {itow_ms: {lat, lon, h, q, sigma, sigma_rtk, rest}}
    station: str                      # "ESSEN (2582)"
    abstand_km: float
    anzahl: dict                      # {"Fixed": n, "Float": n, "DGPS": n, "Einzel": n}
    n_fixe: int                       # Fixe im Bag
    n_uebernommen: int
    rest_median_m: float | None       # gegen die LiDAR-Bahn
    sigma_median_m: float | None      # nach der Prüfung
    cn0_l1: float | None              # Signalstärke GPS L1 am Rover (dB-Hz)
    quelle: str = sapos.QUELLE
    hinweise: list = field(default_factory=list)

    def bericht(self) -> list[str]:
        a = self.anzahl
        z = [f"PPK gegen SAPOS {self.station}, {self.abstand_km:.1f} km entfernt (15 s): "
             f"{a.get('Fixed', 0)} Fixed, {a.get('Float', 0)} Float, "
             f"{a.get('DGPS', 0)} DGPS; {self.n_uebernommen} von {self.n_fixe} Fixen "
             "übernommen (ETRS89)."]
        if self.rest_median_m is not None:
            z.append(f"  Gegen die LiDAR-Bahn: Rest im Median {self.rest_median_m:.2f} m, "
                     f"Unsicherheit danach gesetzt (Median σ {self.sigma_median_m:.2f} m).")
        if self.cn0_l1 is not None:
            z.append(f"  Signalstärke GPS L1 am F9P: {self.cn0_l1:.0f} dB-Hz im Median "
                     "(gut: 40–50).")
        z.extend(f"  Hinweis: {h}" for h in self.hinweise)
        return z

    def als_json(self) -> dict:
        return {"station": self.station, "abstand_km": self.abstand_km,
                "anzahl": self.anzahl, "n_fixe": self.n_fixe,
                "n_uebernommen": self.n_uebernommen, "rest_median_m": self.rest_median_m,
                "sigma_median_m": self.sigma_median_m, "cn0_l1": self.cn0_l1,
                "quelle": self.quelle, "hinweise": self.hinweise,
                "epochen": {str(k): v for k, v in self.epochen.items()}}

    @classmethod
    def aus_json(cls, d: dict) -> "PpkErgebnis":
        return cls(epochen={int(k): v for k, v in d["epochen"].items()},
                   station=d["station"], abstand_km=d["abstand_km"], anzahl=d["anzahl"],
                   n_fixe=d["n_fixe"], n_uebernommen=d["n_uebernommen"],
                   rest_median_m=d["rest_median_m"], sigma_median_m=d["sigma_median_m"],
                   cn0_l1=d.get("cn0_l1"), quelle=d.get("quelle", sapos.QUELLE),
                   hinweise=list(d.get("hinweise", [])))


def ergebnis_datei(ppk_dir: str) -> str:
    return os.path.join(ppk_dir, "ppk.json")


def laden(ppk_dir: str) -> PpkErgebnis | None:
    """Gespeichertes Ergebnis des Projekts oder None."""
    try:
        with open(ergebnis_datei(ppk_dir), encoding="utf-8") as fh:
            return PpkErgebnis.aus_json(json.load(fh))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError) as exc:
        raise RuntimeError(f"PPK-Ergebnis im Projekt unlesbar: {exc}") from exc


# ------------------------------------------------------------ alles zusammen

def rechne(bag, fixes: Sequence, rec, ppk_dir: str, sapos_dir: str,
           progress_cb=None, cancel=None) -> PpkErgebnis:
    """PPK eines Bags gegen die nächste SAPOS-Station (s. Modulkopf).

    ``bag``: BagReader/ThreadLocalBag mit ``read_ubx``; ``rec``: Recording
    (für die Prüfung an der LiDAR-Bahn); ``ppk_dir`` Arbeitsordner im
    Projekt, ``sapos_dir`` app-weiter Cache für Stationen und Archivdaten.
    """
    wz = werkzeuge()
    if wz is None:
        raise RuntimeError("RTKLIB fehlt (convbin, rnx2rtkp) — s. README, Abschnitt PPK.")
    convbin, rnx2rtkp = wz
    os.makedirs(ppk_dir, exist_ok=True)
    melde(progress_cb, 0.02, "UBX-Rohdaten aus dem Bag lesen …")
    daten, _enden, _zeiten = bag.read_ubx()
    if not daten:
        raise RuntimeError("Kein UBX-Strom eines u-blox-Empfängers im Bag — PPK braucht "
                           "die Rohdaten des F9P (/gps/f9p/ubx).")
    if not any(getattr(f, "itow_ms", None) is not None for f in fixes):
        raise RuntimeError("Die GPS-Fixe haben keine GPS-Wochenzeit (kein NAV-PVT) — "
                           "PPK lässt sich ihnen nicht zuordnen.")
    with open(os.path.join(ppk_dir, "rover.ubx"), "wb") as fh:
        fh.write(daten)
    melde(progress_cb, 0.08, "UBX nach RINEX wandeln (convbin) …")
    _laufen([convbin, "-r", "ubx", "-v", "3.04", "-od", "-os",
             "-o", "rover.obs", "-n", "rover.nav", "rover.ubx"], ppk_dir, cancel)
    t0, t1 = obs_zeitraum(os.path.join(ppk_dir, "rover.obs"))

    gut = [f for f in fixes if getattr(f, "status", -1) >= 0
           and not (float(f.lat) == 0.0 and float(f.lon) == 0.0)]
    if not gut:
        raise RuntimeError("Kein GPS-Fix mit Position im Bag — Ort für die "
                           "Referenzstation unbekannt.")
    lat = float(np.median([f.lat for f in gut]))
    lon = float(np.median([f.lon for f in gut]))
    melde(progress_cb, 0.12, "SAPOS-Stationen …")
    (station, km), = sapos.naechste(sapos.stationen(sapos_dir), lat, lon, 1)
    if km > 70.0:
        raise RuntimeError(f"Nächste SAPOS-Station {station.name} ist {km:.0f} km entfernt "
                           "— der Flug liegt nicht in NRW.")
    basis_obs, basis_nav = [], []
    tage = sapos.utc_tage(t0, t1)
    for i, tag in enumerate(tage):
        def teil(f, m, i=i):
            melde(progress_cb, 0.15 + 0.45 * (i + f) / len(tage), m)
        o, n = sapos.hole_station_tag(tag, station.kennung,
                                      os.path.join(sapos_dir, "rinex"), teil, cancel)
        basis_obs.append(o)
        basis_nav.append(n)

    melde(progress_cb, 0.65, f"PPK rechnen (rnx2rtkp, Basis {station.name}) …")
    schreibe_konfig(os.path.join(ppk_dir, "ppk.conf"), station.xyz, station.arp)
    _laufen([rnx2rtkp, "-k", "ppk.conf", "-o", "ppk.pos", "rover.obs", *basis_obs,
             *basis_nav, "rover.nav"], ppk_dir, cancel)
    pos = lies_pos(os.path.join(ppk_dir, "ppk.pos"))
    if not pos:
        raise RuntimeError("RTKLIB fand keine Lösung (zu wenige gemeinsame Satelliten "
                           "mit der Referenzstation?).")
    anzahl = {Q_TEXT.get(q, str(q)): sum(1 for e in pos.values() if e["q"] == q)
              for q in sorted({e["q"] for e in pos.values()})}

    melde(progress_cb, 0.85, "An der LiDAR-Bahn prüfen …")
    paare = [(f, pos[f.itow_ms]) for f in fixes
             if getattr(f, "itow_ms", None) in pos and pos[f.itow_ms]["q"] in Q_FIX_TYPE]
    if not paare:
        raise RuntimeError("Keine PPK-Epoche passt zu einem GPS-Fix des Bags.")
    st = np.array([float(f.stamp) for f, _e in paare])
    o = paare[0][1]
    enu = georef.llh_to_enu(np.array([e["lat"] for _f, e in paare]),
                            np.array([e["lon"] for _f, e in paare]),
                            np.array([e["h"] for _f, e in paare]), (o["lat"], o["lon"], o["h"]))
    sig_rtk = np.array([max(e["sdn"], e["sde"], 0.005) for _f, e in paare])
    pr = lio_pruefung(rec, st, enu, sig_rtk) if rec is not None else \
        {"sigma": sig_rtk, "rest": np.full(len(st), np.nan), "rest_median": None}
    epochen = {}
    for (f, e), s, r in zip(paare, pr["sigma"], pr["rest"]):
        epochen[int(f.itow_ms)] = {"lat": e["lat"], "lon": e["lon"], "h": e["h"],
                                   "q": e["q"], "sigma": float(s),
                                   "sigma_up": float(max(e["sdu"], 2.0 * s)),
                                   "sigma_rtk": float(max(e["sdn"], e["sde"])),
                                   "rest": None if not np.isfinite(r) else float(r)}
    hinweise = []
    cn0 = cn0_median(os.path.join(ppk_dir, "rover.obs"))
    if cn0 is not None and cn0 < 35.0:
        hinweise.append(f"schwacher Empfang am F9P ({cn0:.0f} dB-Hz statt 40–50): "
                        "Antenne, Kabel und freie Sicht nach oben prüfen.")
    if pr["rest_median"] is not None and pr["rest_median"] > 1.0:
        hinweise.append("die nachgerechneten Positionen passen nur auf Meter zur "
                        "LiDAR-Bahn — RTKLIBs eigene Genauigkeitsangabe wäre zu "
                        "optimistisch und wurde ersetzt.")
    if rec is None:
        hinweise.append("ohne Karte nicht an der LiDAR-Bahn geprüft — σ von RTKLIB.")
    erg = PpkErgebnis(epochen=epochen, station=f"{station.name} ({station.kennung})",
                      abstand_km=float(km), anzahl=anzahl, n_fixe=len(fixes),
                      n_uebernommen=len(epochen), rest_median_m=pr["rest_median"],
                      sigma_median_m=float(np.median(pr["sigma"])), cn0_l1=cn0,
                      hinweise=hinweise)
    write_json_atomic(ergebnis_datei(ppk_dir), erg.als_json())
    melde(progress_cb, 1.0, "PPK fertig")
    return erg


# --------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile
    from types import SimpleNamespace

    EVID = ("/tmp/super360_modtests/"
            "ppk")
    os.makedirs(EVID, exist_ok=True)
    rng = np.random.default_rng(5)
    wz = werkzeuge()
    print(f"RTKLIB: {wz if wz else 'nicht gefunden (Selbsttest braucht es nicht)'}")

    with tempfile.TemporaryDirectory(dir=EVID) as tmp:
        # ---------- .pos lesen, Konfiguration schreiben
        pos_txt = ("% program   : RNX2RTKP\n"
                   "%  GPST          latitude(deg) longitude(deg)  height(m)   Q  ns   "
                   "sdn(m)   sde(m)   sdu(m)  sdne(m)  sdeu(m)  sdun(m) age(s)  ratio\n"
                   "2449 129768.400   51.573826860    7.028121259   114.9979   1   9   "
                   "0.0118   0.0101   0.0242   0.0 0.0 0.0 -11.60   5.2\n"
                   "2449 129768.600   51.573824992    7.028118019   115.4336   2   8   "
                   "0.3010   0.2352   0.4718   0.0 0.0 0.0 -11.40   1.1\n"
                   "2449 129768.800   51.573824131    7.028116073   115.7803   5   8   "
                   "1.3016   1.2359   2.4704   0.0 0.0 0.0  0.00   0.0\n")
        with open(os.path.join(tmp, "t.pos"), "w") as fh:
            fh.write(pos_txt)
        pos = lies_pos(os.path.join(tmp, "t.pos"))
        assert sorted(pos) == [129768400, 129768600, 129768800], sorted(pos)
        assert pos[129768400]["q"] == 1 and abs(pos[129768600]["sdn"] - 0.301) < 1e-9
        schreibe_konfig(os.path.join(tmp, "k.conf"), (3952576.683, 486441.335, 4965656.152),
                        (0.059, 0.0, 0.0))
        konf = open(os.path.join(tmp, "k.conf")).read()
        assert "ant2-pos1          =3952576.6830" in konf and "ant2-antdelu       =0.0590" in konf
        assert "pos2-gloarmode     =off" in konf and "misc-timeinterp    =on" in konf

        # ---------- RINEX-Kopf: Zeitraum (GPS -> Unix) und Signalstärke
        kopf = ("     3.04           OBSERVATION DATA    M                   RINEX VERSION / TYPE\n"
                "G    8 C1C L1C D1C S1C C2X L2X D2X S2X                      SYS / # / OBS TYPES\n"
                "  2026    12    14    12    02   48.4050000     GPS         TIME OF FIRST OBS\n"
                "  2026    12    14    12    08   25.8050000     GPS         TIME OF LAST OBS\n"
                "                                                            END OF HEADER\n"
                "> 2026 12 14 12 02 48.4050000  0  2\n")
        zeile = lambda s: ("G05  20000000.000   105000000.000          10.000"  # noqa: E731
                           f"{s:16.3f}")
        with open(os.path.join(tmp, "r.obs"), "w") as fh:
            fh.write(kopf + zeile(27.0) + "\n" + zeile(29.0) + "\n")
        a, b = obs_zeitraum(os.path.join(tmp, "r.obs"))
        soll = datetime(2026, 12, 14, 12, 2, 48, 405000, tzinfo=timezone.utc).timestamp() - 18
        assert abs(a - soll) < 1e-6 and abs(b - a - 337.4) < 1e-6, (a, b)
        assert cn0_median(os.path.join(tmp, "r.obs")) == 28.0

        # ---------- Prüfung an der LiDAR-Bahn: gute Strecke behält kleine σ,
        # schlechte bekommt ihren echten Fehler
        class StubRec:
            def __init__(self, st, p):
                self.st, self.p = st, p

            def interpolate_pose(self, t):
                if t < self.st[0] or t > self.st[-1]:
                    return None
                T = np.eye(4)
                T[:3, 3] = [np.interp(t, self.st, self.p[:, k]) for k in range(3)]
                return T

        st = 1000.0 + np.arange(0.0, 200.0, 0.2)
        bahn = np.column_stack([np.linspace(0, 150, len(st)), 20 * np.sin(st / 30.0),
                                np.zeros(len(st))])
        rec = StubRec(st, bahn)
        g = math.radians(-105.0)
        R = np.array([[math.cos(g), -math.sin(g)], [math.sin(g), math.cos(g)]])
        enu = np.column_stack([bahn[:, :2] @ R.T + [30.0, -12.0], np.zeros(len(st))])
        schlecht = (st > 1100) & (st < 1150)
        enu[schlecht, :2] += rng.normal(0, 3.0, (schlecht.sum(), 2))     # Meterfehler
        enu[~schlecht, :2] += rng.normal(0, 0.02, ((~schlecht).sum(), 2))
        pr = lio_pruefung(rec, st, enu, np.full(len(st), 0.03))
        s_gut = float(np.median(pr["sigma"][~schlecht & (np.abs(st - 1125) > 40)]))
        s_schl = float(np.median(pr["sigma"][schlecht & (np.abs(st - 1125) < 15)]))
        print(f"Prüfung an der Bahn: σ gute Strecke {s_gut:.3f} m, schlechte {s_schl:.2f} m "
              f"(RTKLIB sagte 0,03 m)")
        assert s_gut < 0.06 and 2.0 < s_schl < 5.0, (s_gut, s_schl)

        # ---------- Anwenden über die GPS-Wochenzeit, Speichern und Laden
        fixes = [SimpleNamespace(stamp=1000.0 + i, itow_ms=129768400 + 200 * i, lat=51.0,
                                 lon=7.0, alt=100.0, status=0, fix_type=3, cov_east_m=5.0,
                                 cov_north_m=5.0, cov_up_m=8.0, cov_type=2, eph_cm=500)
                 for i in range(4)]
        epo = {129768400: {"lat": 51.5, "lon": 7.02, "h": 115.0, "q": 1, "sigma": 0.02},
               129768600: {"lat": 51.6, "lon": 7.03, "h": 116.0, "q": 2, "sigma": 3.5},
               129768800: {"lat": 51.7, "lon": 7.04, "h": 117.0, "q": 5, "sigma": 1.3}}
        neu = wende_an(fixes, epo)
        assert [getattr(f, "ppk_q", None) for f in neu] == [1, 2, None, None]
        assert neu[0].fix_type == 6 and neu[0].bezug == "ETRS89" and neu[0].eph_cm == 2
        assert neu[1].fix_type == 5 and neu[1].cov_east_m == 3.5
        assert neu[2] is fixes[2] and fixes[0].lat == 51.0, "Original bleibt unberührt"
        erg = PpkErgebnis(epochen=epo, station="ESSEN (2582)", abstand_km=12.9,
                          anzahl={"Fixed": 1, "Float": 1, "Einzel": 1}, n_fixe=4,
                          n_uebernommen=2, rest_median_m=3.9, sigma_median_m=4.1,
                          cn0_l1=28.0, hinweise=["schwacher Empfang"])
        write_json_atomic(ergebnis_datei(tmp), erg.als_json())
        zur = laden(tmp)
        assert zur.epochen == epo and zur.station == erg.station and zur.hinweise == erg.hinweise
        assert laden(os.path.join(tmp, "fehlt")) is None
        print("\n".join(zur.bericht()))
    print("ALLE PPK-SELBSTTESTS BESTANDEN")
