"""Starre Drohnenteile im Bild der 360°-Kamera: finden und ausblenden.

Arme, Motoren, Kabel, Akku und die Kamerahalterung liegen fest im Bild, egal
wohin die Drohne fliegt. Wer dort eine Farbe holt, bekommt die Drohne statt
des Punktes dahinter. Diese Pixel sind fuer jede Bildauswertung wertlos:
Einfaerben, Kamera-Kalibrierung, Onboard-Splat.

Erkennung (am 2026-10-22 an sechs Fluegen eingestellt: Tag, Nacht mit
Blaulicht, innen von Hand getragen): aus bis zu ``N_FRAMES`` Frames, zwischen
denen sich die Drohne bewegt hat, je Linse auf Viertelgroesse ein Median-Bild.
Je Frame die lokale ZNCC (5×5) gegen dieses Median-Bild; ueber die Frames
gemittelt (Median) liegt sie an Drohnenteilen ueber 0,8, in der Szene bei
0,05–0,12. Die ZNCC kuemmert sich nicht um Helligkeit: im Nachtflug 09-19
streuen die Motoren unter Blaulicht und Belichtungswechsel so stark, dass die
zeitliche Streuung allein (der fruehere Weg in ``core.splat``) dort gar nichts
fand. Bewertet wird nur, wo das Median-Bild Struktur hat (lokale Streuung
>= ``TEXTUR_MIN``), sonst ist die ZNCC Rauschen — so bleibt der flaue Himmel
draussen. Flache Innenflaechen wie schwarze Motorgehaeuse sind von Kanten
umschlossen und werden als kleine Loecher gefuellt. Gefunden wurden so 3–6 %
des nutzbaren Bildkreises, nachts so viel wie am Tag.

Den Rand des Bildkreises (ab ~710 px) findet das Verfahren auch, der ist aber
ohnehin ausserhalb dessen, was ``core.colorizer`` je abtastet.

Steht die Drohne den ganzen Flug, ist alles starr: dann gibt es keine Maske
(``grund`` sagt warum), statt die halbe Szene zu sperren.

Qt-frei.
"""

from __future__ import annotations

import threading
from collections import OrderedDict

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from core.colorizer import _CIRCLE_C, _CIRCLE_R, _COLOR_RMAX
from core.gemeinsam import pruefe_abbruch
from core.stitcher import SPLIT_X

N_FRAMES = 80           # Frames je Bestimmung, gleichmaessig ueber die bewegten
MIN_FRAMES = 15         # darunter keine Aussage
MIN_WEG = 0.3           # m; Frames naeher beieinander zeigen dasselbe Bild ...
MIN_DREH_GRAD = 8.0     # ... wenn die Drohne sich auch kaum gedreht hat
VIERTEL = 4             # Rechnen auf Viertelgroesse (380×380 je Linse)
FENSTER = 2             # Halbbreite des ZNCC-Fensters (5×5) auf Viertelgroesse
ZNCC_MIN = 0.8          # Median-ZNCC gegen das Median-Bild, ab der ein Pixel starr ist
TEXTUR_MIN = 3.0        # Grauwert-Streuung im Fenster des Median-Bildes
LOCH_MAX = 400          # eingeschlossene Flaechen bis hier (Viertelgroesse) fuellen
TEIL_MIN = 25           # kleinere Inseln sind Rauschen
SAUM = 2                # px Viertelgroesse (8 px voll) um die Teile
ANTEIL_MAX = 0.25       # mehr vom nutzbaren Bildkreis: Drohne stand, keine Maske
_R_SUCHE = _CIRCLE_R - 28.0   # px; aussen liegt der starre Rand des Bildkreises
_CACHE_MAX = 6

_cache: OrderedDict = OrderedDict()
_lock = threading.Lock()


