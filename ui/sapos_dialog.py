"""Dialog Werkzeuge ▸ SAPOS-Zugang: Nutzerkennung und Passwort hinterlegen.

Gespeichert wird über core.sapos (app-weit, Datei nur für den Besitzer lesbar,
nie im Projekt). „Anmeldung prüfen“ meldet sich bei der SAPOS-Webanwendung an
und wieder ab, in einem eigenen Thread, damit das Fenster nicht hängt.
"""
from __future__ import annotations

from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout,
)

from core import sapos


class _PruefArbeiter(QThread):
    fertig = pyqtSignal(bool, str)

    def __init__(self, benutzer: str, passwort: str, parent=None):
        super().__init__(parent)
        self._b, self._p = benutzer, passwort

    def run(self) -> None:
        try:
            self.fertig.emit(True, sapos.zugang_pruefen(self._b, self._p))
        except Exception as exc:  # noqa: BLE001 — Text in den Dialog
            self.fertig.emit(False, str(exc))


class SaposZugangDialog(QDialog):
    """Zugangsdaten zeigen, prüfen, speichern, löschen.

    ``ergebnis`` nach dem Schließen: "gespeichert", "geloescht" oder None.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SAPOS-Zugang")
        self.ergebnis: str | None = None
        self._arbeiter: _PruefArbeiter | None = None
        lay = QVBoxLayout(self)
        info = QLabel(
            "Zugang zu SAPOS NRW (kostenlos, Registrierung unter "
            f"<a href='{sapos.REGISTRIERUNG}'>registrierung.saposnrw.de</a>). Damit "
            "holt die App Referenzdaten am Flugort und rechnet aus den Rohdaten des "
            "F9P RTK-genaue Positionen nach.<br><br>"
            f"Gespeichert in <tt>{sapos.zugang_datei()}</tt>, nur für dich lesbar und "
            "nie im Projekt oder in einem Export.")
        info.setWordWrap(True)
        info.setOpenExternalLinks(True)
        info.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lay.addWidget(info)
        form = QFormLayout()
        self._benutzer = QLineEdit()
        self._passwort = QLineEdit()
        self._passwort.setEchoMode(QLineEdit.Password)
        form.addRow("Nutzerkennung:", self._benutzer)
        form.addRow("Passwort:", self._passwort)
        zeigen = QCheckBox("Passwort zeigen")
        zeigen.toggled.connect(lambda an: self._passwort.setEchoMode(
            QLineEdit.Normal if an else QLineEdit.Password))
        form.addRow("", zeigen)
        lay.addLayout(form)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)
        knoepfe = QHBoxLayout()
        self._btn_pruefen = QPushButton("Anmeldung prüfen")
        self._btn_loeschen = QPushButton("Löschen")
        self._btn_speichern = QPushButton("Speichern")
        abbrechen = QPushButton("Abbrechen")
        self._btn_pruefen.clicked.connect(self._pruefen)
        self._btn_loeschen.clicked.connect(self._loeschen)
        self._btn_speichern.clicked.connect(self._speichern)
        abbrechen.clicked.connect(self.reject)
        for b in (self._btn_pruefen, self._btn_loeschen):
            knoepfe.addWidget(b)
        knoepfe.addStretch(1)
        for b in (abbrechen, self._btn_speichern):
            knoepfe.addWidget(b)
        self._btn_speichern.setDefault(True)
        lay.addLayout(knoepfe)
        self.setMinimumWidth(520)
        try:
            da = sapos.zugang_laden()
        except RuntimeError as exc:
            da = None
            self._status.setText(str(exc))
        if da:
            self._benutzer.setText(da[0])
            self._passwort.setText(da[1])
            self._status.setText("Zugangsdaten sind hinterlegt.")
        self._btn_loeschen.setEnabled(da is not None)

    def _felder(self) -> tuple[str, str]:
        return self._benutzer.text().strip(), self._passwort.text()

    def _pruefen(self) -> None:
        b, p = self._felder()
        if not b or not p:
            self._status.setText("Erst Nutzerkennung und Passwort eintragen.")
            return
        self._btn_pruefen.setEnabled(False)
        self._status.setText("Melde mich bei SAPOS NRW an …")
        self._arbeiter = _PruefArbeiter(b, p, self)
        self._arbeiter.fertig.connect(self._geprueft)
        self._arbeiter.start()

    def _geprueft(self, ok: bool, text: str) -> None:
        self._btn_pruefen.setEnabled(True)
        farbe = "#43a047" if ok else "#e53935"
        self._status.setText(f"<span style='color:{farbe}'>{text}</span>")

    def _speichern(self) -> None:
        b, p = self._felder()
        try:
            sapos.zugang_speichern(b, p)
        except (RuntimeError, OSError) as exc:
            self._status.setText(f"<span style='color:#e53935'>{exc}</span>")
            return
        self.ergebnis = "gespeichert"
        self.accept()

    def _loeschen(self) -> None:
        sapos.zugang_loeschen()
        self._benutzer.clear()
        self._passwort.clear()
        self._btn_loeschen.setEnabled(False)
        self.ergebnis = "geloescht"
        self._status.setText("Zugangsdaten gelöscht.")

    def done(self, r) -> None:  # noqa: D401 — Qt
        if self._arbeiter is not None and self._arbeiter.isRunning():
            self._arbeiter.wait(35000)        # zugang_pruefen wartet höchstens 30 s
        super().done(r)


if __name__ == "__main__":
    import os
    import stat
    import tempfile

    from PyQt5.QtWidgets import QApplication

    app = QApplication([])
    EVID = ("/tmp/super360_modtests/"
            "sapos_dialog")
    os.makedirs(EVID, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EVID) as tmp:
        os.environ["SUPER360_SAPOS_ZUGANG"] = os.path.join(tmp, "cfg", "zugang.json")
        d = SaposZugangDialog()
        assert d._benutzer.text() == "" and not d._btn_loeschen.isEnabled()
        d._benutzer.setText("  testnutzer ")
        d._passwort.setText("geheim 123")
        d.show()
        app.processEvents()
        d.grab().save(os.path.join(EVID, "dialog.png"))
        d._speichern()
        assert d.ergebnis == "gespeichert"
        pfad = sapos.zugang_datei()
        modus = stat.S_IMODE(os.stat(pfad).st_mode)
        assert modus == 0o600, oct(modus)
        assert stat.S_IMODE(os.stat(os.path.dirname(pfad)).st_mode) == 0o700
        assert sapos.zugang_laden() == ("testnutzer", "geheim 123")
        d2 = SaposZugangDialog()
        assert d2._benutzer.text() == "testnutzer" and d2._btn_loeschen.isEnabled()
        assert d2._passwort.echoMode() == QLineEdit.Password
        d2._loeschen()
        assert sapos.zugang_laden() is None and not os.path.exists(pfad)
        d3 = SaposZugangDialog()
        d3._pruefen()                       # leer: keine Anfrage, nur ein Hinweis
        assert d3._arbeiter is None and "eintragen" in d3._status.text()
    print("Zugang gespeichert (0600, Ordner 0700), geladen, gelöscht; Prüfen ohne "
          "Eingabe fragt nicht an")
    print("ALLE SAPOS-DIALOG-SELBSTTESTS BESTANDEN")
