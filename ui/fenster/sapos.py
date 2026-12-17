"""SAPOS NRW (Mixin des Hauptfensters): Zugangsdaten und Nachrechnen (PPK).

Werkzeuge ▸ SAPOS-Zugang und der Knopf „SAPOS-Zugangsdaten …“ im Reiter GPS
öffnen den Dialog (ui/sapos_dialog.py); die Daten liegen app-weit über
core.sapos, nicht im Projekt.

„Mit SAPOS nachrechnen (PPK)“ im Reiter GPS rechnet im Arbeiter (core/ppk.py)
und speichert das Ergebnis im Projekt unter ``ppk/``; beim nächsten Öffnen wird
es wieder angewandt. Der Haken „Nachgerechnete Positionen verwenden“ schaltet
zwischen den nachgerechneten Fixen und den Originalfixen des Empfängers
(``_fixes_roh``) um. Jede Umschaltung bewertet die Fixe neu und verwirft
Georeferenz und Luftbild, die zu den alten gehörten.

Schreibt am Hauptfenster: _fixes, _fixes_roh, _ppk, _quality.
"""
from __future__ import annotations

import os

from core import georef
from core import ppk as ppk_mod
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

    # ================================================================== PPK

    def _ppk_freigabe(self) -> None:
        """Knopf „Mit SAPOS nachrechnen“ freigeben oder sagen, was fehlt."""
        info = self._bag_info
        if self._bag is None:
            grund = "Erst ein Rosbag öffnen."
        elif info is None or info.gps_ubx_topic is None:
            grund = "Das Bag hat keine Rohdaten eines u-blox-Empfängers (…/ubx)."
        elif self._rec is None:
            grund = "Erst die Karte berechnen oder ein Projekt öffnen."
        elif ppk_mod.werkzeuge() is None:
            grund = "RTKLIB fehlt (convbin, rnx2rtkp) — s. README, Abschnitt PPK."
        elif self._busy:
            grund = "Gesperrt, solange ein Schritt läuft."
        else:
            grund = ""
        self._gps_panel.set_ppk_moeglich(not grund, grund)

    def _on_ppk_gewuenscht(self) -> None:
        if self._bag is None or self._rec is None or self._project is None:
            self._show_error("PPK", "Erst ein Bag öffnen und die Karte berechnen.")
            return
        bag, rec = self._bag, self._rec
        fixes = list(self._fixes_roh if self._fixes_roh is not None else self._fixes or [])
        ppk_dir = os.path.join(self._project.dir, "ppk")
        sapos_dir = os.path.join(self._project.cache_root, "sapos")

        def job(progress_cb, cancel, log_cb):
            return ppk_mod.rechne(bag, fixes, rec, ppk_dir, sapos_dir,
                                  progress_cb=progress_cb, cancel=cancel)

        self._start_worker("GPS mit SAPOS nachrechnen (PPK) …", job, self._on_ppk_fertig)

    def _on_ppk_fertig(self, erg) -> None:
        self._ppk = erg
        for zeile in erg.bericht():
            self._log(zeile)
        self._ppk_anwenden(True)

    def _on_ppk_umgeschaltet(self, an: bool) -> None:
        self._ppk_anwenden(an)
        self._log("GPS: " + ("nachgerechnete Positionen (PPK) verwendet." if an else
                             "Originalfixe des Empfängers verwendet."))

    def _ppk_anwenden(self, an: bool) -> None:
        roh = self._fixes_roh if self._fixes_roh is not None else self._fixes
        if roh is None:
            return
        self._fixes_roh = roh
        self._fixes = (ppk_mod.wende_an(roh, self._ppk.epochen)
                       if an and self._ppk is not None else roh)
        self._quality = georef.assess(self._fixes)
        self._georef_setzen(None)          # gehörte zu den bisherigen Fixen
        self._gps_panel.set_quality(self._quality, self._fixes, self._rec)
        self._gps_panel.set_ppk(self._ppk, an)

    def _ppk_vergessen(self) -> None:
        self._ppk = None
        self._fixes_roh = None
        self._gps_panel.set_ppk(None, False)

    def _ppk_aus_projekt(self) -> None:
        """Nach dem Öffnen: ein im Projekt gespeichertes PPK-Ergebnis anwenden."""
        self._ppk_vergessen()
        if self._project is None or not self._fixes:
            return
        try:
            erg = ppk_mod.laden(os.path.join(self._project.dir, "ppk"))
        except RuntimeError as exc:
            self._log(f"WARNUNG: {exc}")
            return
        if erg is None:
            return
        self._ppk = erg
        self._ppk_anwenden(True)
        self._log(f"GPS: nachgerechnete Positionen (PPK gegen {erg.station}) aus dem "
                  f"Projekt angewandt, {erg.n_uebernommen} Fixe.")
