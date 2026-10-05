#!/usr/bin/env python3
"""Probe: Befehle folgen den installierten Teilen (core.installation).

Baut das echte Fenster und legt über ``SUPER360_TEILE`` fest, was installiert
ist; „Installierte Teile prüfen“ (``_on_teile_pruefen``) erkennt jeweils neu.
Die Sitzung steht dabei im Zustand „alles da“ des Schnappschusses (Stub-Bag,
-Karte, -Flug, -Lage …), damit nur die Teile über die Freigabe entscheiden.

Je Teil: fehlt es, sind genau seine Befehle (Aktion und Knopf der Seitenleiste)
grau und nennen im Tooltip nur „Nicht installiert: <Teil> – mit
./installieren.sh nachrüsten.“, auch während eines Schritts; ist es da, sind
sie frei und tragen den Tooltip der Tabelle. Dazu: RViz-Wiedergabe ohne ROS,
pycolmap gegen ein vorhandenes COLMAP-Modell, „Zweiten Flug laden“ ohne ROS bei
einem Flug ohne Karte, und „keine“ (alle Teile fehlen).

Aufruf::

    xvfb-run -a python3 scripts/umbau/teile_probe.py [--wurzel <dir>]

Ende: 0 = bestanden, 1 = Abweichung.
"""
from __future__ import annotations

import argparse
import os
import sys
import types

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import basis  # noqa: E402

#: Was ohne das Teil grau sein muss (Schlüssel der Befehlstabelle)
TEIL_BEFEHLE = {
    "ros": ("fastlio",),
    "maeander": ("meander_auto", "meander_align", "meander_optik", "meander_fein",
                 "meander_fenster", "meander_run", "splat_meander", "splat_gemeinsam"),
    "colmap": ("meander_auto", "meander_align", "meander_run", "splat_meander",
               "splat_gemeinsam"),
    "splat": ("splat_meander", "splat_onboard", "splat_gemeinsam"),
    "cloudcompare": ("cloud_cc", "mesh_cc"),
}


