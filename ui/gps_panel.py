"""GpsPanel: GPS-Qualitätsbericht (Ampel, Kennzahlen, Gründe) + Georeferenzierung.

Abschnitt „GPS verbessern (SAPOS NRW)“: „Mit SAPOS nachrechnen (PPK)“ meldet
``ppkGewuenscht``, der Haken „Nachgerechnete Positionen verwenden“
``ppkUmgeschaltet``; gerechnet und umgeschaltet wird im Hauptfenster
(ui/fenster/sapos.py, core/ppk.py), das Ergebnis zeigt :meth:`GpsPanel.set_ppk`,
die Freigabe :meth:`GpsPanel.set_ppk_moeglich`. Darunter, ob SAPOS-Zugangsdaten
hinterlegt sind; „SAPOS-Zugangsdaten …“ meldet ``saposZugangGewuenscht``.

Darunter der Abschnitt Luftbild: der Knopf meldet nur den Wunsch
(``luftbildGewuenscht``), gerechnet wird im Arbeiter des Hauptfensters
(core/luftbild.py); das Ergebnis zeigt :meth:`GpsPanel.set_luftbild`. Neue
Daten (``set_quality``) verwerfen ein gezeigtes Luftbild und melden das mit
``luftbildVerworfen``.
"""
from __future__ import annotations

from typing import Optional, Sequence

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

try:
    from core import georef, sapos
except ImportError:  # direkter Skript-Start (Selbsttest): Paketwurzel nachrüsten
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import georef, sapos

_DOT_COLORS = {"rot": "#e53935", "gelb": "#fdd835", "gruen": "#43a047",
               "grau": "#757575"}
#: Kurznamen der fix_type-Werte für das Histogramm
_FIX_KURZ = {ft: kurz for ft, (kurz, _lang) in georef.FIX_TYPE_TEXT.items()}


class _AlignWorker(QThread):
    """Kleiner lokaler Worker: führt georef.align im Hintergrund aus."""

    progressed = pyqtSignal(float, str)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, rec, fixes, quality, parent: QWidget | None = None):
        super().__init__(parent)
        self._rec, self._fixes, self._quality = rec, fixes, quality

    def run(self) -> None:
        try:
            result = georef.align(
                self._rec, self._fixes, self._quality,
                progress_cb=lambda f, m: self.progressed.emit(f, m))
            self.succeeded.emit(result)
        except Exception as exc:  # noqa: BLE001 — UI zeigt die Meldung
            self.failed.emit(str(exc))


