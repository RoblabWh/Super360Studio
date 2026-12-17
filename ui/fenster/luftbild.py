"""Luftbild unter der Karte (Mixin des Hauptfensters).

Der Knopf im Reiter GPS stößt es an; core/luftbild.py wählt die drei besten
GPS-Fixe, richtet aus, verfeinert an ALKIS und nDOM (core/karte.py), lädt das
Luftbild in den Projektordner ``luftbild/`` und rechnet seine Ecken im
Weltsystem. Gezeigt wird es in der 3D-Ansicht, der Bericht steht im Reiter GPS
und im Protokoll. Die Lage wird zugleich die Georeferenz des LAS-Exports.

Schreibt am Hauptfenster: _georef (über _georef_setzen).
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from core import luftbild as luftbild_mod


class LuftbildMixin:
    def _on_luftbild_gewuenscht(self) -> None:
        if self._rec is None or self._world is None or self._project is None:
            self._show_error("Luftbild", "Zuerst die Karte berechnen oder ein Projekt öffnen.")
            return
        if not self._fixes:
            self._show_error("Luftbild", "Dieses Bag enthält keine GPS-Fixe.")
            return
        rec, fixes, welt = self._rec, list(self._fixes), self._world
        ziel = os.path.join(self._project.dir, "luftbild")

        def job(progress_cb, cancel, log_cb):
            return luftbild_mod.berechne(rec, fixes, welt, ziel,
                                         progress_cb=progress_cb, cancel=cancel)

        self._start_worker("Luftbild an GPS ausrichten …", job, self._on_luftbild_fertig)

    def _on_luftbild_fertig(self, erg) -> None:
        rgb = cv2.cvtColor(erg.bild, cv2.COLOR_BGR2RGB)
        marken = np.array([f.lio for f in erg.lage.fixe])
        self._cloud_view.set_luftbild(rgb, erg.ecken, marken)
        self._gps_panel.set_luftbild(erg)
        for zeile in erg.bericht():
            self._log(zeile)
        # Gilt auch für den LAS-Export (ETRS89/UTM 32N)
        self._georef_setzen(luftbild_mod.als_georef(erg.lage))
        quelle = ("an der Karte ausgerichtet" if erg.lage.an_karte()
                  else "aus den GPS-Fixen")
        self._log(f"Georeferenz für den LAS-Export aus der Luftbild-Lage ({quelle}), "
                  f"EPSG:{luftbild_mod.EPSG_BILD}.")
        self._tabs.setCurrentIndex(0)      # 3D-Karte

    def _on_luftbild_verworfen(self) -> None:
        self._cloud_view.set_luftbild(None)