def main() -> int:
    parser = basis.argumente(argparse.ArgumentParser(description=__doc__.splitlines()[0]))
    args = parser.parse_args()
    basis.wurzel_setzen(args.wurzel)
    os.environ[basis.TEILE_VARIABLE] = "alle"
    import schnappschuss as sn
    from PyQt5.QtWidgets import QAbstractButton

    app, fenster = basis.fenster_bauen()
    from core import installation
    from ui import menubar

    fehler: list = []
    zeilen: list = []

    def pruefe(bedingung: bool, was: str) -> None:
        if not bedingung:
            fehler.append(was)

    aktionen = fenster._actions
    knoepfe = {}
    for w in fenster.findChildren(QAbstractButton):
        for key, act in aktionen.items():
            if getattr(w, "_aktion", None) is act:
                knoepfe.setdefault(key, []).append(w)

    def soll_tips(key: str, gruende: list) -> set:
        """Tooltips von Aktion und Knopf; ohne eigenen zeigt die Aktion ihren Text."""
        t = menubar.tooltip(menubar.BEFEHLE[key], gruende)
        return {t} if t else {"", aktionen[key].text().replace("&", "")}

    tip_tabelle = {k: soll_tips(k, []) for k in menubar.BEFEHLE}
    alle_befehle = sorted({k for keys in TEIL_BEFEHLE.values() for k in keys})
    ordner = basis.arbeitsordner("teile")
    projekt = sn._StubProjekt()
    projekt.dir = os.path.join(ordner, "projekt")
    os.makedirs(projekt.dir)
    player = sn._StubPlayer()

    def festlegen(wert: str) -> list:
        """Teile festlegen und über den Menübefehl neu erkennen lassen."""
        os.environ[basis.TEILE_VARIABLE] = wert
        with basis.dialoge_abfangen() as d:
            aktionen["teile_pruefen"].trigger()
        fenster._rviz_player = player       # neu erkennen darf ihn ersetzen
        sn._setze_zustand(fenster, sn.ZUSTANDSNAMEN)
        fenster._project = projekt
        fenster._update_enabled()
        return d.protokoll

    def stand(key: str) -> tuple:
        act = aktionen[key]
        frei = act.isEnabled() and all(k.isEnabledTo(fenster) for k in knoepfe.get(key, []))
        grau = not act.isEnabled() and all(not k.isEnabledTo(fenster)
                                           for k in knoepfe.get(key, []))
        tips = {act.toolTip()} | {k.toolTip() for k in knoepfe.get(key, [])}
        return frei, grau, tips

    try:
        # alles da: frei, Tooltip der Tabelle
        festlegen("alle")
        for key in alle_befehle + ["rviz_start"]:
            frei, _grau, tips = stand(key)
            pruefe(frei and tips <= tip_tabelle[key], f"alle: {key} {tips}")
        zeilen.append(f"alle: {len(alle_befehle) + 1} Befehle frei")

        # je Teil eines weg
        for teil, keys in TEIL_BEFEHLE.items():
            protokoll = festlegen(",".join(t for t in installation.TEILE if t != teil))
            satz = menubar.grund_installation((teil,))
            pruefe(len(protokoll) == 1 and protokoll[0]["titel"] == "Installierte Teile prüfen"
                   and satz in protokoll[0]["text"], f"{teil}: Meldung {protokoll}")
            pruefe(fenster._installiert == {t: t != teil for t in installation.TEILE},
                   f"{teil}: erkannt {fenster._installiert}")
            for busy in (False, True):
                fenster._busy = busy
                fenster._update_enabled()
                for key in alle_befehle:
                    frei, grau, tips = stand(key)
                    if key in keys:
                        pruefe(grau and tips == soll_tips(key, [satz]),
                               f"ohne {teil} (busy={busy}): {key} grau={grau} {tips}")
                    elif not busy:
                        pruefe(frei and tips <= tip_tabelle[key],
                               f"ohne {teil}: {key} sollte frei sein, {tips}")
            fenster._busy = False
            fenster._update_enabled()
            zeilen.append(f"ohne {teil}: grau mit Grund {', '.join(keys)}; "
                          f"die übrigen {len(alle_befehle) - len(keys)} frei")

        # RViz ohne ROS: Starten grau, alle drei nennen den Grund
        festlegen("maeander,colmap,splat,cloudcompare")
        satz = menubar.grund_installation(("ros",))
        for offen in (False, True):
            player.offen = offen
            fenster._refresh_rviz_state()
            for key in ("rviz_start", "rviz_stop", "rviz_replay"):
                frei, grau, tips = stand(key)
                soll_frei = key != "rviz_start" and offen
                pruefe((frei if soll_frei else grau)
                       and tips == soll_tips(key, [satz]),
                       f"ohne ros, RViz offen={offen}: {key} frei={frei} {tips}")
        player.offen = False
        festlegen("alle")
        fenster._refresh_rviz_state()
        pruefe(stand("rviz_start")[0] and stand("rviz_start")[2] <= tip_tabelle["rviz_start"],
               f"mit ros: rviz_start {stand('rviz_start')}")
        zeilen.append("RViz: ohne ros Starten grau, alle drei mit Grund; mit ros frei")

        # pycolmap: ein vorhandenes Modell genügt, ohne Flug zählt der Flug
        festlegen("ros,maeander,splat,cloudcompare")
        satz = menubar.grund_installation(("colmap",))
        pruefe(stand("meander_align")[1] and satz in next(iter(stand("meander_align")[2])),
               "ohne colmap, ohne Modell: Ausrichten nicht grau mit Grund")
        fenster._meander_dir = None
        fenster._update_enabled()
        tips = stand("meander_align")[2]
        pruefe(all(satz not in t and menubar.GRUENDE["flug"] in t for t in tips),
               f"ohne colmap, ohne Flug: {tips}")
        fenster._meander_dir = basis.ARBEIT_WURZEL
        modell = os.path.join(projekt.dir, "meander", "cameras.npz")
        os.makedirs(os.path.dirname(modell))
        open(modell, "w").close()
        fenster._update_enabled()
        for key in TEIL_BEFEHLE["colmap"]:
            pruefe(stand(key)[0], f"ohne colmap, mit Modell: {key} nicht frei")
        os.remove(modell)
        os.rmdir(os.path.dirname(modell))
        fenster._update_enabled()
        pruefe(not os.path.exists(os.path.dirname(modell)),
               "die Freigabe hat den Arbeitsordner des Mäanders angelegt")
        zeilen.append("colmap: ohne Modell grau mit Grund, mit cameras.npz frei, "
                      "ohne Flug nennt der Tooltip den Flug")

        # Zweiten Flug laden: ohne ROS keine Rückfrage zum Berechnen
        zweit = os.path.join(ordner, "zweiter_flug")
        os.makedirs(zweit)
        fenster._rec = types.SimpleNamespace(meta={})
        fenster._parts = None
        for wert, soll in (("maeander,colmap,splat,cloudcompare", "information"),
                           ("alle", "critical")):
            festlegen(wert)
            fenster._rec = types.SimpleNamespace(meta={})
            with basis.dialoge_abfangen() as d:
                d.antworte("QFileDialog.getExistingDirectory", zweit)
                fenster._on_merge_pick()
            arten = [e["art"] for e in d.protokoll]
            pruefe(arten == ["QFileDialog.getExistingDirectory", f"QMessageBox.{soll}"],
                   f"Zweiten Flug laden ({wert}): {d.protokoll}")
            if soll == "information":
                e = d.protokoll[-1]
                pruefe(e["titel"] == "Karte fehlt"
                       and e["text"].endswith(menubar.grund_installation(("ros",))),
                       f"Zweiten Flug laden ohne ros: {e}")
        zeilen.append("Zweiten Flug laden: ohne ros Hinweis statt Rückfrage, mit ros "
                      "der bisherige Weg (Bag lesen)")

        # keine: alle Befehle der Teile grau, jeder mit seinem Satz
        festlegen("keine")
        for key in alle_befehle:
            fehlt = [t for t in menubar.BEFEHLE[key].braucht if t in installation.TEILE]
            frei, grau, tips = stand(key)
            pruefe(grau and tips == soll_tips(key, [menubar.grund_installation(fehlt)]),
                   f"keine: {key} {tips}")
        zeilen.append(f"keine: {len(alle_befehle)} Befehle grau, z. B. "
                      f"{aktionen['splat_gemeinsam'].toolTip().splitlines()[-1]!r}")
    finally:
        os.environ[basis.TEILE_VARIABLE] = "alle"
        basis.fenster_schliessen(app, fenster)

    for z in zeilen:
        print(z)
    for f in fehler:
        print("ABWEICHUNG:", f)
    print(f"teile_probe: {'bestanden' if not fehler else f'{len(fehler)} Abweichung(en)'}")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