class GpsPanel(QWidget):
    """Zeigt GpsQuality + startet die Georeferenzierung (QThread-Worker)."""

    georefReady = pyqtSignal(object)  # GeorefResult
    luftbildGewuenscht = pyqtSignal()
    luftbildVerworfen = pyqtSignal()
    saposZugangGewuenscht = pyqtSignal()
    ppkGewuenscht = pyqtSignal()
    ppkUmgeschaltet = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._quality: Optional[georef.GpsQuality] = None
        self._fixes: Optional[Sequence] = None
        self._recording = None
        self._worker: Optional[_AlignWorker] = None
        # Generationszähler: jede set_quality-Übergabe entwertet Ergebnisse
        # noch laufender Align-Worker (verhindert Bag-übergreifend veraltete
        # Georeferenzierungen).
        self._gen = 0

        # Alles in einem Rollbereich: mit Ergebnis und Luftbild ist der Reiter
        # höher als manches Fenster, gedrückt würden die Abschnitte überlappen
        aussen = QVBoxLayout(self)
        aussen.setContentsMargins(0, 0, 0, 0)
        rollen = QScrollArea(self)
        rollen.setWidgetResizable(True)
        rollen.setFrameShape(QFrame.NoFrame)
        inhalt = QWidget(rollen)
        rollen.setWidget(inhalt)
        aussen.addWidget(rollen)
        root = QVBoxLayout(inhalt)
        root.setSpacing(10)

        # Ampel
        head = QHBoxLayout()
        self._dot = QLabel()
        self._dot.setFixedSize(22, 22)
        self._status_lbl = QLabel("Keine GPS-Daten geladen")
        self._status_lbl.setStyleSheet("font-weight: bold;")
        head.addWidget(self._dot)
        head.addWidget(self._status_lbl, 1)
        root.addLayout(head)
        self._set_dot("grau")

        # Kennzahlen
        metrics_box = QGroupBox("Kennzahlen")
        form = QFormLayout(metrics_box)
        self._lbl_total = QLabel("–")
        self._lbl_good = QLabel("–")
        self._lbl_hist = QLabel("–")
        self._lbl_hist.setWordWrap(True)
        self._lbl_sats = QLabel("–")
        self._lbl_eph = QLabel("–")
        self._lbl_baseline = QLabel("–")
        form.addRow("Fixe gesamt:", self._lbl_total)
        form.addRow("Gute Fixe:", self._lbl_good)
        form.addRow("fix_type-Histogramm:", self._lbl_hist)
        form.addRow("Satelliten (Median):", self._lbl_sats)
        form.addRow("eph (Median):", self._lbl_eph)
        form.addRow("Baseline:", self._lbl_baseline)
        root.addWidget(metrics_box)

        # Gründe
        reasons_box = QGroupBox("Gründe / Hinweise")
        rb_lay = QVBoxLayout(reasons_box)
        self._reasons = QListWidget()
        self._reasons.setSelectionMode(QListWidget.NoSelection)
        self._reasons.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._reasons.setMinimumHeight(90)
        rb_lay.addWidget(self._reasons)
        root.addWidget(reasons_box, 1)

        # GPS verbessern: SAPOS-Zugangsdaten
        sp_box = QGroupBox("GPS verbessern (SAPOS NRW)")
        sp_lay = QVBoxLayout(sp_box)
        sp_erkl = QLabel(
            "Rechnet die Positionen des F9P aus seinen Rohdaten nach (PPK), gegen die "
            "nächste SAPOS-Referenzstation (offene Tagesdaten, 15 s, erscheinen nach "
            "einigen Tagen). Bei gutem Empfang Zentimeter bis Dezimeter. Jede Position "
            "wird an der LiDAR-Bahn geprüft, ihre Unsicherheit danach gesetzt.")
        sp_erkl.setWordWrap(True)
        sp_erkl.setOpenExternalLinks(True)
        sp_erkl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        sp_lay.addWidget(sp_erkl)
        ppk_zeile = QHBoxLayout()
        self._btn_ppk = QPushButton("Mit SAPOS nachrechnen (PPK)")
        self._btn_ppk.setEnabled(False)
        self._btn_ppk.clicked.connect(self.ppkGewuenscht.emit)
        ppk_zeile.addWidget(self._btn_ppk, 0)
        self._chk_ppk = QCheckBox("Nachgerechnete Positionen verwenden")
        self._chk_ppk.setEnabled(False)
        self._chk_ppk.toggled.connect(self.ppkUmgeschaltet.emit)
        ppk_zeile.addWidget(self._chk_ppk, 1)
        sp_lay.addLayout(ppk_zeile)
        self._lbl_ppk = QLabel("")
        self._lbl_ppk.setWordWrap(True)
        self._lbl_ppk.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sp_lay.addWidget(self._lbl_ppk)
        sp_zeile = QHBoxLayout()
        self._lbl_sapos = QLabel("")
        self._lbl_sapos.setWordWrap(True)
        sp_zeile.addWidget(self._lbl_sapos, 1)
        self._btn_sapos = QPushButton("SAPOS-Zugangsdaten …")
        self._btn_sapos.setToolTip(
            "Nutzerkennung und Passwort hinterlegen, prüfen oder löschen — nur für\n"
            "dich lesbar, nie im Projekt (auch unter Werkzeuge ▸ SAPOS-Zugang).")
        self._btn_sapos.clicked.connect(self.saposZugangGewuenscht.emit)
        sp_zeile.addWidget(self._btn_sapos, 0)
        sp_lay.addLayout(sp_zeile)
        root.addWidget(sp_box)
        self.zeige_sapos_zugang()

        # Aktion
        self._btn = QPushButton("Georeferenzierung ausführen")
        self._btn.setEnabled(False)
        self._btn.clicked.connect(self._start_align)
        root.addWidget(self._btn)
        self._progress_lbl = QLabel("")
        self._progress_lbl.setWordWrap(True)
        root.addWidget(self._progress_lbl)

        # Ergebnis
        self._result_box = QGroupBox("Ergebnis der Georeferenzierung")
        res_form = QFormLayout(self._result_box)
        self._lbl_epsg = QLabel("–")
        self._lbl_rms = QLabel("–")
        self._lbl_used = QLabel("–")
        self._lbl_origin = QLabel("–")
        self._lbl_utm = QLabel("–")
        res_form.addRow("UTM-EPSG:", self._lbl_epsg)
        res_form.addRow("RMS:", self._lbl_rms)
        res_form.addRow("Verwendete Fixe:", self._lbl_used)
        res_form.addRow("Ursprung (Lat/Lon/Alt):", self._lbl_origin)
        res_form.addRow("UTM-Offset (E/N):", self._lbl_utm)
        self._hint_lbl = QLabel("")
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setStyleSheet("color: #4FC3F7;")
        res_form.addRow(self._hint_lbl)
        self._result_box.setVisible(False)
        root.addWidget(self._result_box)

        # Luftbild
        lb_box = QGroupBox("Luftbild")
        lb_lay = QVBoxLayout(lb_box)
        erkl = QLabel("Luftbild von Geobasis NRW (10 cm) unter die Punktwolke legen.")
        erkl.setWordWrap(True)
        lb_lay.addWidget(erkl)
        self._btn_luftbild = QPushButton("Luftbild an den 3 besten Fixen ausrichten")
        self._btn_luftbild.setEnabled(False)
        self._tip_luftbild = (
            "Ausgerichtet wird an den drei GPS-Fixen, die Lage und Drehung zusammen\n"
            "am genauesten festlegen: kleine Unsicherheit, weit auseinander, Drohne\n"
            "möglichst ruhig. RTK-Fixe gewinnen, wo es sie gibt.")
        self._btn_luftbild.clicked.connect(self.luftbildGewuenscht.emit)
        lb_lay.addWidget(self._btn_luftbild)
        self._lbl_luftbild = QLabel("")
        self._lbl_luftbild.setWordWrap(True)
        self._lbl_luftbild.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lb_lay.addWidget(self._lbl_luftbild)
        root.addWidget(lb_box)

    # ------------------------------------------------------------------ API
    def set_quality(self, quality: georef.GpsQuality, fixes: Sequence,
                    recording) -> None:
        """Neue Daten anzeigen. ``recording`` darf None sein (noch keine Karte)."""
        self._gen += 1  # laufende Align-Worker liefern ab jetzt veraltete Ergebnisse
        self._quality, self._fixes, self._recording = quality, fixes, recording
        self._result_box.setVisible(False)
        self._progress_lbl.setText("")
        # Ein Luftbild gehört zu Karte und Fixen von eben
        self.set_luftbild(None)
        self.luftbildVerworfen.emit()
        self._btn_luftbild.setEnabled(quality is not None and recording is not None
                                      and len(fixes or ()) >= 3)
        self._btn_luftbild.setToolTip(
            self._tip_luftbild if recording is not None
            else "Zuerst Punktwolke berechnen (FAST-LIO2).")

        if quality is None:
            self._set_dot("grau")
            self._status_lbl.setText("Keine GPS-Daten geladen")
            self._btn.setEnabled(False)
            return

        if not quality.usable:
            self._set_dot("rot")
            self._status_lbl.setText("GPS unbrauchbar — keine Georeferenzierung möglich")
        elif ((quality.median_eph_cm is not None and quality.median_eph_cm > 200)
              or quality.n_good < 0.5 * max(quality.n_total, 1)):
            self._set_dot("gelb")
            self._status_lbl.setText("GPS eingeschränkt nutzbar")
        else:
            self._set_dot("gruen")
            self._status_lbl.setText("GPS-Qualität gut")

        self._lbl_total.setText(str(quality.n_total))
        self._lbl_good.setText(str(quality.n_good))
        if quality.fix_type_hist:
            self._lbl_hist.setText(", ".join(
                f"{ft} ({_FIX_KURZ.get(ft, '?')}): {n}"
                for ft, n in sorted(quality.fix_type_hist.items())))
        else:
            self._lbl_hist.setText("kein GPSRAW vorhanden")
        self._lbl_sats.setText(
            f"{quality.median_sats:.0f}" if quality.median_sats is not None
            else "unbekannt")
        self._lbl_eph.setText(
            f"{quality.median_eph_cm:.0f} cm" if quality.median_eph_cm is not None
            else "unbekannt")
        self._lbl_baseline.setText(f"{quality.baseline_m:.1f} m")

        self._reasons.clear()
        if quality.reasons:
            self._reasons.addItems(quality.reasons)
        elif quality.usable:
            self._reasons.addItem("Keine Beanstandungen — Georeferenzierung möglich.")

        can_run = bool(quality.usable) and self._worker is None
        self._btn.setEnabled(can_run and recording is not None)
        if quality.usable and recording is None:
            self._btn.setToolTip("Zuerst Punktwolke berechnen (FAST-LIO2).")
            self._progress_lbl.setText(
                "Hinweis: Zuerst die Karte berechnen, dann georeferenzieren.")
        else:
            self._btn.setToolTip("")

    # ------------------------------------------------------------- intern
    def _set_dot(self, color_key: str) -> None:
        self._dot.setStyleSheet(
            f"background-color: {_DOT_COLORS[color_key]};"
            "border-radius: 11px; border: 1px solid rgba(0,0,0,80);")

    def _start_align(self) -> None:
        if self._worker is not None or self._quality is None:
            return
        if self._recording is None:
            QMessageBox.warning(self, "Georeferenzierung",
                                "Keine Punktwolken-Aufzeichnung vorhanden — "
                                "zuerst die Karte berechnen.")
            return
        self._btn.setEnabled(False)
        self._progress_lbl.setText("Georeferenzierung läuft …")
        gen = self._gen  # Datensatz-Generation beim Start festhalten
        self._worker = _AlignWorker(self._recording, self._fixes, self._quality, self)
        self._worker.progressed.connect(
            lambda f, m: self._progress_lbl.setText(f"{int(f * 100)} % — {m}"))
        self._worker.succeeded.connect(lambda res, g=gen: self._on_success(res, g))
        self._worker.failed.connect(lambda msg, g=gen: self._on_failed(msg, g))
        self._worker.finished.connect(self._on_worker_done)
        self._worker.start()

    def _on_worker_done(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        self._worker = None
        usable = self._quality is not None and self._quality.usable
        self._btn.setEnabled(usable and self._recording is not None)

    def _on_success(self, result: object, gen: int) -> None:
        if gen != self._gen:
            # Ergebnis gehört zu einem inzwischen ersetzten Datensatz
            # (anderes Bag / neue Aufzeichnung) — verwerfen, kein Signal.
            self._progress_lbl.setText(
                "Veraltetes Georeferenzierungs-Ergebnis verworfen "
                "(Daten wurden inzwischen gewechselt).")
            return
        res: georef.GeorefResult = result  # type: ignore[assignment]
        lat, lon, alt = res.origin_llh
        self._lbl_epsg.setText(f"EPSG:{res.utm_epsg}")
        self._lbl_rms.setText(f"{res.rms_m:.2f} m")
        self._lbl_used.setText(str(res.n_used))
        self._lbl_origin.setText(f"{lat:.7f}°, {lon:.7f}°, {alt:.1f} m")
        self._lbl_utm.setText(f"{res.utm_offset[0]:.2f} m, {res.utm_offset[1]:.2f} m")
        self._hint_lbl.setText(
            f"Der LAS-Export verwendet nun UTM-Koordinaten (EPSG:{res.utm_epsg}). "
            "PLY/PCD bleiben im lokalen LIO-Koordinatensystem.")
        self._result_box.setVisible(True)
        self._progress_lbl.setText("Georeferenzierung abgeschlossen.")
        self.georefReady.emit(res)

    def _on_failed(self, message: str, gen: int) -> None:
        if gen != self._gen:
            return  # Fehler eines inzwischen ersetzten Datensatzes — nicht anzeigen
        self._progress_lbl.setText("Georeferenzierung fehlgeschlagen.")
        QMessageBox.critical(self, "Georeferenzierung fehlgeschlagen", message)

    def set_ppk_moeglich(self, moeglich: bool, grund: str = "") -> None:
        """Knopf „Mit SAPOS nachrechnen“ freigeben; ``grund`` als Tooltip, wenn nicht."""
        self._btn_ppk.setEnabled(bool(moeglich))
        self._btn_ppk.setToolTip("" if moeglich else grund)

    def set_ppk(self, ergebnis, an: bool) -> None:
        """Ergebnis von core.ppk zeigen (None: leeren) und den Haken setzen."""
        self._chk_ppk.blockSignals(True)
        self._chk_ppk.setChecked(bool(an and ergebnis is not None))
        self._chk_ppk.blockSignals(False)
        self._chk_ppk.setEnabled(ergebnis is not None)
        if ergebnis is None:
            self._lbl_ppk.setText("")
            return
        zeilen = ergebnis.bericht()
        text = [f"<b>{zeilen[0]}</b>"] + [z.strip() for z in zeilen[1:]
                                         if not z.strip().startswith("Hinweis")]
        text += [f"<span style='color:#fdd835'>{z.strip()}</span>"
                 for z in zeilen[1:] if z.strip().startswith("Hinweis")]
        self._lbl_ppk.setText("<br>".join(text))

    def zeige_sapos_zugang(self) -> None:
        """Zeile „SAPOS-Zugang: …“ neu aus den hinterlegten Daten."""
        try:
            da = sapos.zugang_laden()
        except RuntimeError as exc:
            self._lbl_sapos.setText(f"<span style='color:#e53935'>{exc}</span>")
            return
        if da:
            self._lbl_sapos.setText(f"SAPOS-Zugang hinterlegt für „{da[0]}“ (für Daten "
                                    "einer virtuellen Station am Flugort, noch nicht "
                                    "angebunden).")
        else:
            self._lbl_sapos.setText("Kein SAPOS-Zugang hinterlegt (für PPK mit den "
                                    "offenen Tagesdaten nicht nötig).")

    def set_luftbild(self, ergebnis) -> None:
        """Ergebnis von core.luftbild.berechne zeigen (None: leeren)."""
        if ergebnis is None:
            self._lbl_luftbild.setText("")
            return
        lage = ergebnis.lage
        karte = getattr(lage, "karte", None)
        if lage.an_karte():
            zeilen = [f"<b>Gier {lage.gier_grad:.2f}°, an der Karte ausgerichtet</b> "
                      f"(ALKIS-Gebäude, nDOM): {karte.dpsi_deg:+.2f}° und "
                      f"{float((karte.t_en ** 2).sum()) ** 0.5:.2f} m gegenüber dem GPS. "
                      f"Startwert aus {lage.n_kandidaten} brauchbaren Fixen (Bezug "
                      f"{lage.bezug}), Rest = Abstand zur Kartenlage:"]
        else:
            zeilen = [f"<b>Gier {lage.gier_grad:.2f}°</b> (erwartet ±{lage.sigma_gier_grad:.2f}°), "
                      f"Lage über der Wolke erwartet ±{lage.sigma_lage_m:.2f} m — aus "
                      f"{lage.n_kandidaten} brauchbaren Fixen gewählt (Bezug {lage.bezug}):"]
        for i, f in enumerate(lage.fixe, 1):
            zeilen.append(f"&nbsp;&nbsp;GPS {i}: {f.t_flug_s:.1f} s nach Start, {f.art}, "
                          f"σ {f.sigma_m:.2f} m, Rest {f.rest_m:.2f} m")
        if lage.kontrolle_median_m is not None:
            zeilen.append(f"Übrige Fixe weichen im Median {lage.kontrolle_median_m:.2f} m "
                          f"ab (ihre σ im Median {lage.kontrolle_sigma_m:.2f} m).")
        if lage.gier_alle_grad is not None:
            zeilen.append(f"Über alle Fixe wäre die Gier {lage.gier_alle_grad:.2f}°, "
                          f"die Mitte {lage.versatz_alle_m:.2f} m versetzt.")
        if karte is not None and not lage.an_karte():
            zeilen.append(f"<span style='color:#fdd835'>Kartenausrichtung nicht übernommen: "
                          f"{karte.grund}.</span>")
        for h in lage.hinweise:
            zeilen.append(f"<span style='color:#fdd835'>Hinweis: {h}</span>")
        h, w = ergebnis.bild.shape[:2]
        zeilen.append(f"Bild {w}×{h} px, {ergebnis.res_m:.2f} m/px. Zu sehen im Reiter "
                      "3D-Karte (Knopf „Luftbild“ in der Leiste), die drei Fixe orange.")
        self._lbl_luftbild.setText("<br>".join(zeilen))

    def shutdown(self) -> None:
        """Vor dem Beenden der Anwendung aufrufen: wartet auf den Align-Worker.

        Verhindert Qts »QThread: Destroyed while thread is still running«-Abort,
        wenn das Fenster während einer laufenden Georeferenzierung geschlossen
        wird. georef.align kennt kein Abbruch-Event, daher großzügig gedeckelt
        warten (30 s — align braucht auch auf langen Bags nur Sekunden).
        """
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait(30000)


# --------------------------------------------------------------------------
if __name__ == "__main__":
    import math
    import os
    import sys
    from types import SimpleNamespace

    import numpy as np

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtCore import QEventLoop, QTimer
    from PyQt5.QtWidgets import QApplication

    EVID = ("/tmp/super360_modtests/"
            "gps_panel")
    os.makedirs(EVID, exist_ok=True)
    app = QApplication(sys.argv)

    # --- synthetischer usable-Fall (Gerade, 100 m, Yaw 25°) ---
    class StubRec:
        def __init__(self, stamps, positions):
            self.stamps, self.positions = stamps, positions

        def interpolate_pose(self, t):
            if t < self.stamps[0] - 0.15 or t > self.stamps[-1] + 0.15:
                return None
            t = float(np.clip(t, self.stamps[0], self.stamps[-1]))
            T = np.eye(4)
            T[:3, 3] = [float(np.interp(t, self.stamps, self.positions[:, k]))
                        for k in range(3)]
            return T

        def path_positions(self):
            return self.positions

    rng = np.random.default_rng(7)
    stamps = 500.0 + np.linspace(0.0, 40.0, 200)
    traj = np.column_stack([np.linspace(0.0, 100.0, 200), np.zeros(200), np.zeros(200)])
    rec = StubRec(stamps, traj)
    yaw = math.radians(25.0)
    R = np.array([[math.cos(yaw), -math.sin(yaw), 0],
                  [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1.0]])
    fix_t = 500.0 + np.linspace(0.5, 39.5, 60)
    p = np.column_stack([np.interp(fix_t, stamps, traj[:, k]) for k in range(3)])
    q = p @ R.T + np.array([5.0, 8.0, 2.0]) + rng.normal(0, 0.4, p.shape)
    llh = georef.enu_to_llh(q, (51.574, 7.027, 60.0))
    fixes_syn = [SimpleNamespace(
        stamp=float(fix_t[i]), lat=float(llh[i, 0]), lon=float(llh[i, 1]),
        alt=float(llh[i, 2]), status=0, service=1, cov_east_m=0.6, cov_north_m=0.6,
        cov_up_m=1.0, cov_type=2, fix_type=4, eph_cm=70, epv_cm=110, satellites=15)
        for i in range(len(fix_t))]
    qual_syn = georef.assess(fixes_syn)
    print(f"synthetisch: usable={qual_syn.usable} n_good={qual_syn.n_good} "
          f"baseline={qual_syn.baseline_m:.1f} m")
    assert qual_syn.usable

    panel = GpsPanel()
    panel.resize(560, 820)
    panel.show()
    panel.set_quality(qual_syn, fixes_syn, rec)
    app.processEvents()
    assert panel._btn.isEnabled(), "Knopf muss bei usable+Recording aktiv sein"
    p1 = os.path.join(EVID, "panel_synthetic_usable.png")
    panel.grab().save(p1)
    print("PNG:", p1)

    # Georeferenzierung über den Knopf (Worker-Pfad) ausführen
    results = []
    panel.georefReady.connect(results.append)
    loop = QEventLoop()
    panel.georefReady.connect(lambda _res: loop.quit())
    QTimer.singleShot(15000, loop.quit)
    panel._btn.click()
    loop.exec_()
    app.processEvents()
    assert results, "georefReady wurde nicht emittiert"
    res = results[0]
    print(f"GeorefResult: EPSG={res.utm_epsg} RMS={res.rms_m:.3f} m "
          f"n_used={res.n_used} origin=({res.origin_llh[0]:.6f}, "
          f"{res.origin_llh[1]:.6f}, {res.origin_llh[2]:.1f})")
    yaw_est = math.degrees(math.atan2(res.T_enu_world[1, 0], res.T_enu_world[0, 0]))
    print(f"Yaw geschätzt: {yaw_est:.2f}° (wahr 25°)")
    assert abs(yaw_est - 25.0) < 1.0
    p2 = os.path.join(EVID, "panel_synthetic_result.png")
    panel.grab().save(p2)
    print("PNG:", p2)

    # --- SAPOS: Zustandszeile folgt der hinterlegten Datei, Knopf meldet den Wunsch
    import tempfile as _tf
    with _tf.TemporaryDirectory(dir=EVID) as _tmp:
        _alt = os.environ.get("SUPER360_SAPOS_ZUGANG")
        os.environ["SUPER360_SAPOS_ZUGANG"] = os.path.join(_tmp, "zugang.json")
        panel.zeige_sapos_zugang()
        assert "Kein SAPOS-Zugang" in panel._lbl_sapos.text()
        sapos.zugang_speichern("probe", "x")
        panel.zeige_sapos_zugang()
        assert "„probe“" in panel._lbl_sapos.text(), panel._lbl_sapos.text()
        gerufen = []
        panel.saposZugangGewuenscht.connect(lambda: gerufen.append(1))
        panel._btn_sapos.click()
        assert gerufen == [1]
        if _alt is None:
            del os.environ["SUPER360_SAPOS_ZUGANG"]
        else:
            os.environ["SUPER360_SAPOS_ZUGANG"] = _alt
    panel.zeige_sapos_zugang()

    # --- PPK: Freigabe, Knopf, Ergebnis und Haken
    panel.set_ppk_moeglich(False, "RTKLIB fehlt")
    assert not panel._btn_ppk.isEnabled() and panel._btn_ppk.toolTip() == "RTKLIB fehlt"
    panel.set_ppk_moeglich(True)
    wunsch, schalter = [], []
    panel.ppkGewuenscht.connect(lambda: wunsch.append(1))
    panel.ppkUmgeschaltet.connect(schalter.append)
    panel._btn_ppk.click()
    assert wunsch == [1]
    from core import ppk as ppk_mod
    erg_ppk = ppk_mod.PpkErgebnis(epochen={}, station="ESSEN (2582)", abstand_km=12.9,
                                  anzahl={"Fixed": 18, "Float": 535, "DGPS": 489},
                                  n_fixe=1735, n_uebernommen=1019, rest_median_m=3.86,
                                  sigma_median_m=4.09, cn0_l1=28.0,
                                  hinweise=["schwacher Empfang"])
    panel.set_ppk(erg_ppk, True)
    assert panel._chk_ppk.isChecked() and panel._chk_ppk.isEnabled() and schalter == []
    assert "ESSEN" in panel._lbl_ppk.text() and "schwacher Empfang" in panel._lbl_ppk.text()
    panel._chk_ppk.click()
    assert schalter == [False]
    panel.set_ppk(None, False)
    assert not panel._chk_ppk.isEnabled() and panel._lbl_ppk.text() == ""

    # --- Luftbild: Knopf meldet den Wunsch, Ergebnis zeigen, neue Daten verwerfen
    from core import luftbild as luftbild_mod
    assert panel._btn_luftbild.isEnabled(), "Luftbild-Knopf muss mit Karte aktiv sein"
    gewuenscht, verworfen = [], []
    panel.luftbildGewuenscht.connect(lambda: gewuenscht.append(1))
    panel.luftbildVerworfen.connect(lambda: verworfen.append(1))
    panel._btn_luftbild.click()
    assert gewuenscht == [1]
    lage_lb = luftbild_mod.ausrichten(rec, fixes_syn, traj[:, :2])
    erg_lb = SimpleNamespace(lage=lage_lb, bild=np.zeros((1700, 2400, 3), np.uint8),
                             res_m=0.1)
    panel.set_luftbild(erg_lb)
    app.processEvents()
    text_lb = panel._lbl_luftbild.text()
    assert "GPS 3" in text_lb and f"{lage_lb.gier_grad:.2f}°" in text_lb, text_lb
    p_lb = os.path.join(EVID, "panel_luftbild.png")
    panel.grab().save(p_lb)
    print("PNG:", p_lb, f"(Gier {lage_lb.gier_grad:.2f}°)")
    panel.set_quality(qual_syn, fixes_syn, rec)
    assert verworfen == [1] and panel._lbl_luftbild.text() == ""

    # --- realer seg0-Fall (GPS tot) ---
    from pathlib import Path

    from rosbags.highlevel import AnyReader
    from rosbags.typesys import Stores, get_types_from_msg, get_typestore

    ts_store = get_typestore(Stores.ROS2_HUMBLE)
    ts_store.register(get_types_from_msg(
        Path("/opt/ros/humble/share/mavros_msgs/msg/GPSRAW.msg").read_text(),
        "mavros_msgs/msg/GPSRAW"))
    nav, raws = [], []
    bagp = Path("/home/lena/RosBagSuper_Gui/rosbag_2026-07-11_15-37-07_seg0")
    with AnyReader([bagp], default_typestore=ts_store) as reader:
        conns = [cn for cn in reader.connections
                 if cn.topic in ("/mavros/global_position/raw/fix",
                                 "/mavros/gpsstatus/gps1/raw")]
        for conn, _, raw in reader.messages(connections=conns):
            m = reader.deserialize(raw, conn.msgtype)
            st = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
            (nav if conn.msgtype.endswith("NavSatFix") else raws).append((st, m))
    raw_stamps = np.array([r[0] for r in raws])
    fixes_real = []
    for st, m in nav:
        j = int(np.argmin(np.abs(raw_stamps - st))) if len(raws) else -1
        gr = raws[j][1] if j >= 0 and abs(raw_stamps[j] - st) <= 0.3 else None
        cov = np.asarray(m.position_covariance, dtype=np.float64)
        fixes_real.append(SimpleNamespace(
            stamp=st, lat=float(m.latitude), lon=float(m.longitude),
            alt=float(m.altitude), status=int(m.status.status),
            service=int(m.status.service),
            cov_east_m=float(np.sqrt(max(cov[0], 0.0))),
            cov_north_m=float(np.sqrt(max(cov[4], 0.0))),
            cov_up_m=float(np.sqrt(max(cov[8], 0.0))),
            cov_type=int(m.position_covariance_type),
            fix_type=int(gr.fix_type) if gr else None,
            eph_cm=int(gr.eph) if gr else None,
            epv_cm=int(gr.epv) if gr else None,
            satellites=int(gr.satellites_visible) if gr else None))
    qual_real = georef.assess(fixes_real)
    print(f"seg0: usable={qual_real.usable} n_total={qual_real.n_total} "
          f"n_good={qual_real.n_good} Gründe={len(qual_real.reasons)}")
    assert not qual_real.usable

    panel.set_quality(qual_real, fixes_real, None)
    app.processEvents()
    assert not panel._btn.isEnabled(), "Knopf muss bei unusable deaktiviert sein"
    p3 = os.path.join(EVID, "panel_seg0_unusable.png")
    panel.grab().save(p3)
    print("PNG:", p3)

    print("ALLE GPSPANEL-SELBSTTESTS BESTANDEN")