def bewegte_frames(rec, cam_stamps: np.ndarray, von: int = 0, bis: int | None = None,
                   min_weg: float = MIN_WEG,
                   min_dreh_grad: float = MIN_DREH_GRAD) -> list[tuple[int, np.ndarray]]:
    """Kamera-Frames der Scans ``[von, bis)``, zwischen denen sich die Drohne bewegt hat.

    Ein Frame zaehlt, wenn die Drohne seit dem zuletzt genommenen mindestens
    ``min_weg`` geflogen ist oder sich um ``min_dreh_grad`` gedreht hat —
    20 Bilder je Sekunde im Schwebeflug waeren dasselbe Bild zwanzigmal.
    Rueckgabe ``[(frame, T_world_imu 4×4)]``.
    """
    if bis is None:
        bis = int(rec.n_scans)
    if len(cam_stamps) == 0 or bis <= von:
        return []
    j0, j1 = np.searchsorted(cam_stamps, [float(rec.stamps[von]),
                                          float(rec.stamps[bis - 1])])
    wahl = []
    letzte = None
    for fidx in range(int(j0), int(j1)):
        T = rec.interpolate_pose(float(cam_stamps[fidx]))
        if T is None:
            continue
        if letzte is not None:
            weg = np.linalg.norm(T[:3, 3] - letzte[:3, 3])
            dreh = np.degrees(Rotation.from_matrix(letzte[:3, :3].T @ T[:3, :3]).magnitude())
            if weg < min_weg and dreh < min_dreh_grad:
                continue
        wahl.append((fidx, T))
        letzte = T
    return wahl


