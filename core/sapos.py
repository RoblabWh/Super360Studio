"""SAPOS NRW: Zugangsdaten, Referenzstationen und ihre RINEX-Daten.

Qt-frei. Grundlage für die nachträgliche RTK-Auswertung (PPK) der
F9P-Rohdaten eines Bags.

* **Zugangsdaten** für die SAPOS-Webanwendung (https://gppspro.saposnrw.de,
  Registrierung https://registrierung.saposnrw.de) liegen app-weit in
  ``~/.config/super360studio/sapos_zugang.json``, nur für den Besitzer lesbar
  (0600), nie im Projekt oder im Repo. Mit ihnen gibt es Daten einer
  virtuellen Referenzstation (VRS) direkt am Flugort im 1-s-Takt, höchstens 90
  Tage zurück. :func:`zugang_pruefen` meldet sich dort an und wieder ab.
* **Ohne Anmeldung** liegen die Beobachtungen aller NRW-Referenzstationen als
  Tagesdatei (15 s, RINEX 3, Hatanaka-komprimiert) im OpenGeodata-Portal
  (``ARCHIV``, Lizenz dl-de/zero-2.0), mit einigen Tagen Verzögerung, zurück bis
  2009. :func:`hole_station_tag` liest aus dem 220-MB-Zip eines Tages per
  HTTP-Range nur die eine Station und die Bahndaten.
* **Stationen** (:func:`stationen`) kommen aus den Sitelogs des Archivs; ihre
  Koordinaten stehen dort in ETRS89/DREF91, dem Bezug der Luftbilder.
* :func:`crx_nach_rnx` entpackt Compact RINEX 3 (Hatanaka) ohne Fremdprogramm.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from http.cookiejar import CookieJar

from core.gemeinsam import melde, pruefe_abbruch

ARCHIV = "https://www.opengeodata.nrw.de/produkte/geobasis/rb/sapos/gpps_archiv"
WEBANWENDUNG = "https://gppspro.saposnrw.de"
REGISTRIERUNG = "https://registrierung.saposnrw.de"
QUELLE = "SAPOS NRW (Geobasis NRW), dl-de/zero-2.0"
_KOPF = {"User-Agent": "Super360Studio"}
_BLOCK = 2 * 1024 * 1024          # Bytes je Range-Abruf
_STATIONEN_MAX_ALTER_S = 30 * 86400


def zugang_datei() -> str:
    """Wo die Zugangsdaten liegen (Umgebungsvariable SUPER360_SAPOS_ZUGANG für Tests)."""
    return (os.environ.get("SUPER360_SAPOS_ZUGANG")
            or os.path.join(os.path.expanduser("~"), ".config", "super360studio",
                            "sapos_zugang.json"))


# ------------------------------------------------------------ Zugangsdaten

def zugang_laden() -> tuple[str, str] | None:
    """(Nutzerkennung, Passwort) oder None, wenn nichts hinterlegt ist."""
    pfad = zugang_datei()
    try:
        with open(pfad, encoding="utf-8") as fh:
            d = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"SAPOS-Zugangsdaten unlesbar ({pfad}): {exc}") from exc
    if not d.get("benutzer") or not d.get("passwort"):
        return None
    return str(d["benutzer"]), str(d["passwort"])


def zugang_speichern(benutzer: str, passwort: str) -> str:
    """Zugangsdaten hinterlegen, nur für den Besitzer lesbar; liefert den Pfad."""
    benutzer, passwort = benutzer.strip(), passwort
    if not benutzer or not passwort:
        raise RuntimeError("Nutzerkennung und Passwort dürfen nicht leer sein.")
    pfad = zugang_datei()
    ordner = os.path.dirname(pfad)
    os.makedirs(ordner, mode=0o700, exist_ok=True)
    tmp = pfad + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)       # auch wenn tmp schon mit anderen Rechten lag
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"benutzer": benutzer, "passwort": passwort,
                       "gespeichert": datetime.now().isoformat(timespec="seconds")}, fh)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, pfad)
    return pfad


def zugang_loeschen() -> bool:
    """Hinterlegte Zugangsdaten entfernen; True, wenn es welche gab."""
    try:
        os.unlink(zugang_datei())
        return True
    except FileNotFoundError:
        return False


def _sitzung():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))


def zugang_pruefen(benutzer: str, passwort: str, timeout: float = 30.0) -> str:
    """Bei der SAPOS-Webanwendung an- und wieder abmelden.

    Liefert einen deutschen Satz bei Erfolg, wirft RuntimeError sonst.
    Angemeldet ist, wer danach „abmelden“ angeboten bekommt (s. Handbuch
    GPPS NRW, Abschnitt 2.1).
    """
    op = _sitzung()
    try:
        op.open(urllib.request.Request(f"{WEBANWENDUNG}/", headers=_KOPF),
                timeout=timeout).read()
        daten = urllib.parse.urlencode({"username": benutzer, "password": passwort,
                                        "Login": "Anmelden"}).encode()
        with op.open(urllib.request.Request(f"{WEBANWENDUNG}/index.php", data=daten,
                                            headers=_KOPF), timeout=timeout) as r:
            seite = r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"SAPOS-Webanwendung nicht erreichbar: {exc}") from exc
    if not re.search(r"abmelden|logout", seite, re.I):
        raise RuntimeError("Anmeldung bei SAPOS NRW abgelehnt — Nutzerkennung oder "
                           "Passwort stimmen nicht.")
    ziel = re.search(r'href="([^"]*(?:logout|abmelden)[^"]*)"', seite, re.I)
    if ziel:
        try:
            op.open(urllib.request.Request(urllib.parse.urljoin(f"{WEBANWENDUNG}/",
                                                                ziel.group(1)),
                                           headers=_KOPF), timeout=timeout).read()
        except (urllib.error.URLError, OSError):
            pass
    return f"Anmeldung bei SAPOS NRW als „{benutzer}“ klappt."


# ------------------------------------------------------------ Stationen

@dataclass
class Station:
    kennung: str              # SAPOS-ID, 4-stellig ("2582"), Anfang der Dateinamen
    name: str                 # "ESSEN"
    xyz: tuple                # ETRS89/DREF91, Marker [m]
    lat: float                # ETRS89 [Grad]
    lon: float
    h: float                  # ellipsoidisch [m]
    antenne: str              # IGS-Antennentyp mit Radom
    arp: tuple                # Marker -> ARP (oben, nord, ost) [m]


def _xyz_nach_llh(x, y, z):
    from pyproj import Transformer
    lon, lat, h = Transformer.from_crs("EPSG:4936", "EPSG:4937",
                                       always_xy=True).transform(x, y, z)
    return float(lat), float(lon), float(h)


def parse_sitelog(text: str) -> Station | None:
    """Station aus einem IGS-Sitelog (None, wenn keine Koordinaten darin stehen)."""
    def eins(muster, s=text):
        m = re.search(muster, s)
        return m.group(1).strip() if m else ""

    kennung = eins(r"Four Character ID\s*:\s*(\S+)")
    try:
        x, y, z = (float(eins(rf"{a} coordinate \(m\)\s*:\s*([-\d.]+)")) for a in "XYZ")
    except ValueError:
        return None
    # letzte (aktuelle) Antenne: Abschnitt 4.x mit dem spätesten Eintrag
    bloecke = re.split(r"\n\s*4\.\d+\s+Antenna Type", text)
    ant = bloecke[-1] if len(bloecke) > 1 else ""
    antenne = eins(r"^\s*:?\s*(\S.*?)\s*$", ant.split("\n", 1)[0]) if ant else ""
    antenne = antenne.lstrip(": ").strip()

    def ecc(wort):
        try:
            return float(eins(rf"Marker->ARP {wort}.*?:\s*([-\d.]+)", ant) or 0.0)
        except ValueError:
            return 0.0

    lat, lon, h = _xyz_nach_llh(x, y, z)
    return Station(kennung=kennung, name=eins(r"Site Name\s*:\s*(.*)"), xyz=(x, y, z),
                   lat=lat, lon=lon, h=h, antenne=antenne,
                   arp=(ecc("Up"), ecc("North"), ecc("East")))


def _laden(url: str, timeout: float = 120.0, kopf: dict | None = None) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={**_KOPF,
                                                                         **(kopf or {})}),
                                    timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"SAPOS-Archiv: {url} — HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"SAPOS-Archiv nicht erreichbar ({url}): {exc}") from exc


def stationen(cache_dir: str) -> list[Station]:
    """Referenzstationen NRW aus den Sitelogs des Archivs (Cache: 30 Tage)."""
    os.makedirs(cache_dir, exist_ok=True)
    pfad = os.path.join(cache_dir, "Stationsparameter.zip")
    if (not os.path.isfile(pfad)
            or time.time() - os.path.getmtime(pfad) > _STATIONEN_MAX_ALTER_S):
        daten = _laden(f"{ARCHIV}/Stationsparameter.zip")
        tmp = pfad + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(daten)
        os.replace(tmp, pfad)
    out: dict[str, Station] = {}
    with zipfile.ZipFile(pfad) as zf:
        for name in sorted(zf.namelist()):
            if not name.lower().endswith(".log"):
                continue
            st = parse_sitelog(zf.read(name).decode("latin1"))
            if st is not None and st.kennung:
                out[st.kennung] = st        # spätere Sitelogs ersetzen frühere
    if not out:
        raise RuntimeError("Keine SAPOS-Stationen in Stationsparameter.zip gefunden.")
    return list(out.values())


def naechste(liste: list[Station], lat: float, lon: float, n: int = 3
             ) -> list[tuple[Station, float]]:
    """Die n nächsten Stationen mit Abstand in km (Großkreis)."""
    def km(s):
        p1, p2 = math.radians(lat), math.radians(s.lat)
        dl = math.radians(s.lon - lon)
        c = (math.sin((p2 - p1) / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
        return 2 * 6371.0 * math.asin(math.sqrt(c))
    return sorted(((s, km(s)) for s in liste), key=lambda t: t[1])[:n]


# ------------------------------------------------------------ Archiv per Range

class _HttpDatei(io.RawIOBase):
    """Lesbare, suchbare Datei über HTTP-Range, blockweise gepuffert."""

    def __init__(self, url: str, cancel=None):
        super().__init__()
        self.url, self.cancel = url, cancel
        self.pos = 0
        self.abrufe = 0
        self._bloecke: dict[int, bytes] = {}
        req = urllib.request.Request(url, method="HEAD", headers=_KOPF)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                self.groesse = int(r.headers["Content-Length"])
                if r.headers.get("Accept-Ranges", "") != "bytes":
                    raise RuntimeError("SAPOS-Archiv erlaubt keine Teilabrufe.")
        except urllib.error.HTTPError as exc:
            raise FileNotFoundError(url) if exc.code == 404 else RuntimeError(
                f"SAPOS-Archiv: {url} — HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise RuntimeError(f"SAPOS-Archiv nicht erreichbar: {exc}") from exc

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=io.SEEK_SET):
        self.pos = {io.SEEK_SET: off, io.SEEK_CUR: self.pos + off,
                    io.SEEK_END: self.groesse + off}[whence]
        return self.pos

    def _block(self, i: int) -> bytes:
        if i not in self._bloecke:
            pruefe_abbruch(self.cancel)
            a = i * _BLOCK
            b = min(a + _BLOCK, self.groesse) - 1
            self._bloecke[i] = _laden(self.url, kopf={"Range": f"bytes={a}-{b}"})
            self.abrufe += 1
        return self._bloecke[i]

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.groesse - self.pos
        n = max(0, min(n, self.groesse - self.pos))
        teile = []
        while n > 0:
            i, off = divmod(self.pos, _BLOCK)
            blk = self._block(i)[off:off + n]
            teile.append(blk)
            self.pos += len(blk)
            n -= len(blk)
        return b"".join(teile)

    def readinto(self, b):
        d = self.read(len(b))
        b[:len(d)] = d
        return len(d)


def tagesdatei_url(tag: date) -> str:
    return f"{ARCHIV}/{tag:%Y-%m-%d}_NW.zip"


def hole_station_tag(tag: date, kennung: str, ziel_dir: str, progress_cb=None,
                     cancel=None) -> tuple[str, str]:
    """Beobachtungen einer Station und die Bahndaten eines Tages (UTC).

    Liefert (RINEX-Beobachtungsdatei, RINEX-Navigationsdatei), beide entpackt
    unter ``ziel_dir``; schon vorhandene werden nicht neu geladen.
    """
    os.makedirs(ziel_dir, exist_ok=True)
    obs_pfad = os.path.join(ziel_dir, f"{kennung}_{tag:%Y%m%d}_15S.rnx")
    nav_pfad = os.path.join(ziel_dir, f"BRDM_{tag:%Y%m%d}.rnx")
    if os.path.isfile(obs_pfad) and os.path.isfile(nav_pfad):
        return obs_pfad, nav_pfad
    url = tagesdatei_url(tag)
    melde(progress_cb, 0.05, f"SAPOS-Archiv {tag:%d.%m.%Y}: Inhaltsverzeichnis …")
    try:
        datei = _HttpDatei(url, cancel)
    except FileNotFoundError:
        raise RuntimeError(f"Das SAPOS-Archiv hat den {tag:%d.%m.%Y} noch nicht — es "
                           "erscheint mit einigen Tagen Verzögerung. Mit SAPOS-Zugang "
                           "gibt es die Daten sofort (Werkzeuge ▸ SAPOS-Zugang).") from None
    with zipfile.ZipFile(datei) as zf:
        namen = zf.namelist()
        obs = [n for n in namen if os.path.basename(n).startswith(f"{kennung}00")
               and n.lower().endswith((".crx", ".rnx"))]
        nav = [n for n in namen if os.path.basename(n).upper().startswith("BRDM")
               and n.lower().endswith(".rnx")]
        if not obs:
            raise RuntimeError(f"Station {kennung} fehlt im SAPOS-Archiv vom "
                               f"{tag:%d.%m.%Y}.")
        if not nav:
            raise RuntimeError(f"Bahndaten (BRDM) fehlen im SAPOS-Archiv vom {tag:%d.%m.%Y}.")
        melde(progress_cb, 0.2, f"Station {kennung} laden …")
        roh = zf.read(obs[0])
        melde(progress_cb, 0.6, "Bahndaten laden …")
        nav_roh = zf.read(nav[0])
    pruefe_abbruch(cancel)
    melde(progress_cb, 0.8, "Compact RINEX entpacken …")
    text = roh.decode("ascii", "replace")
    if obs[0].lower().endswith(".crx"):
        text = crx_nach_rnx(text, cancel)
    for pfad, inhalt in ((obs_pfad, text), (nav_pfad, nav_roh.decode("ascii", "replace"))):
        tmp = pfad + ".tmp"
        with open(tmp, "w", encoding="ascii", errors="replace", newline="\n") as fh:
            fh.write(inhalt)
        os.replace(tmp, pfad)
    melde(progress_cb, 1.0, f"SAPOS {kennung} {tag:%d.%m.%Y}: {datei.abrufe} Teilabrufe")
    return obs_pfad, nav_pfad


def utc_tage(t0: float, t1: float) -> list[date]:
    """Die UTC-Tage, die der Zeitraum [t0, t1] (Unix-Zeit) berührt."""
    a = datetime.fromtimestamp(t0, tz=timezone.utc).date()
    b = datetime.fromtimestamp(t1, tz=timezone.utc).date()
    return [date.fromordinal(o) for o in range(a.toordinal(), b.toordinal() + 1)]


# ------------------------------------------------------------ Compact RINEX 3

def _text_diff(alt: str, diff: str) -> str:
    """Textdifferenz nach Hatanaka: Leerzeichen = wie vorher, '&' = Leerzeichen."""
    n = max(len(alt), len(diff))
    alt = alt.ljust(n)
    out = [c if d == " " else (" " if d == "&" else d)
           for c, d in zip(alt, diff.ljust(n))]
    return "".join(out)


class _Reihe:
    """Eine Messgröße eines Satelliten: Differenzen bis zur Ordnung des Bogens."""

    __slots__ = ("d", "ordnung", "bogen")

    def __init__(self):
        self.d: list[int] = []
        self.ordnung = -1
        self.bogen = 0

    def weiter(self, feld: str) -> int:
        if len(feld) > 1 and feld[1] == "&":          # neuer Bogen: "k&Wert"
            self.bogen = int(feld[0])
            self.ordnung = 0
            self.d = [int(feld[2:])] + [0] * self.bogen
            return self.d[0]
        if self.ordnung < 0:
            raise ValueError("Differenz ohne Bogenanfang")
        if self.ordnung < self.bogen:
            self.ordnung += 1
        m = self.ordnung
        self.d[m] = int(feld)
        for i in range(m - 1, -1, -1):
            self.d[i] += self.d[i + 1]
        return self.d[0]


def _wert_text(v: int) -> str:
    """Ganzzahl in Tausendsteln als RINEX F14.3."""
    s = f"{abs(v) // 1000}.{abs(v) % 1000:03d}"
    return (("-" if v < 0 else "") + s).rjust(14)


def crx_nach_rnx(text: str, cancel=None) -> str:
    """Compact RINEX 3.0 (Hatanaka) -> RINEX 3 Beobachtungsdatei."""
    zeilen = text.splitlines()
    if not zeilen or not zeilen[0].startswith("3.0") or "COMPACT RINEX" not in zeilen[0]:
        raise RuntimeError("Keine Compact-RINEX-3-Datei (Hatanaka 3.0).")
    out: list[str] = []
    i = 2
    typen: dict[str, int] = {}
    sys_akt = None
    while i < len(zeilen):                       # Kopf unverändert übernehmen
        z = zeilen[i]
        out.append(z)
        i += 1
        if z[60:].startswith("SYS / # / OBS TYPES"):
            if z[0] != " ":
                sys_akt = z[0]
                typen[sys_akt] = int(z[3:6])
        if z[60:].startswith("END OF HEADER"):
            break
    epoche = ""
    uhr = _Reihe()
    reihen: dict[str, list[_Reihe]] = {}
    flaggen: dict[str, str] = {}
    n_ep = 0
    while i < len(zeilen):
        z = zeilen[i]
        i += 1
        if z.startswith(">"):
            epoche = z
        elif z.startswith("&"):
            epoche = ">" + z[1:]
        else:
            epoche = _text_diff(epoche, z)
        ereignis = int(epoche[31]) if len(epoche) > 31 and epoche[31].isdigit() else 0
        anzahl = int(epoche[32:35])
        if ereignis > 1:                          # Sonderzeilen unverändert
            out.append(epoche[:41].rstrip())
            out.extend(zeilen[i:i + anzahl])
            i += anzahl
            continue
        uhr_feld = zeilen[i].strip() if i < len(zeilen) else ""
        i += 1
        kopf = epoche[:41].rstrip()
        if uhr_feld:
            v = uhr.weiter(uhr_feld)
            kopf = epoche[:41].ljust(41) + f"{v / 1e12:15.12f}"
        out.append(kopf)
        sats = [epoche[41 + 3 * k:44 + 3 * k] for k in range(anzahl)]
        neu_reihen: dict[str, list[_Reihe]] = {}
        neu_flaggen: dict[str, str] = {}
        for sat in sats:
            n = typen.get(sat[0], 0)
            daten = zeilen[i] if i < len(zeilen) else ""
            i += 1
            teile = daten.split(" ", n)
            felder = teile[:n] + [""] * (n - min(len(teile), n))
            fl_diff = teile[n] if len(teile) > n else ""
            rs = reihen.get(sat) or [_Reihe() for _ in range(n)]
            fl = _text_diff(flaggen.get(sat, ""), fl_diff).ljust(2 * n)
            teile_out = [sat]
            for k in range(n):
                if felder[k] == "":
                    rs[k].ordnung = -1          # Lücke beendet den Bogen
                    teile_out.append(" " * 16)
                    continue
                v = rs[k].weiter(felder[k])
                teile_out.append(_wert_text(v) + fl[2 * k:2 * k + 2])
            out.append("".join(teile_out).rstrip())
            neu_reihen[sat] = rs
            neu_flaggen[sat] = fl
        reihen, flaggen = neu_reihen, neu_flaggen
        n_ep += 1
        if n_ep % 500 == 0:
            pruefe_abbruch(cancel)
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
if __name__ == "__main__":
    import stat
    import tempfile

    EVID = ("/tmp/super360_modtests/"
            "sapos")
    os.makedirs(EVID, exist_ok=True)

    # ---------- Zugangsdaten: nur für den Besitzer, laden, löschen
    with tempfile.TemporaryDirectory(dir=EVID) as tmp:
        os.environ["SUPER360_SAPOS_ZUGANG"] = os.path.join(tmp, "a", "zugang.json")
        assert zugang_laden() is None
        try:
            zugang_speichern("  ", "x")
            raise AssertionError("leere Kennung darf nicht gespeichert werden")
        except RuntimeError:
            pass
        pfad = zugang_speichern(" nutzer ", "pass wort")
        assert stat.S_IMODE(os.stat(pfad).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(os.path.dirname(pfad)).st_mode) == 0o700
        assert zugang_laden() == ("nutzer", "pass wort")
        assert zugang_loeschen() and zugang_laden() is None and not zugang_loeschen()
        del os.environ["SUPER360_SAPOS_ZUGANG"]
    print("Zugangsdaten: 0600 im Ordner 0700, laden, löschen — OK")

    # ---------- Sitelog: aktuelle Antenne, ETRS89-Koordinaten
    log = """
     Site Name                : ESSEN
     Four Character ID        : 2582
       X coordinate (m)       : 3952576.683
       Y coordinate (m)       : 486441.335
       Z coordinate (m)       : 4965656.152
