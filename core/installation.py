"""Welche nachrüstbaren Teile installiert sind.

Die App startet ohne sie; es fehlen dann nur die Befehle, die sie brauchen
(s. ``ui.menubar``: ``braucht`` nennt die Teile, ``schalte`` graut die Befehle
mit dem Grund im Tooltip). Nachgerüstet wird mit ``./installieren.sh``.

:data:`TEILE` nennt sie mit dem Namen, den die Oberfläche zeigt.
:func:`erkennen` schaut nur auf Dateien und Pfade, damit der Start nichts
kostet; ob ein Interpreter wirklich rechnet (torch, CUDA), prüft erst
„GPU und Interpreter prüfen“ (``core.splat.find_splat_python``), ob pycolmap
lädt, die Pipeline selbst (``core.meander.find_colmap_python``).

Für Tests und Proben legt :data:`VARIABLE` das Ergebnis fest, unabhängig vom
Rechner: ``alle``, ``keine`` oder die vorhandenen Teile mit Komma getrennt
(``ros,splat``). Ein unbekannter Name ist ein ValueError.

Qt-frei.
"""
from __future__ import annotations

import glob
import importlib.util
import os
import shutil
import sys

from core import meander as meander_mod
from core import ros_umgebung
from core import splat as splat_mod

VARIABLE = "SUPER360_TEILE"

#: Schlüssel -> Name in der Oberfläche, in der Folge der Meldungen
TEILE = {
    "ros": f"ROS 2 {ros_umgebung.passende_distro().capitalize()} mit FAST-LIO",
    "maeander": "Mäander-Pipeline (PointCloudMerger)",
    "colmap": "pycolmap für ein neues COLMAP-Modell",
    "splat": "Splat-Interpreter (torch und gsplat)",
    "cloudcompare": "CloudCompare",
}

#: Wie ``core.mesh.find_cloudcompare`` sucht: Programme im PATH, das Flatpak
CLOUDCOMPARE_PROGRAMME = ("CloudCompare", "cloudcompare.CloudCompare", "cloudcompare")
CLOUDCOMPARE_FLATPAK = (
    os.path.expanduser("~/.local/share/flatpak/app/org.cloudcompare.CloudCompare"),
    "/var/lib/flatpak/app/org.cloudcompare.CloudCompare",
)


def ros_setups() -> tuple:
    """Was ``core.fastlio_runner`` (Karte berechnen) nacheinander sourct; die
    RViz-Wiedergabe braucht die ersten beiden davon. Distribution (Humble oder
    Jazzy) und Workspaces (``SUPER360_ROS_WS``) erkennt ``core.ros_umgebung``,
    bei jedem Aufruf neu, damit „Installierte Teile prüfen“ ein nachgerüstetes
    ROS sieht."""
    return (
        ros_umgebung.setup_bash() or "",
        os.path.join(ros_umgebung.workspace("ws_livox"), "install", "setup.bash"),
        os.path.join(ros_umgebung.workspace("fastlio2_ws"), "install", "setup.bash"),
    )


def ros_da(setups=None) -> bool:
    if setups is None:
        setups = ros_setups()
    return all(p and os.path.isfile(p) for p in setups)


def pipeline_ort(kandidaten=meander_mod.PIPELINE_CANDIDATES) -> str | None:
    """Wurzel des Nachbarrepos mit ``colorize_pipeline``, wie ``find_pipeline`` sie wählt."""
    for root in kandidaten:
        root = os.path.abspath(root)
        if os.path.isdir(os.path.join(root, "colorize_pipeline")):
            return root
    return None


def hat_pakete(python: str, *namen: str) -> bool:
    """Liegen die Pakete ``namen`` bei diesem Interpreter? Ohne ihn zu starten.

    Der eigene Interpreter fragt seinen Importpfad, jeder andere schaut in
    ``<prefix>/lib/python3*/site-packages`` (venv, conda) bzw. dist-packages.
    """
    if not python or not os.path.isfile(python):
        return False
    if os.path.abspath(python) == os.path.abspath(sys.executable):
        return all(importlib.util.find_spec(n) is not None for n in namen)
    prefix = os.path.dirname(os.path.dirname(os.path.abspath(python)))
    orte = glob.glob(os.path.join(prefix, "lib", "python3*", "*-packages"))
    return all(any(glob.glob(os.path.join(ort, muster))
                   for ort in orte for muster in (n, n + ".*", n + "-*.dist-info"))
               for n in namen)


