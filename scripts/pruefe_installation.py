#!/usr/bin/env python3
"""Prueft, ob alles fuer Super360 Studio da ist, und sagt, was fehlt.

    python3 scripts/pruefe_installation.py

Getrennt nach PFLICHT (ohne startet die App nicht oder kann nichts laden) und
den Teilen, die nur einzelne Schritte brauchen. Aendert nichts; nachgeruestet
wird mit ./installieren.sh (Schalter je Teil in den Hinweisen).
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys

HOME = os.path.expanduser("~")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ergebnis = {"pflicht": 0, "optional": 0}


def zeile(ok: bool, was: str, hinweis: str = "", pflicht: bool = True) -> None:
    zeichen = "OK  " if ok else ("FEHLT" if pflicht else "fehlt")
    print(f"  [{zeichen}] {was}" + (f"  —  {hinweis}" if (hinweis and not ok) else ""))
    if not ok:
        ergebnis["pflicht" if pflicht else "optional"] += 1


def modul(name: str, paket: str, pflicht: bool = True, wofuer: str = "") -> None:
    try:
        m = importlib.import_module(name)
        v = getattr(m, "__version__", "")
        if not v:
            try:
                from importlib.metadata import version
                v = version(paket.split()[-1] if paket.startswith("pip:") else name)
            except Exception:  # noqa: BLE001
                v = ""
        if name == "vtk":
            v = m.vtkVersion.GetVTKVersion()
        if name == "PyQt5":
            from PyQt5.QtCore import PYQT_VERSION_STR
            v = PYQT_VERSION_STR
        zeile(True, f"{name} {v}".strip())
    except Exception as exc:  # noqa: BLE001
        zeile(False, f"{name}{' (' + wofuer + ')' if wofuer else ''}",
              f"{paket}  [{type(exc).__name__}]", pflicht)


print(f"Python {sys.version.split()[0]} ({sys.executable})")
if sys.version_info[:2] not in ((3, 10), (3, 12)):
    print("  Hinweis: getestet mit Python 3.10 (Ubuntu 22.04, ROS 2 Humble) "
          "und 3.12 (Ubuntu 24.04, ROS 2 Jazzy).")

print("\nPflicht — ohne startet die App nicht:")
modul("PyQt5", "./installieren.sh (apt: python3-pyqt5 python3-pyqt5.qtopengl)")
modul("vtk", "./installieren.sh (apt: python3-vtk9)")
for name, paket in (("numpy", "pip"), ("scipy", "pip"), ("cv2", "pip: opencv-python"),
                    ("open3d", "pip"), ("rosbags", "pip"), ("PIL", "pip: Pillow"),
                    ("laspy", "pip"), ("pyproj", "pip")):
    modul(name, f"./installieren.sh (pip, requirements.txt: {paket})")
try:
    from rosbags.typesys import Stores, get_typestore  # noqa: F401
    zeile(True, "rosbags mit get_typestore/Stores (ab 0.10)")
except Exception:  # noqa: BLE001
    zeile(False, "rosbags zu alt", "./installieren.sh (pip: 'rosbags>=0.10,<0.11')")

print("\nOptional:")
modul("qdarktheme", "./installieren.sh (pip: pyqtdarktheme)", False, "dunkles Theme")

# Dieselben Orte wie die App (core.installation); ohne die Python-Pakete
# laedt das Modul nicht, dann gelten die Orte hier.
sys.path.insert(0, ROOT)
try:
    from core import installation
except Exception:  # noqa: BLE001
    installation = None

print("\nMäander-Einfärbung (DJI-Kartierungsflug):")
if installation:
    da = installation.pipeline_ort()
else:
    pcm = (os.path.join(HOME, "PointCloudMerger"), os.path.join(ROOT, "..", "PointCloudMerger"))
    da = next((p for p in pcm if os.path.isdir(os.path.join(p, "colorize_pipeline"))), None)
zeile(bool(da), f"PointCloudMerger/colorize_pipeline{' in ' + os.path.abspath(da) if da else ''}",
      "git clone git@github.com:LenaKremer98/PointCloudMerger.git ~/PointCloudMerger", False)
zeile(bool(shutil.which("exiftool")), "exiftool (Geotags schneller; ohne liest Pillow)",
      "./installieren.sh --colmap", False)
colmap = None
if da:
    # Nur sfm laden (reine Standardbibliothek): fehlt PIL oder scipy, soll
    # diese Zeile trotzdem den pycolmap-Interpreter zeigen.
    sys.path.insert(0, os.path.abspath(da))
    try:
        from colorize_pipeline import sfm
        # wie core.meander.find_colmap_python: die Variable geht vor
        vorgabe = os.environ.get("SUPER360_COLMAP_PYTHON", "")
        colmap = vorgabe if vorgabe and sfm.has_pycolmap(vorgabe) else sfm.find_python()
    except Exception:  # noqa: BLE001
        colmap = None
zeile(bool(colmap), f"Interpreter mit pycolmap{': ' + colmap if colmap else ''} "
      "(nur für eine neue COLMAP-Rekonstruktion)",
      "./installieren.sh --colmap", False)

print("\nGaussian Splat (Einfärbung über alle Bilder zugleich, braucht eine NVIDIA-GPU):")
try:
    from core import splat as splat_mod
    py, info = splat_mod.find_splat_python()
except Exception as exc:  # noqa: BLE001
    py, info = None, {"fehler": f"{type(exc).__name__}: {exc}"}
zeile(bool(py), f"Interpreter mit torch und gsplat{': ' + py if py else ''}",
      "./installieren.sh --splat (oder SUPER360_SPLAT_PYTHON setzen)", False)
if py:
    gpu = f" {info['gpu']} ({info['vram_gb']} GB)" if info.get("cuda") else ""
    zeile(bool(info.get("cuda")), f"CUDA-GPU{gpu}", splat_mod.hinweis(info) or "", False)

from core import ros_umgebung  # noqa: E402

ros_name = ros_umgebung.distro() or ros_umgebung.passende_distro()
ros_setup = ros_umgebung.setup_bash() or f"/opt/ros/{ros_name}/setup.bash"
WS_LIVOX, WS_FASTLIO, WS_EPIC = (ros_umgebung.workspace(n)
                                 for n in ("ws_livox", "fastlio2_ws", "EPIC_ros2"))
print(f"\nKarte berechnen (FAST-LIO2, braucht ROS 2 {ros_name.capitalize()}):")
for pfad, hinweis in (
        (ros_setup, "./installieren.sh --ros"),
        (f"{WS_LIVOX}/install/setup.bash", "./installieren.sh --ros"),
        (f"{WS_FASTLIO}/install/setup.bash", "./installieren.sh --ros"),
        (f"{WS_FASTLIO}/install/fast_lio/share/fast_lio/config/whs_dense.yaml",
         "./installieren.sh --ros (kopiert config/fastlio/whs_dense.yaml und baut neu)")):
    zeile(os.path.exists(pfad), pfad.replace(HOME, "~"), hinweis, False)
if os.path.exists(ros_setup):
    r = subprocess.run(["bash", "-c", f"source {ros_setup} && command -v ros2"],
                       capture_output=True, text=True)
    zeile(r.returncode == 0, "ros2 im ROS-Environment", "ROS-Installation prüfen", False)
zeile(os.path.exists(f"{WS_EPIC}/install/setup.bash"),
      f"{WS_EPIC.replace(HOME, '~')} (nur RViz-Wiedergabe: traj_utils/quadrotor_msgs)",
      "", False)

print("\nTests (optional):")
zeile(bool(shutil.which("xvfb-run")), "xvfb-run (GUI-Tests ohne Bildschirm)",
      "sudo apt install xvfb", False)

if installation:
    # Was die App daraus macht: fehlende Teile sperren ihre Befehle (grau, mit
    # „mit ./installieren.sh nachrüsten“ im Tooltip).
    print("\nIn der App (Werkzeuge → Installierte Teile prüfen):")
    for teil, vorhanden in installation.erkennen().items():
        print(f"  [{'OK  ' if vorhanden else 'fehlt'}] {installation.TEILE[teil]}")

print()
if ergebnis["pflicht"]:
    print(f"{ergebnis['pflicht']} Pflichtteil(e) fehlen — erst installieren, dann ./run_gui.sh")
    sys.exit(1)
print("Pflicht erfüllt — ./run_gui.sh startet die App."
      + (f" {ergebnis['optional']} optionale(r) Teil(e) fehlen, s. oben."
         if ergebnis["optional"] else ""))