4.1  Antenna Type             : TRM55971.00     TZGD
     Marker->ARP Up Ecc. (m)  : 0.057
     Marker->ARP North Ecc(m) : 0.0000
     Marker->ARP East Ecc(m)  : 0.0000
     Date Removed             : 2021-04-29T09:41Z

4.2  Antenna Type             : LEIAR25.R4      LEIT
     Marker->ARP Up Ecc. (m)  : 0.0590
     Marker->ARP North Ecc(m) : 0.0010
     Marker->ARP East Ecc(m)  : -0.0020

4.x  Antenna Type             : (A20, from rcvr_ant.tab; see instructions)
     Marker->ARP Up Ecc. (m)  : (F8.4)
"""
    st = parse_sitelog(log)
    assert st is not None and st.kennung == "2582" and st.name == "ESSEN"
    assert st.antenne == "LEIAR25.R4      LEIT", repr(st.antenne)
    assert st.arp == (0.059, 0.001, -0.002), st.arp
    assert abs(st.lat - 51.4585) < 1e-3 and abs(st.lon - 7.0161) < 1e-3, (st.lat, st.lon)
    weit = Station("9999", "FERN", (0, 0, 0), 52.5, 8.0, 50.0, "", (0, 0, 0))
    (n1, d1), (n2, _d2) = naechste([weit, st], 51.5739, 7.0275, 2)
    assert n1 is st and 12.0 < d1 < 14.0 and n2 is weit
    print(f"Sitelog: {st.name} {st.antenne.split()[0]}, ARP {st.arp}, "
          f"{d1:.1f} km bis Gelsenkirchen — OK")

    # ---------- UTC-Tage über Mitternacht
    t = datetime(2026, 12, 14, 23, 58, tzinfo=timezone.utc).timestamp()
    assert utc_tage(t, t + 60) == [date(2026, 12, 14)]
    assert utc_tage(t, t + 300) == [date(2026, 12, 14), date(2026, 12, 15)]

    # ---------- Compact RINEX 3: Rundreise durch einen kleinen Kodierer
    def kodiere(kopf, epochen, typen, ordnung=3):
        """Hatanaka 3.0 wie im Format beschrieben; epochen: (zeile, {sat: [w|None]},
        {sat: flaggen})."""
        z = ["3.0                 COMPACT RINEX FORMAT                    "
             "CRINEX VERS   / TYPE",
             "selbsttest                              " + " " * 20 + "CRINEX PROG / DATE"]
        z += kopf
        alt_ep, zust, alt_fl = "", {}, {}
        for zeile, werte, flaggen in epochen:
            sats = list(werte)
            ep = zeile.ljust(41) + "".join(sats)
            if not alt_ep:
                z.append(ep)
            else:
                n = max(len(ep), len(alt_ep))
                a, b = alt_ep.ljust(n), ep.ljust(n)
                z.append("".join(" " if x == y else ("&" if y == " " else y)
                                 for x, y in zip(a, b)).rstrip())
            alt_ep = ep
            z.append("")                                   # keine Uhr
            neu = {}
            for sat in sats:
                felder = []
                for k, w in enumerate(werte[sat]):
                    reihe = zust.get((sat, k), [])
                    if w is None:
                        felder.append("")
                        continue
                    reihe = reihe + [w]
                    if len(reihe) == 1:
                        felder.append(f"{ordnung}&{w}")
                    else:
                        d = list(reihe[-(ordnung + 1):])
                        m = min(len(reihe) - 1, ordnung)
                        for _ in range(m):
                            d = [d[j + 1] - d[j] for j in range(len(d) - 1)]
                        felder.append(str(d[-1]))
                    neu[(sat, k)] = reihe
                fl_alt = alt_fl.get(sat, "").ljust(len(flaggen[sat]))
                fl = "".join(" " if x == y else ("&" if y == " " else y)
                             for x, y in zip(fl_alt, flaggen[sat])).rstrip()
                alt_fl[sat] = flaggen[sat]
                z.append(" ".join(felder) + (" " + fl if fl else ""))
            zust = {k: v for k, v in neu.items()}
            alt_fl = {s: alt_fl[s] for s in sats}
        return "\n".join(z) + "\n"

    kopf = ["G    2 C1C L1C                                              SYS / # / OBS TYPES",
            "E    1 C1C                                                  SYS / # / OBS TYPES",
            "                                                            END OF HEADER"]
    rng = __import__("numpy").random.default_rng(3)
    gl = lambda a, v: [int(a + v * k + 7 * k * k + rng.integers(-500, 500))  # noqa: E731
                       for k in range(6)]
    c1, l1, c2, e5 = gl(20_000_000_000, 650_000), gl(105_000_000_000, 3_400_000), \
        gl(22_000_000_000, -410_000), gl(24_500_000_000, 120_000)
    eps = []
    for k in range(6):
        w = {"G01": [c1[k], None if k == 2 else l1[k]]}           # Lücke in L1C
        if k != 3:
            w["G02"] = [c2[k], c2[k] * 5 + 3]                     # fällt bei k=3 aus
        if k >= 1:
            w["E05"] = [e5[k]]                                    # kommt bei k=1
        fl = {"G01": " 7 7" if k != 4 else " 71 7", "G02": " 8 8", "E05": "1 "}
        fl = {s: fl[s][:2 * len(w[s])] for s in w}
        zeile = f"> 2026 12 14 10 00 {15.0 * k:10.7f}  0{len(w):3d}"
        eps.append((zeile, w, fl))
    crx = kodiere(kopf, eps, {"G": 2, "E": 1})
    rnx = crx_nach_rnx(crx).splitlines()
    erwartet = list(kopf)
    for zeile, w, fl in eps:
        erwartet.append(zeile)
        for sat, vs in w.items():
            teile = [sat] + [(" " * 16) if v is None else _wert_text(v) + fl[sat][2 * j:2 * j + 2]
                             for j, v in enumerate(vs)]
            erwartet.append("".join(teile).rstrip())
    assert rnx == erwartet, "\n".join(f"{a!r}\n{b!r}" for a, b in zip(rnx, erwartet)
                                     if a != b)
    try:
        crx_nach_rnx("2.0  COMPACT RINEX FORMAT\n")
        raise AssertionError("CRX 2 darf nicht durchgehen")
    except RuntimeError:
        pass
    print(f"Compact RINEX 3: {len(eps)} Epochen mit Lücke, neuem Bogen, wechselnden "
          "Satelliten und Flaggen gleich — OK")
    print("ALLE SAPOS-SELBSTTESTS BESTANDEN")