def colmap_kandidaten(wurzel: str) -> list:
    """Interpreter, unter denen die Pipeline pycolmap sucht (``sfm.find_python``);
    ``SUPER360_COLMAP_PYTHON`` zuerst, wie ``core.meander.find_colmap_python``."""
    vorgabe = [p for p in (os.environ.get("SUPER360_COLMAP_PYTHON", ""),) if p]
    if wurzel not in sys.path:
        sys.path.insert(0, wurzel)
    try:
        from colorize_pipeline import sfm  # noqa: PLC0415
        return vorgabe + list(sfm._KANDIDATEN)
    except Exception:  # noqa: BLE001
        return vorgabe + [sys.executable]


def colmap_da(wurzel: str | None) -> bool:
    if wurzel is None:
        return False
    return any(hat_pakete(p, "pycolmap") for p in colmap_kandidaten(wurzel))


def splat_da(kandidaten=splat_mod.PYTHON_KANDIDATEN) -> bool:
    return any(hat_pakete(p, "torch", "gsplat") for p in kandidaten if p)


def cloudcompare_da(programme=CLOUDCOMPARE_PROGRAMME,
                    flatpak=CLOUDCOMPARE_FLATPAK) -> bool:
    if os.environ.get("SUPER360_CLOUDCOMPARE", "").strip():
        return True
    if any(shutil.which(p) for p in programme):
        return True
    return bool(shutil.which("flatpak")) and any(os.path.isdir(p) for p in flatpak)


def festgelegt(wert: str) -> dict:
    """Ergebnis aus dem Wert von :data:`VARIABLE`."""
    wert = wert.strip()
    if wert == "alle":
        return {t: True for t in TEILE}
    if wert == "keine":
        return {t: False for t in TEILE}
    da = {t.strip() for t in wert.split(",") if t.strip()}
    fremd = sorted(da - set(TEILE))
    if fremd:
        raise ValueError(f"{VARIABLE}: unbekannte Teile {', '.join(fremd)}; erlaubt sind "
                         f"alle, keine oder aus {', '.join(TEILE)}")
    return {t: t in da for t in TEILE}


def erkennen() -> dict:
    """{Schlüssel aus TEILE: installiert?}, festgelegt über :data:`VARIABLE`."""
    wert = os.environ.get(VARIABLE, "")
    if wert.strip():
        return festgelegt(wert)
    wurzel = pipeline_ort()
    return {
        "ros": ros_da(),
        "maeander": wurzel is not None,
        "colmap": colmap_da(wurzel),
        "splat": splat_da(),
        "cloudcompare": cloudcompare_da(),
    }