def _viertel(bag, fidx: int) -> np.ndarray:
    """Das Frame auf Viertelgroesse, (380, 760, 3) BGR.

    Aus dem JPEG direkt verkleinert dekodiert (libjpeg skaliert in der DCT,
    ein Bruchteil der vollen Dekodierung); ohne JPEG-Zugang verkleinert.
    """
    if hasattr(bag, "read_camera_jpeg"):
        img = cv2.imdecode(np.frombuffer(bag.read_camera_jpeg(fidx), np.uint8),
                           cv2.IMREAD_REDUCED_COLOR_4)
        if img is not None:
            return img
    img = bag.read_camera(fidx)
    return cv2.resize(img, (img.shape[1] // VIERTEL, img.shape[0] // VIERTEL),
                      interpolation=cv2.INTER_AREA)


def _box(x: np.ndarray) -> np.ndarray:
    k = 2 * FENSTER + 1
    return cv2.boxFilter(x, -1, (k, k), normalize=True, borderType=cv2.BORDER_REFLECT)


def _ellipse(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _radius_viertel(n: int) -> np.ndarray:
    """Abstand jedes Viertelpixels (Mitte) vom Fisheye-Zentrum, in vollen Pixeln."""
    yy, xx = np.mgrid[0:n, 0:n] * float(VIERTEL) + VIERTEL / 2.0
    return np.hypot(xx - _CIRCLE_C, yy - _CIRCLE_C)


def starre_pixel(grau: np.ndarray) -> np.ndarray:
    """Starre Pixel einer Linse aus einem Stapel Graubilder (K, n, n), Viertelgroesse.

    Rueckgabe bool (n, n): Drohnenteile samt Saum, innerhalb des Bildkreises.
    """
    g = np.asarray(grau, dtype=np.float32)
    med = np.median(g, axis=0)
    mm = _box(med)
    vm = np.maximum(_box(med * med) - mm * mm, 0.0)
    z = np.empty_like(g)
    for k, x in enumerate(g):
        mx = _box(x)
        vx = np.maximum(_box(x * x) - mx * mx, 1e-3)
        z[k] = (_box(x * med) - mx * mm) / np.sqrt(vx * np.maximum(vm, 1e-3))
    r = _radius_viertel(g.shape[1])
    aussen = r > _R_SUCHE
    kern = (np.median(z, axis=0) >= ZNCC_MIN) & (np.sqrt(vm) >= TEXTUR_MIN) & ~aussen
    m = cv2.morphologyEx(kern.astype(np.uint8), cv2.MORPH_CLOSE, _ellipse(2)) > 0
    # kleine Flaechen, die die Teile (mit dem Bildrand) umschliessen, gehoeren dazu
    frei = (~m & ~aussen).astype(np.uint8)
    _, lab, st, _ = cv2.connectedComponentsWithStats(frei, connectivity=4)
    loch = st[:, cv2.CC_STAT_AREA] < LOCH_MAX
    loch[0] = False
    m |= loch[lab] & (frei > 0)
    _, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    teil = st[:, cv2.CC_STAT_AREA] >= TEIL_MIN
    teil[0] = False
    m = cv2.dilate(teil[lab].astype(np.uint8), _ellipse(SAUM)) > 0
    return m & (r <= _CIRCLE_R)


def bestimme(bag, rec=None, von: int = 0, bis: int | None = None,
             cancel=None) -> dict:
    """Drohnenmaske eines Bags, bestimmt aus seinen Frames.

    Mit ``rec`` nur Frames der Scans ``[von, bis)``, zwischen denen sich die
    Drohne bewegt hat (:func:`bewegte_frames`); ohne ``rec`` gleichmaessig
    ueber das ganze Bag — dann kann eine lange Standzeit die Maske verhindern.

    Rueckgabe ``{"maske", "anteil", "frames", "grund"}``: ``maske`` bool
    (1520, 3040) wie das Kamerabild (True = Drohne) oder None, ``anteil`` je
    Linse der gesperrte Teil des nutzbaren Bildkreises, ``grund`` warum es
    keine Maske gibt.
    """
    stamps = bag.camera_stamps()
    if rec is not None:
        frames = [f for f, _ in bewegte_frames(rec, stamps, von, bis)]
    else:
        frames = list(range(len(stamps)))
    leer = {"maske": None, "anteil": [0.0, 0.0], "frames": len(frames)}
    if len(frames) < MIN_FRAMES:
        return {**leer, "grund": f"nur {len(frames)} Frames mit Bewegung, "
                                 f"mindestens {MIN_FRAMES} nötig"}
    if len(frames) > N_FRAMES:
        frames = [frames[int(k)] for k in np.linspace(0, len(frames) - 1, N_FRAMES).round()]
    n = SPLIT_X // VIERTEL
    grau = np.empty((2, len(frames), n, n), np.float32)
    for k, fidx in enumerate(frames):
        pruefe_abbruch(cancel)
        img = _viertel(bag, int(fidx))
        for li in range(2):
            h = img[:, li * n:(li + 1) * n]
            grau[li, k] = cv2.GaussianBlur(cv2.cvtColor(h, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    nutzbar = _radius_viertel(n) <= min(_CIRCLE_R, _COLOR_RMAX)
    teile, anteil = [], []
    for li in range(2):
        pruefe_abbruch(cancel)
        s = starre_pixel(grau[li])
        teile.append(s)
        anteil.append(float((s & nutzbar).sum()) / float(nutzbar.sum()))
    if max(anteil) > ANTEIL_MAX:
        return {**leer, "frames": len(frames), "anteil": anteil,
                "grund": f"{100.0 * max(anteil):.0f} % des Bildes wirken starr — "
                         "die Drohne stand wohl, die Szene ist von der Drohne "
                         "nicht zu trennen"}
    voll = np.hstack(teile).astype(np.uint8)
    maske = cv2.resize(voll, (voll.shape[1] * VIERTEL, voll.shape[0] * VIERTEL),
                       interpolation=cv2.INTER_NEAREST) > 0
    return {"maske": maske, "anteil": anteil, "frames": len(frames), "grund": None}


def _schluessel(bag, rec, von: int, bis: int | None) -> tuple:
    stamps = bag.camera_stamps()
    pfad = getattr(bag, "bag_path", None) or id(bag)
    if rec is None:
        return (pfad, len(stamps), None, None)
    bis = int(rec.n_scans) if bis is None else int(bis)
    return (pfad, len(stamps), round(float(rec.stamps[von]), 3),
            round(float(rec.stamps[bis - 1]), 3))


def fuer_bag(bag, rec=None, von: int = 0, bis: int | None = None, cancel=None) -> dict:
    """:func:`bestimme`, aber je Bag und Zeitspanne nur einmal je Programmlauf.

    Einfaerben, Extrinsik-Pruefung und Splat desselben Fluges teilen sich so
    eine Bestimmung (je ein paar Sekunden).
    """
    key = _schluessel(bag, rec, von, bis)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    erg = bestimme(bag, rec, von, bis, cancel=cancel)
    with _lock:
        _cache[key] = erg
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return erg


def fuer_teile(rec, teile, cancel=None) -> list[dict]:
    """Je Abschnitt ``(bag, scan_von, scan_bis)`` die Maske seines Bags (:func:`fuer_bag`)."""
    return [fuer_bag(b, rec, int(v), min(int(bis), int(rec.n_scans)), cancel=cancel)
            for b, v, bis in teile]


def haelften(maske: np.ndarray | None) -> tuple:
    """Die Maske als (Linse 0, Linse 1), je (1520, 1520); ohne Maske (None, None)."""
    if maske is None:
        return None, None
    return (np.ascontiguousarray(maske[:, :SPLIT_X]),
            np.ascontiguousarray(maske[:, SPLIT_X:2 * SPLIT_X]))


def vorschau(img_bgr: np.ndarray, maske: np.ndarray | None, lage: dict | None = None,
             nur: int = -1) -> np.ndarray:
    """Kamerabild mit den gesperrten Drohnenteilen magenta, den nutzbaren Kreis gelb.

    ``lage`` aus ``colorizer.linsen_lage``: kopfueber liegende Haelften werden
    aufrecht gedreht und beide Linsen beschriftet (vorne/hinten). ``nur`` 0
    oder 1 dunkelt die Linse ab, die nicht zaehlt.
    """
    from core.colorizer import aufrecht  # noqa: PLC0415 - Kreis colorizer <-> hier
    out = img_bgr.copy()
    if maske is not None:
        out[maske] = (0.4 * out[maske] + 0.6 * np.array([255, 0, 255])).astype(np.uint8)
    r = int(min(_CIRCLE_R, _COLOR_RMAX))
    for li in range(2):
        cv2.circle(out, (int(_CIRCLE_C) + li * SPLIT_X, int(_CIRCLE_C)), r,
                   (0, 255, 255), 2, cv2.LINE_AA)
    if nur in (0, 1):
        sl = slice((1 - nur) * SPLIT_X, (2 - nur) * SPLIT_X)
        out[:, sl] = (out[:, sl] * 0.3).astype(np.uint8)
    if lage is not None:
        out = aufrecht(out, lage["kopfueber"])
        for li in range(2):
            text = f"Linse {li} - {'vorne' if li == lage['vorne'] else 'hinten'}"
            if nur in (0, 1) and li != nur:
                text += " (nicht benutzt)"
            for farbe, dicke in (((0, 0, 0), 8), ((255, 255, 255), 3)):
                cv2.putText(out, text, (li * SPLIT_X + 40, 80), cv2.FONT_HERSHEY_SIMPLEX,
                            2.0, farbe, dicke, cv2.LINE_AA)
    return out


# ================================================================ Selbsttest

if __name__ == "__main__":
    rng = np.random.default_rng(0)
    H, W = 1520, 2 * SPLIT_X

    def szene() -> np.ndarray:
        """Grobkoerniges Zufallsbild, je Aufruf ein anderes (die Drohne fliegt)."""
        g = rng.uniform(0, 255, (H // 16, W // 16)).astype(np.float32)
        return cv2.resize(g, (W, H), interpolation=cv2.INTER_CUBIC)

    # Drohnenteil in Linse 0 am Rand des Bildkreises: Streifen mit Struktur,
    # dazu ein schwarzes, flaches Motorgehaeuse darin
    yy, xx = np.mgrid[0:H, 0:W]
    teil = (xx >= 120) & (xx < 320) & (yy >= 620) & (yy < 820)
    motor = (xx >= 180) & (xx < 260) & (yy >= 680) & (yy < 760)
    muster = (128 + 90 * np.sin(xx / 7.0) * np.cos(yy / 11.0)).astype(np.float32)

    class _Bag:
        """Bag-Ersatz: Frames aus einer Funktion, kein JPEG."""
        def __init__(self, n, bild):
            self._n, self._bild = n, bild

        def camera_stamps(self):
            return np.arange(self._n) * 0.05

        def read_camera(self, i):
            return self._bild(i)

    def flug(i: int) -> np.ndarray:
        g = szene()
        # die Sonne steht mal so, mal so: Helligkeit des Teils wechselt stark
        g[teil] = np.clip(muster[teil] * rng.uniform(0.4, 1.4), 0, 255)
        g[motor] = 4.0 + rng.normal(0, 1.5, int(motor.sum()))
        return np.repeat(np.clip(g, 0, 255).astype(np.uint8)[..., None], 3, axis=2)

    e = bestimme(_Bag(60, flug))
    assert e["maske"] is not None, e["grund"]
    m = e["maske"]
    r0 = np.hypot(xx - _CIRCLE_C, yy - _CIRCLE_C)
    innen = (xx < SPLIT_X) & (r0 <= _COLOR_RMAX)
    getroffen = float(m[teil & innen].mean())
    rand = cv2.dilate(teil.astype(np.uint8), _ellipse(40)) > 0
    daneben = float(m[~rand & innen].mean())
    print(f"== Test 1: Drohnenteil zu {getroffen * 100:.1f} % gesperrt (Motor "
          f"{m[motor].mean() * 100:.0f} %), daneben {daneben * 100:.2f} %, "
          f"Linse 1 {e['anteil'][1] * 100:.2f} %")
    assert getroffen > 0.95 and m[motor].all(), getroffen
    assert daneben < 0.002 and e["anteil"][1] < 0.002, (daneben, e["anteil"])
    l0, l1 = haelften(m)
    assert l0.shape == l1.shape == (H, SPLIT_X) and haelften(None) == (None, None)

    still = flug(0)
    e = bestimme(_Bag(60, lambda i: still))
    assert e["maske"] is None and "stand" in e["grund"], e
    print(f"== Test 2: stehende Drohne -> keine Maske ({e['grund']})")

    e = bestimme(_Bag(MIN_FRAMES - 1, flug))
    assert e["maske"] is None and e["frames"] == MIN_FRAMES - 1, e
    print(f"== Test 3: {MIN_FRAMES - 1} Frames -> keine Maske ({e['grund']})")

    b = _Bag(30, flug)
    assert fuer_bag(b) is fuer_bag(b), "Zwischenspeicher greift nicht"
    v = vorschau(flug(0), m)
    assert v.shape == (H, W, 3) and v[700, 200, 1] < 10 < 150 < v[700, 200, 0], v[700, 200]
    v = vorschau(flug(0), m, {"vorne": 1, "hinten": 0, "kopfueber": (True, False)})
    # Linse 0 gedreht: das Motorgehaeuse liegt jetzt punktgespiegelt um ihre Mitte
    assert v[H - 1 - 700, SPLIT_X - 1 - 200, 1] < 10 < 150 < v[H - 1 - 700, SPLIT_X - 1 - 200, 0]
    v = vorschau(flug(0), m, nur=1)
    assert v[700, 200].max() < 255 * 0.3 + 1, "nicht benutzte Linse nicht abgedunkelt"
    print("== Test 4: Zwischenspeicher und Vorschau (gedreht, abgedunkelt)")
    print("drohnenmaske SELFTEST OK")
