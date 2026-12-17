"""SAPOS NRW (Mixin des Hauptfensters): Zugangsdaten hinterlegen.

Werkzeuge ▸ SAPOS-Zugang und der Knopf „SAPOS-Zugangsdaten …“ im Reiter GPS
öffnen den Dialog (ui/sapos_dialog.py); die Daten liegen app-weit über
core.sapos, nicht im Projekt.

Schreibt am Hauptfenster: nichts.
"""
from __future__ import annotations

from core import sapos as sapos_mod
from ui.sapos_dialog import SaposZugangDialog


class SaposMixin:
    def _on_sapos_zugang(self) -> None:
        dlg = SaposZugangDialog(self)
        dlg.exec_()
        if dlg.ergebnis == "gespeichert":
            self._log(f"SAPOS-Zugang hinterlegt in {sapos_mod.zugang_datei()} "
                      "(nur für dich lesbar).")
        elif dlg.ergebnis == "geloescht":
            self._log("SAPOS-Zugang gelöscht.")
        self._gps_panel.zeige_sapos_zugang()