if __name__ == "__main__":
    import time

    OUT = "/tmp/super360_modtests/installation"
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)

    def datei(*teile: str) -> str:
        p = os.path.join(OUT, *teile)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
        return p

    # ROS: alle drei Setups, eines weniger reicht nicht
    setups = tuple(datei("ros", n, "setup.bash") for n in ("humble", "livox", "fastlio"))
    assert ros_da(setups)
    assert not ros_da(setups + (os.path.join(OUT, "ros", "fehlt", "setup.bash"),))
    assert not ros_da(("",) + setups[1:]), "ohne ROS-Distribution"
    # Distribution und Workspaces aus core.ros_umgebung (Jazzy wie Humble)
    alt_ws = os.environ.get("SUPER360_ROS_WS")
    try:
        os.environ["SUPER360_ROS_WS"] = os.path.join(OUT, "ws")
        assert ros_setups()[1:] == tuple(
            os.path.join(OUT, "ws", n, "install", "setup.bash")
            for n in ("ws_livox", "fastlio2_ws"))
        assert ros_setups()[0] == (ros_umgebung.setup_bash() or "")
    finally:
        if alt_ws is None:
            os.environ.pop("SUPER360_ROS_WS", None)
        else:
            os.environ["SUPER360_ROS_WS"] = alt_ws

    # Pipeline: der erste Kandidat mit colorize_pipeline gewinnt
    leer = os.path.join(OUT, "leer")
    os.makedirs(leer)
    pcm = os.path.join(OUT, "pcm")
    assert pipeline_ort((leer, pcm)) is None
    datei("pcm", "colorize_pipeline", "__init__.py")
    assert pipeline_ort((leer, pcm)) == pcm
    assert colmap_da(None) is False

    # Pakete eines fremden Interpreters: Ordner, Erweiterungsmodul oder dist-info
    venv = os.path.join(OUT, "venv")
    py = datei("venv", "bin", "python")
    site = os.path.join(venv, "lib", "python3.10", "site-packages")
    os.makedirs(site)
    assert not hat_pakete(py, "torch") and not splat_da(("", py))
    os.makedirs(os.path.join(site, "torch"))
    assert hat_pakete(py, "torch") and not hat_pakete(py, "torch", "gsplat")
    datei("venv", "lib", "python3.10", "site-packages", "gsplat-1.5.3.dist-info", "METADATA")
    assert hat_pakete(py, "torch", "gsplat") and splat_da(("", py))
    datei("venv", "lib", "python3.10", "site-packages", "pycolmap.cpython-310-x86_64-linux-gnu.so")
    assert hat_pakete(py, "pycolmap")
    alt_colmap = os.environ.get("SUPER360_COLMAP_PYTHON")
    try:
        os.environ["SUPER360_COLMAP_PYTHON"] = py
        assert colmap_kandidaten(pcm)[0] == py and colmap_da(pcm), "Variable geht vor"
    finally:
        if alt_colmap is None:
            os.environ.pop("SUPER360_COLMAP_PYTHON", None)
        else:
            os.environ["SUPER360_COLMAP_PYTHON"] = alt_colmap
        # die leere Test-Pipeline darf die echte unten nicht verdecken
        sys.path.remove(pcm)
        for name in [m for m in sys.modules if m.split(".")[0] == "colorize_pipeline"]:
            del sys.modules[name]
    assert not hat_pakete(os.path.join(OUT, "venv", "bin", "python9"), "torch")
    assert not hat_pakete("", "torch")
    # der eigene Interpreter fragt seinen Importpfad
    assert hat_pakete(sys.executable, "json") and not hat_pakete(sys.executable, "gibt_es_nicht_42")

    # CloudCompare: eigener Befehl, Programm im PATH, Flatpak-Ordner
    alt = {k: os.environ.get(k) for k in ("SUPER360_CLOUDCOMPARE", "PATH", VARIABLE)}
    try:
        os.environ.pop("SUPER360_CLOUDCOMPARE", None)
        bin_ = os.path.join(OUT, "bin")
        os.makedirs(bin_)
        os.environ["PATH"] = bin_
        flatpak_app = os.path.join(OUT, "flatpak", "app", "org.cloudcompare.CloudCompare")
        assert not cloudcompare_da(flatpak=(flatpak_app,))
        os.makedirs(flatpak_app)
        assert not cloudcompare_da(flatpak=(flatpak_app,)), "ohne flatpak im PATH"
        for name in ("flatpak", "CloudCompare"):
            p = datei("bin", name)
            os.chmod(p, 0o755)
            assert cloudcompare_da(flatpak=(flatpak_app,)), name
            os.remove(p)
        assert not cloudcompare_da(flatpak=(flatpak_app,))
        os.environ["SUPER360_CLOUDCOMPARE"] = "meinCC --x"
        assert cloudcompare_da(flatpak=())
    finally:
        for k, v in alt.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # festlegen über die Umgebung
    assert festgelegt("alle") == {t: True for t in TEILE}
    assert festgelegt(" keine ") == {t: False for t in TEILE}
    assert festgelegt("ros, splat") == {"ros": True, "maeander": False, "colmap": False,
                                        "splat": True, "cloudcompare": False}
    try:
        festgelegt("ros,rviz")
    except ValueError as exc:
        assert "rviz" in str(exc) and VARIABLE in str(exc), exc
    else:
        raise AssertionError("unbekanntes Teil nicht abgewiesen")
    try:
        for wert, soll in (("alle", True), ("keine", False)):
            os.environ[VARIABLE] = wert
            assert erkennen() == {t: soll for t in TEILE}, wert
        os.environ[VARIABLE] = "  "
        assert set(erkennen()) == set(TEILE)    # leer heißt: auf dem Rechner nachsehen
    finally:
        if alt[VARIABLE] is None:
            os.environ.pop(VARIABLE, None)
        else:
            os.environ[VARIABLE] = alt[VARIABLE]
    t0 = time.perf_counter()
    echt = erkennen()
    dauer = time.perf_counter() - t0
    assert set(echt) == set(TEILE) and all(isinstance(v, bool) for v in echt.values())
    shutil.rmtree(OUT)
    print("installation SELFTEST OK: auf diesem Rechner "
          + ", ".join(f"{t} {'ja' if v else 'nein'}" for t, v in echt.items())
          + f" ({dauer * 1000:.0f} ms)")
