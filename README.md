# Super360 Studio

![Punktwolke des DRZ-Geländes in fünf Ansichten, nacheinander überblendet; zuletzt der Campus Gelsenkirchen, georeferenziert auf dem Luftbild](assets/modelle.gif)

## Vor dem ersten Start

Dieser Branch ist für **Ubuntu 24.04** mit dem System-Python **3.12** und ROS 2
**Jazzy**; dazu ein Grafiktreiber mit OpenGL ≥ 3.2 (die 3D-Ansicht ist VTK).
Für Ubuntu 22.04 gibt es den Branch `Ubuntu-22.04`.

Eingerichtet wird mit einem Skript im Repo-Ordner:

```bash
./installieren.sh
```

Es sieht zuerst per `git fetch` nach einem neuen Stand, zeigt die neuen Commits
und holt sie nach Rückfrage mit `git pull --ff-only` — bei lokalen Änderungen
nicht, dann sagt es warum. Danach zeigt es, was schon da ist, und fragt, was
dazukommen soll; die App selbst ist immer dabei. Fehlende apt-Pakete
installiert es mit `sudo`, das es selbst aufruft, nachdem es die Liste gezeigt
hat; alles andere landet ohne sudo im Home, die Python-Pakete der App in der
venv `~/.venvs/super360` (Ubuntu 24.04 sperrt `pip install --user`, PEP 668).
Was schon da ist, überspringt es, ein zweiter Aufruf rüstet also nach und
bringt dabei den Stand auf neu. Am Ende läuft `scripts/pruefe_installation.py`.
Auf Ubuntu 22.04 bietet es statt weiterzumachen den Wechsel auf den passenden
Branch an.

Ohne Rückfragen (holt dabei auch einen neuen Stand, `--kein-update` lässt das aus):

```bash
./installieren.sh --alles --ja        # einzeln: --ros --colmap --splat --starter
```

`requirements.txt` nennt nur Untergrenzen (und OpenCV < 5), das Skript holt
also die neuesten passenden Pakete. Mit `--getestete-versionen` nimmt es
stattdessen die aus `docker/ubuntu-24.04/constraints.txt` — den Stand, mit dem
die Numerik-Proben bitgleich zu 22.04 rechnen und den auch das Docker-Image
hat. Mit den neuesten weichen einzelne Werte in den letzten Stellen ab.

Was man braucht, hängt davon ab, was man machen will:

| Teil | wofür | Schalter | Pflicht? |
|---|---|---|---|
| PyQt5, VTK (apt) + Python-Pakete (venv `~/.venvs/super360`) | App starten, Projekte öffnen, ansehen, messen, exportieren | immer | **ja** |
| ROS 2 Jazzy + Livox-SDK2 + livox_ros_driver2 + FAST_LIO_ROS2 | **Karte berechnen** aus einem Rosbag, RViz-Wiedergabe | `--ros` | nur dafür |
| Interpreter mit `pycolmap` (`~/.venvs/colmap`) | neue COLMAP-Rekonstruktion eines Mäanderfluges | `--colmap` | nur ohne fertiges Modell |
| PointCloudMerger (Nachbar-Repo) | Mäander-Einfärbung aus dem DJI-Flug | von Hand | für Mäander |
| Interpreter mit torch + gsplat (`~/.venvs/splat`), NVIDIA-GPU | Einfärben per Gaussian Splat | `--splat` | nur dafür |
| Eintrag im Anwendungsmenü | Start ohne Terminal | `--starter` | nein |
| EPIC_ros2 | RViz-Wiedergabe der Drohnen-Bags (`traj_utils`/`quadrotor_msgs`) | von Hand | nur dafür |

Ein fertiges Projekt (z. B. ein exportierter Ordner) lässt sich also mit den
Pflichtteilen allein öffnen, ansehen, messen, einfärben aus der Mäander-Ebene
und exportieren — ROS braucht es nur zum Berechnen der Karte.

Nachsehen, ohne etwas zu ändern (nennt zu jedem fehlenden Teil den Befehl):

```bash
~/.venvs/super360/bin/python scripts/pruefe_installation.py
```

### Von Hand

Was das Skript tut, als Referenz für einen einzelnen Schritt oder ein anderes
System.

**App.** PyQt5 und VTK bewusst aus **apt** (getestet: PyQt5 5.15.10, VTK
9.1.0) — die pip-Wheels von VTK bringen eigene Qt-Bindungen mit und vertragen
sich damit nicht zuverlässig. `requirements.txt` enthält den Rest (numpy,
scipy, opencv-python, open3d, rosbags 0.10, Pillow, laspy, pyproj,
pyqtdarktheme, pyopencl) mit den getesteten Versionen als Kommentar. Die
Pakete kommen in eine venv, die PyQt5 und VTK aus apt mitsieht:

```bash
sudo apt install python3-venv python3-pyqt5 python3-pyqt5.qtopengl python3-pyqt5.qtsvg \
                 python3-vtk9 libgomp1 libusb-1.0-0 ocl-icd-libopencl1
python3 -m venv --system-site-packages ~/.venvs/super360
~/.venvs/super360/bin/pip install -r requirements.txt
~/.venvs/super360/bin/pip install --ignore-requires-python pyqtdarktheme==2.1.0
```

Mit den getesteten Versionen kommt an beide pip-Zeilen
`-c docker/ubuntu-24.04/constraints.txt`. `pyqtdarktheme` 2.1.0 verlangt laut
Metadaten Python < 3.12, läuft aber unverändert (reines Python);
`requirements.txt` lässt es unter 3.12 deshalb aus, die zweite pip-Zeile holt
es nach. Fehlt es, startet die App im Standard-Look. `python3-pyqt5.qtsvg`
braucht qdarktheme, `libusb-1.0-0` braucht open3d ab 0.20 (sonst scheitert
`import open3d`). `opencv-python` bringt eigene Qt-Plugins mit; wer cv2 vor der
QApplication lädt (eigene Skripte), nimmt besser `opencv-python-headless`, die
App braucht kein highgui. `./run_gui.sh` nimmt die venv `~/.venvs/super360` von
selbst (anderer Ort: `SUPER360_PYTHON=/pfad/zu/python3`); `python3 app.py` und
die Skripte brauchen deren `python3` oder ein `source
~/.venvs/super360/bin/activate`.

**Mäander-Einfärbung.** Gesucht wird unter `~/PointCloudMerger` und neben
diesem Repo. Temperaturen aus den Thermalbildern brauchen **kein** DJI-SDK (s.
„Temperaturen“). Liegt im Projekt noch kein COLMAP-Modell des Fluges, rechnet
die App eins — dafür braucht es einen Interpreter mit `pycolmap`, getrennt vom
Python der App (`--colmap`); die Wheels gibt es für 3.12 in denselben Versionen
wie unter 22.04:

```bash
git clone git@github.com:LenaKremer98/PointCloudMerger.git ~/PointCloudMerger
sudo apt install python3-venv libimage-exiftool-perl   # exiftool: Geotags schneller
python3 -m venv ~/.venvs/colmap
~/.venvs/colmap/bin/pip install pycolmap==4.0.4 numpy==1.26.4 pillow==12.2.0
```

Liegt die venv woanders, zeigt `SUPER360_COLMAP_PYTHON` auf ihren Interpreter.

**Karte berechnen (FAST-LIO2).** Welche ROS-Distribution da ist, erkennt die
App selbst (`core/ros_umgebung.py`: ein gesourctes `ROS_DISTRO`, sonst
`/opt/ros/*/setup.bash`, Jazzy vor Humble). Sie erwartet die Workspaces unter
`~/ws_livox` und `~/fastlio2_ws` und sourct sie selbst — vor dem Start der App
muss nichts gesourct werden. Liegen sie woanders, zeigt `SUPER360_ROS_WS` auf
ihren Elternordner. Das Skript klont die Fremd-Repos auf den Ständen, mit denen
die Referenzkarten entstanden sind (Livox-SDK2 `6a94015`, livox_ros_driver2
`6b9356c`, FAST_LIO_ROS2 `18418bc`), und legt das Livox-SDK2 ohne sudo nach
`~/Livox-SDK2/install`; ein SDK unter `/usr/local` nimmt es, wenn schon eins da
ist. Kurzfassung von Hand:

```bash
# ROS 2 Jazzy (https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html)
sudo apt install ros-jazzy-ros-base ros-jazzy-rosbag2-storage-default-plugins \
                 ros-jazzy-rviz2 ros-jazzy-mavros-msgs ros-jazzy-pcl-ros \
                 libpcl-dev libeigen3-dev libapr1-dev libpython3-dev \
                 python3-colcon-common-extensions

# Livox-SDK2; gcc 13 braucht -include cstdint (das SDK nutzt uint8_t ohne #include)
git clone https://github.com/Livox-SDK/Livox-SDK2.git ~/Livox-SDK2
cd ~/Livox-SDK2 && mkdir -p build && cd build \
    && cmake .. -DCMAKE_CXX_FLAGS="-include cstdint" && make -j && sudo make install

# livox_ros_driver2 (liefert den Nachrichtentyp CustomMsg der Mid-360);
# "humble" wählt nur den CMake-Zweig, den es auch unter Jazzy gibt
mkdir -p ~/ws_livox/src
git clone https://github.com/Livox-SDK/livox_ros_driver2.git ~/ws_livox/src/livox_ros_driver2
cd ~/ws_livox/src/livox_ros_driver2 && source /opt/ros/jazzy/setup.bash && ./build.sh humble

# FAST_LIO_ROS2 mit der Konfiguration aus diesem Repo
mkdir -p ~/fastlio2_ws/src
git clone --recursive https://github.com/Ericsii/FAST_LIO_ROS2.git ~/fastlio2_ws/src/FAST_LIO_ROS2
cp config/fastlio/whs_dense.yaml ~/fastlio2_ws/src/FAST_LIO_ROS2/config/
cd ~/fastlio2_ws && source /opt/ros/jazzy/setup.bash \
    && source ~/ws_livox/install/setup.bash && colcon build
```

Das sqlite3-Plugin steht ausdrücklich da: Jazzy schreibt neue Bags als mcap,
die Drohnen-Bags sind sqlite3.

**`whs_dense.yaml` gehört nicht zu FAST_LIO_ROS2** — es ist die eigene
Konfiguration für die Super-Drohne (jeder Rohpunkt, volle Scans, Lidar-IMU-
Extrinsik der Mid-360) und liegt deshalb unter `config/fastlio/` in diesem Repo.
Ohne sie schlägt „Karte berechnen“ fehl. Nach einer Änderung neu bauen, der
Workspace ist ohne `--symlink-install` gebaut; `./installieren.sh --ros` merkt
eine geänderte `whs_dense.yaml` und baut neu.

Optional für die RViz-Wiedergabe: [EPIC](https://github.com/Robotics-STAR-Lab/EPIC)
als `~/EPIC_ros2` bauen — ohne dessen Nachrichtentypen bricht `ros2 bag play`
bei den Drohnen-Bags ab.

**Gaussian Splat.** Eigener Interpreter unter `~/.venvs/splat` mit torch 2.8.0
(cu128) und gsplat 1.5.3, aus den Quellen gebaut für sm_86, sm_89 und sm_120
(s. „Gaussian Splat → Voraussetzungen“). Das CUDA 12.8 dafür holt das Skript ohne
sudo aus NVIDIAs Archiven nach `~/.venvs/splat/cuda`; der NVIDIA-Treiber muss
CUDA 12.8 können (ab Version 570). Unter Python 3.12 legt `python3 -m venv` kein
setuptools mehr an, der Bau ohne Isolation braucht es aber:

```bash
sudo apt install python3-venv python3-dev build-essential
python3 -m venv ~/.venvs/splat
~/.venvs/splat/bin/pip install --upgrade pip setuptools wheel
~/.venvs/splat/bin/pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
~/.venvs/splat/bin/pip install numpy==2.2.6 pillow==12.3.0 ninja jaxtyping rich packaging
# CUDA 12.8 (nvcc, cudart, cccl, nvtx, profiler_api) nach ~/.venvs/splat/cuda, dann:
TORCH_CUDA_ARCH_LIST="8.6;8.9;12.0" CUDA_HOME=~/.venvs/splat/cuda PATH=~/.venvs/splat/cuda/bin:$PATH \
  ~/.venvs/splat/bin/pip install --no-build-isolation --no-deps --no-binary gsplat gsplat==1.5.3
```

**Tests (optional).**

```bash
sudo apt install xvfb
source ~/.venvs/super360/bin/activate
xvfb-run -a python3 scripts/test_cloud_view_steuerung.py
python3 -m core.meander        # jedes Modul in core/ und ui/ hat einen Selbsttest
```

### Im Docker-Image

Alles oben gibt es auch fertig als Images unter `docker/ubuntu-24.04/`, samt
Funktionstest; Bags, Cache und Bilder werden nur lesend eingebunden, Ausgaben
landen unter `--aus` bzw. dem angegebenen Ordner. Die Basis hat die App, die
anderen bauen darauf auf (`super360-u2404-basis`, `-ros`, `-colmap`, `-splat`):

```bash
docker build -f docker/ubuntu-24.04/basis.Dockerfile -t super360-u2404-basis:latest .
bash docker/ubuntu-24.04/pruefe_app.sh --daten ~/RosBagSuper_Gui --merger ~/PointCloudMerger
```

Das Image installiert die Python-Pakete in den Versionen aus
`docker/ubuntu-24.04/constraints.txt` (der getestete 22.04-Stand), damit die
Numerik-Proben bitgleich zum Vorher-Stand rechnen; `requirements.txt` bleibt
offen. Verglichen wird gegen `scripts/umbau/vorher`. Die gewollten Abweichungen
des Umbaus stehen in `scripts/umbau/erwartet_umbau.json` und
`erwartet_numerik.json`. Die Stufe `gpu` braucht das Bag und das Projekt, die
`core/colorizer_gpu.py` nennt; fehlt eins, wird sie mit Hinweis übersprungen
(anderer Ort des Bags: `--gpu-bag DIR`). Ohne die abgelegten Werte
`scripts/umbau/vorher/numerik_*.npz` entfällt der Numerik-Vergleich ebenso.
Am Ende steht `pruefe_app: alle Schritte bestanden`.

Karte berechnen (Workspaces unter `/opt/super360/ros`, `SUPER360_ROS_WS` ist
gesetzt) mit Vergleich gegen ein Referenz-Recording:

```bash
docker build -f docker/ubuntu-24.04/ros.Dockerfile -t super360-u2404-ros:latest .
docker/ubuntu-24.04/pruefe_karte.sh <bag> <ausgabe> [<referenz-recording>]
```

Mäander (venv unter `/opt/venvs/colmap`, `SUPER360_COLMAP_PYTHON` ist gesetzt)
auf der Kopie eines Cache-Projekts — das Projekt und die Bilder bleiben
unberührt:

```bash
docker build -f docker/ubuntu-24.04/colmap.Dockerfile -t super360-u2404-colmap:latest docker/ubuntu-24.04
docker run --rm --user "$(id -u):$(id -g)" \
    -v "$PWD":/super360:ro -v ~/PointCloudMerger:/home/super360/PointCloudMerger:ro \
    -v <projekt>:/projekt:ro -v <bilder>:/bilder:ro -v /tmp/maeander:/ziel \
    super360-u2404-colmap:latest \
    bash docker/ubuntu-24.04/pruefe_maeander.sh --modus neu /projekt /bilder /ziel
```

`--modus modell` färbt nur mit Modell und Lage des Projekts, `ausrichten`
behält das COLMAP-Modell, `neu` rechnet alles ab den Fotos. Das Skript vergleicht
mit dem Projekt: Lage je Kamera in Metern und Grad, Anteil und Farben der Ebenen.
Gaussian Splat steht unter „Gaussian Splat → Voraussetzungen“.

## Start

```bash
./run_gui.sh          # oder: python3 app.py (24.04: das python3 der venv)
```

Nur so startet die App; das Modul des Hauptfensters lässt sich nicht mehr
direkt aufrufen.

Kein ROS-Sourcing nötig — die GUI liest Bags über die `rosbags`-Bibliothek;
nur der FAST-LIO-Schritt startet intern Subprozesse mit ROS-Umgebung
(`/opt/ros/humble` bzw. `/opt/ros/jazzy`, `~/ws_livox`, `~/fastlio2_ws`).

Projekte liegen im Cache unter `~/RosBagSuper_Gui/rosbag_suite/cache`, umzuhängen
mit der Umgebungsvariable `SUPER360_CACHE_ROOT`.

## Bedienung im Überblick

Oben die Menüleiste (**Datei**, **Ablauf**, **Ansicht**, **Werkzeuge**, **Hilfe**),
rechts die Seitenleiste mit den Einstellungen. Jeder Abschnitt der Seitenleiste
klappt einzeln auf und zu, die Reihenfolge folgt dem Arbeitsablauf. Welche
Abschnitte offen sind, merkt sich das Projekt. **Werkzeuge → Einstellungen auf
Vorgabe** setzt die Werte des Projekts nach Rückfrage zurück; der Klappzustand
bleibt.

Während ein Schritt läuft (Karte, Einfärben, Ausrichten …), sind die übrigen
Befehle grau; ihr Tooltip endet dann mit „Gesperrt, solange ein Schritt läuft.“
Auch sonst nennt der Tooltip eines grauen Knopfes oder Menüeintrags, was fehlt,
etwa „Erst ein Rosbag öffnen.“ Fehlt ein Bestandteil auf dem Rechner (etwa ROS
für „Karte berechnen“ oder der Splat-Interpreter), sind dessen Befehle ebenfalls
grau, mit dem Hinweis „mit ./installieren.sh nachrüsten“; danach erkennt
**Werkzeuge → Installierte Teile prüfen** sie ohne Neustart. Abgebrochen wird über
den Knopf in der Statusleiste.

Das Menü **Ansicht** führt Farbe, Hintergrund, Bereich (die Reiter 3D-Karte,
360°-Video, GPS, Protokoll) und Kantenbetonung (EDL); Hintergrund und
Kantenbetonung ziehen mit dem Abschnitt **Anzeige** der Seitenleiste gleich. Dort
stehen außerdem „Nur eingefärbte Punkte“, „Anzeige-Voxel“ (dünnt nur die Anzeige
aus) und „Flugbahn zeigen“.

Die Seitenleiste ist frei in der Breite: am Trenner zur 3D-Ansicht ziehen, die
gezogene Breite bleibt erhalten (für alle Projekte). Breitere Leiste, breitere
Felder; wird sie schmal, rücken Knöpfe untereinander, und lange Haken- und
Knopftexte brechen um. Schmaler als der breiteste Abschnittskopf lässt sie sich
nicht ziehen. `Strg+B` (**Ansicht → Seitenleiste**) blendet sie ganz aus und
wieder ein.

Ganz oben rechts steht der **Explorationsgrad** des offenen Fluges — wie viel des
Zielgebiets die Drohne im Explorationsmodus gesehen hat (s. unten).

Unter **Werkzeuge → SAPOS-Zugang …** lassen sich die Zugangsdaten von SAPOS NRW
hinterlegen (s. „GPS, Georeferenz und Luftbild“).

Kurzbefehle: `Strg+O` Rosbag öffnen, `Strg+Umschalt+P` Projekt aus dem Cache,
`Strg+I` exportiertes Projekt öffnen, `Strg+Umschalt+O` zweiten Flug laden,
`F5` Karte berechnen, `F6` einfärben (360°-Kamera), `F7` Mäander einfärben,
`M` messen, `R` Ansicht zurücksetzen, `Esc` Messung weg, `Strg+H` Höhenschnitt
aufheben, `Strg+E` PLY/PCD speichern, `Strg+Umschalt+E` Projekt exportieren,
`Strg+P` 3D-Ansicht als Bild, `Strg+B` Seitenleiste, `Strg+Q` beenden.

## Bedienung (Ablauf in der Seitenleiste)

Die Abschnitte der Seitenleiste stehen in dieser Reihenfolge; dieselben Befehle
liegen im Menü **Ablauf** (Öffnen und Export unter **Datei**).

1. **Aufnahme** — **Rosbag öffnen …**: Bag-Ordner wählen (z. B.
   `rosbag_2026-07-11_15-37-07_seg0`). Vorhandene Cache-Artefakte
   (Karte/Farben/Panoramen) werden automatisch geladen.
2. **Karte (FAST-LIO2)** — **Karte berechnen**: FAST-LIO2-Lauf (Dauer ≈
   Bag-Länge / Abspielrate). Es darf nur eine Instanz laufen (Instanz-Sperre);
   alte FAST-LIO-Prozesse werden vorher beendet.
3. **Kamera-Kalibrierung** — ggf. „Automatisch kalibrieren (grob)“, mit
   „Überlagerung prüfen“ nachsehen.
4. **Zusammenführen (optional)** — zweiten Flug dazuladen und beide Karten zu
   einer machen.
5. **Einfärbung (360°-Kamera)** — „Einfärben“.
6. **Mäander-Einfärbung** — aus den Bildern eines DJI-Kartierungsfluges, s. unten.
7. **Gaussian Splat und Fusion** — s. unten.
8. **Mesh** — Dreiecksnetz der Wolke für den Schalter **Mesh** über der
   3D-Ansicht. „Mesh-Raster“, „Detail (Tiefe)“, „Ränder kürzen“ und „Laub als
   Punkte (Hybrid)“ legen fest, wie fein und was vernetzt wird.
9. **Export** — berücksichtigt „Nur eingefärbte Punkte".

Dazu die Abschnitte **Anzeige** und **Wiedergabe (RViz)** (s. unten). Der Reiter **GPS**
zeigt Ampel + Gründe; Georeferenzierung nur bei grün/gelb möglich. Dort liegt auch
der Knopf für das Luftbild unter der Karte (s. „Luftbild“).

## Explorationsgrad

Oben rechts in der Menüleiste steht die Kennzahl des Fluges: **welchen Anteil des
vorgegebenen Zielgebiets die Drohne beobachtet hat.** Sie wird beim Öffnen eines
Bags mitgerechnet (rund 3 s für 1000 Scans) und bleibt in jedem Bereich sichtbar.

![Explorationsgrad oben rechts](assets/explorationsgrad.png)

So entsteht der Wert (`core/exploration.py`, gleiche Rechnung wie die Auswertung
der Bachelorarbeit):

* Das **Zielgebiet** ist die Explorationsbox aus `/exploration/box`. Sie wird in
  Würfel von 0,5 m zerlegt — die Kartenauflösung von EPIC.
* Als **beobachtet** gilt ein Würfel, sobald ein LiDAR-Strahl ihn berührt hat:
  jeder Strahl vom Sensor (`/quad_0/lidar_slam/odom`) zum Messpunkt
  (`/quad0_pcl_render_node/cloud`) wird in Schritten einer halben Kante
  abgetastet. Bekannter Raum ist also der freie Raum entlang des Strahls **plus**
  die getroffene Oberfläche.
* Der **Explorationsmodus** sind die Zeiten, in denen EPIC wirklich flog:
  `FEEDING` aus `/epic/bridge_status`, ersatzweise `OFFBOARD` aus `/mavros/state`.
  Gezählt werden nur die Scans aus diesen Zeiten — der manuelle An- und Abflug
  davor und danach geht nicht in die Zahl ein.

Unter der Zahl steht immer, **worauf sie sich bezieht**: `Explorationsmodus` mit
seiner Dauer — oder `ganzer Flug`, wenn niemand autonom flog (die Brücke bleibt
dann in `HOLD`, die EPIC-FSM in `WAIT_TRIGGER`). Dieselbe Prozentzahl bedeutet in
beiden Fällen etwas anderes, deshalb steht der Bezug daneben und nicht im
Kleingedruckten. Die Farbe ist eine grobe Ampel: ab 85 % grün, ab 60 % gelb,
darunter orange.

Ein **Klick auf die Kachel** öffnet den vollen Bericht: Abmessungen und Volumen
des Zielgebiets, Dauer und Flugstrecke im Explorationsmodus, der Wert für den
ganzen Flug zum Vergleich, der Stand bei Beginn und Ende der Exploration und der
Zuwachs in Prozentpunkten. **Werkzeuge → Explorationsgrad neu berechnen** rechnet
am Cache vorbei noch einmal; sonst liegt das Ergebnis als `exploration.json` im
Projekt und ist beim nächsten Öffnen sofort da.

Drei Dinge gehören zur Zahl dazu:

* **Neben dem Volumen steht die Grundfläche.** Liegt der untere Teil der Box
  unter dem Boden, ist er prinzipiell nicht beobachtbar, und 100 % im Volumen
  sind nicht erreichbar. Die Draufsicht zeigt dann, ob das Gebiet trotzdem
  vollständig abgeflogen wurde.
* **Ohne EPIC im Bag gibt es keinen Grad.** Fehlen Box, Scans oder Flugbahn,
  zeigt die Kachel einen Strich und im Tooltip, was fehlt — das ist kein Fehler,
  ein reiner Kartierungsflug hat schlicht kein Zielgebiet.
* **Eine zusammengeführte Karte hat keinen Grad.** Er gilt je Flug; die Kachel
  zeigt einen Strich, und neu berechnen lässt er sich nur im Rosbag des einzelnen
  Flugs.

Nachgerechnet gegen `BA_Evaluation/auswertung_exploration.py` (dieselbe Bag,
dasselbe Raster), die Zahlen stimmen auf die Nachkommastelle überein:

| Flug | Explorationsmodus | ganzer Flug | Grundfläche (ganzer Flug) |
|---|---|---|---|
| `rosbag_2026-09-18_10-50-39` (neuester, 60,0 s autonom in zwei Abschnitten) | 92,1 % | 98,4 % | 100,0 % |
| `rosbag_2026-09-08_12-53-52` (ganz von Hand geflogen) | — (keine Phase) | 96,8 % | 100,0 % |
| `rosbag_2026-08-08_11-21-26_Flug6_Haus` (83,0 s autonom) | 59,7 % | 69,9 % | 99,2 % |

## 3D-Ansicht: Maus und Leiste

Die Maus steuert die Wolke **genau wie der VS-Code-Punktwolken-Viewer**
(`PointCloudMerger/vscode-pointcloud-viewer`):

| Eingabe | Wirkung |
|---|---|
| links ziehen | um den Zielpunkt drehen (Z oben, 0,006 rad je Pixel) |
| rechts ziehen, oder Umschalt/Strg und ziehen | in der Bildebene verschieben |
| Mausrad | zoomen (Abstand × exp(0,0012 · Δ), eine Raste ≈ 12 %) |
| `R` oder „Ansicht zurücksetzen“ | auf den Schwerpunkt, schräg von oben |
| `M` oder „Messen“ | Messen ein/aus; ein Klick ist ein Klick, solange die Maus unter 5 px bleibt — gedreht wird auch beim Messen |
| `Esc` | Messung verwerfen |

Oben liegt die **Leiste** wie dort:

* **Farbe** — Einheitsfarbe, Intensität, Höhe, RGB Onboard, RGB Mäander,
  Thermal Mäander, dazu dieselben Quellen aus dem Gaussian Splat und die Fusion
  (s. „Farbquellen“). Farbmodus und Farbquelle in einem; was das Projekt nicht hat,
  ist ausgegraut. Das Menü **Ansicht → Farbe** zieht mit.
* **Punkte** — 0,5 bis 10 px in Viertelschritten. Gebrochene Größen wirken
  wirklich (bei 1 / 1,5 / 2 px gemessen 18,6 / 22,2 / 23,4 % bedeckte Pixel).
* **Messen** (derselbe Schalter wie **Werkzeuge → Messen**, ohne Wolke grau) und
  **Ansicht zurücksetzen**.
* **Mesh** — zeigt statt der Punkte das Dreiecksnetz (Einstellungen im Abschnitt
  **Mesh**); gibt es für diese Einstellungen noch keines, wird es dabei gerechnet.
* **Luftbild** — blendet das Luftbild unter der Wolke ein und aus (s. „Luftbild“);
  grau, bis eines geladen ist.
* **Temperatur anzeigen** (Standard an) — über einem Punkt zeigt die Maus
  seine Temperatur, **in jedem Farbmodus**, sobald es eine Thermal-Mäander-Ebene
  mit Temperaturen gibt.

Ist die 3D-Ansicht schmal, bricht die Leiste in weitere Reihen um; der
Bedienhinweis am rechten Ende kürzt sich und verschwindet zuletzt ganz.

### Temperaturen

Die Thermalbilder der M30T sind radiometrische JPEGs: neben dem Palettenbild
tragen sie die Rohwerte des Sensors (APP3, 640 × 512 × 16 Bit) und die
kameraeigene Umrechnungstabelle Rohwert → Zehntelgrad (APP5). `core/temperatur.py`
liest beides, ohne DJI-SDK. Beim Einfärben bekommt jeder Punkt die Temperatur aus
demselben Bild und Pixel wie seine Farbe; sie liegt als
`colors_meander_thermal/temperatur.bin` neben der Ebene. Am DRZ-Flug: 64 % der
Punkte, 21,9 bis 37,3 °C (1.–99. Perzentil). Es ist die Temperatur, die auch
die DJI-App zeigt — mit dem Emissionsgrad, der in der Kamera eingestellt war.

Ältere Thermal-Ebenen haben noch keine Temperaturen; einmal neu einfärben.

## Messen

`M`, **Werkzeuge → Messen** oder **Messen** in der Leiste schaltet um. Zwei Klicks in die Wolke setzen die
Marken, dazwischen liegt eine Linie mit dem Abstand in Metern. Unter der
3D-Ansicht stehen beide Punkte in Originalkoordinaten, dazu Abstand, waagerechter
Anteil, Höhenunterschied und die Differenz je Achse. Ein dritter Klick fängt neu
an.

Genommen wird der Punkt, welcher dem Klick am nächsten liegt und dabei der
Kamera am nächsten steht — sonst greift man durch eine Wand hindurch. Gesucht
wird nur unter den **sichtbaren** Punkten: ein aktiver Höhenschnitt schließt
alles Weggeschnittene aus.

## Höhenschnitt

Rechts am Viewer liegt eine Leiste mit zwei Griffen, die die sichtbare
Höhenschicht aufspannen — damit lässt sich das Dach abnehmen und in ein Gebäude
hineinschauen. Die Höhen stehen in Metern an den Griffen.

| Eingabe | Wirkung |
|---|---|
| Griff ziehen | obere oder untere Schnittebene setzen |
| auf die Leiste klicken | den näher liegenden Griff dorthin holen |
| Mausrad über der Leiste | die ganze Schicht nach oben oder unten schieben |
| Doppelklick oder „alles" | Schnitt aufheben |

Geschnitten wird über Clipping-Ebenen auf der Grafikkarte, die Geometrie bleibt
also unberührt und das Ziehen ist auch bei Millionen Punkten flüssig. Die
Trajektorie hängt an einem eigenen Mapper und bleibt sichtbar.

## Mäander-Einfärbung

Zweite Art, die Wolke einzufärben: mit den Nadirbildern eines DJI-Kartierungs-
fluges statt aus der 360°-Kamera an Bord. Der Weg dahinter kommt aus dem Repo
[PointCloudMerger](https://github.com/LenaKremer98/PointCloudMerger) und läuft
hier ohne Eingriff durch:

```
Bilder ──► COLMAP ──► Kameraposen im willkürlichen Rahmen
                          │
   RTK-Geotags ───────────┤ Umeyama          → metrisch in ENU
                          ▼
   LiDAR-Karte ───────────┤ Drehung um die Hochachse + Verschiebung
                          ▼
   jeder Punkt ──► in das nadirnächste Bild ──► RGB
```

Zwischen ENU und der Karte bleibt nur eine Drehung um die Hochachse, weil beide
Rahmen lotrecht sind — das ENU per Definition, die Karte seit der Kippkorrektur
über die IMU. Vier Freiheitsgrade statt sieben, und die lassen sich suchen: grob
per Kreuzkorrelation über den Gierwinkel, fein über den Höhenunterschied zum
Rastermodell. Kein ICP über sechs Freiheitsgrade — das verkippt an Gebäudekanten
und zerstört die Lotrechte, die man geschenkt bekommt.

Der Weg: **Mäanderflug wählen …** (Ordner mit den `_V.JPG`; Knopf in Abschnitt 6
oder **Datei → Mäanderflug wählen …**), **Ausrichten**,
Ergebnis im Viewer prüfen, dann **Einfärben**. Ist noch kein COLMAP-Modell da,
wird vorher gefragt — bei 255 Bildern dauert die Rekonstruktion etwa eine halbe
Stunde und liegt danach im Arbeitsordner des Projekts.

**Auf die Gütezahl achten, nicht auf die Trefferquote.** Nach dem Ausrichten
steht im Protokoll, wie viele Fotopunkte auf der Oberfläche der Wolke liegen.
Bei einer Nadirbefliegung gehören sie dorthin, stimmt der Winkel sind es 70 %
und mehr. Liegt der Wert unter 40 %, sitzt die Ausrichtung falsch und das
Einfärben bricht mit einer Meldung ab, statt Minuten in eine verdrehte Lage zu
stecken. Die Trefferquote beim Einfärben taugt dafür nicht: sie liegt auch bei
einer um 60° verdrehten Lage bei 99,8 %, weil fast jeder Punkt in *irgendein*
Bild fällt.

Die Bewertung der Kandidaten liegt eng beieinander — in einem gemessenen Fall
gewann 154,53° mit 0,291 gegen die richtigen 92,35° mit 0,289. Wenn das
passiert: unter **Im Fenster justieren …** den Gierwinkel von Hand auf den Wert
der Grobsuche ziehen (der steht mit im Protokoll), **Lage übernehmen** und
danach **Feinausrichten** – es setzt bei der übernommenen Lage an. Ein erneutes
**Ausrichten** liest die gespeicherte Lage nur wieder ein; neu gesucht wird erst,
wenn die gespeicherte Lage (`align.json`) fehlt.

**Thermal** braucht keine zweite Rekonstruktion: beide Optiken sitzen auf
derselben Gimbal und lösen zusammen aus, nur die Brennweite ist eine andere.

**Die Handjustage wirkt erst nach dem Ausrichten.** Sie ist ein Zuschlag auf
die gefundene Lage — solange es keine gibt, ist der Knopf **Im Fenster
justieren …** ausgegraut, und darunter sagt der Lagetext, was fehlt. Reihenfolge
also: Flug wählen → **Ausrichten** → justieren → **Einfärben**.

Nach dem Ausrichten lädt das Programm die Bilder einmal stark verkleinert in den
Speicher (255 Stück in gut drei Sekunden, rund 40 MB) — für die Farbvorschau im
Ausrichtfenster. Die Karte im Hauptfenster bleibt beim Justieren unverändert.

### Im Fenster justieren (Ausrichtfenster)

**„Im Fenster justieren …"** öffnet ein eigenes Fenster, in dem beide Wolken
übereinander liegen — so wie in der Pipeline. Nur hier wird von Hand
justiert; das Hauptfenster bleibt dabei unberührt.

| Ansicht | was zu sehen ist |
|---|---|
| **Überlagerung** | Karte in Grau (hell = hoch), die Fotopunkte des Fluges in Magenta, mit eigener Thermallage zusätzlich in Orange |
| **Farbvorschau RGB** | die Karte, eingefärbt aus den RGB-Bildern mit der aktuellen Lage |
| **Farbvorschau Thermal** | dasselbe aus den Thermalbildern, mit der Thermallage |

**Navigation mit der Maus:** Mausrad zoomt zum Mauszeiger hin, links ziehen
dreht, rechts oder mittel ziehen (oder Umschalt + links) verschiebt,
Doppelklick passt die ganze Karte ein. Dazu Blickrichtungen (oben, vorn,
Seite, schräg), eine Punktgröße und oben links ein Maßstabsbalken in Metern.
Beim Justieren bleibt die Ansicht stehen — wo man hingezoomt hat, sieht man
die Wirkung des Reglers.

Gier, X und Y gibt es **zweimal**: eine Zeile für RGB, eine für Thermal. Alle
wirken sofort. Unter dem Bild stehen Winkel, Versatz und — je nach Ansicht — der
Abstand der Schwerpunkte oder die Trefferquote. Wer an einem Thermalregler
dreht, bekommt die Thermal-Farbvorschau. **Lage übernehmen** schreibt beide
Lagen zurück ins Hauptfenster, **zurücksetzen** stellt die Lage beim Öffnen
wieder her.

Solange im Hauptfenster ein Schritt läuft, ist **Lage übernehmen** gesperrt —
der Schritt rechnet mit der Lage; das Fenster bleibt mit seinen Reglern offen,
danach geht es. Es gibt höchstens ein Ausrichtfenster, ein zweiter Klick holt es
nach vorn. Wurde inzwischen neu ausgerichtet oder eingemessen, ersetzt der Klick
das Fenster durch eines mit der neuen Lage; stehen seine Regler anders als beim
Öffnen, ohne übernommen zu sein, fragt das Programm vorher. Beim Wechsel des
Projekts schließt das Fenster.

Gezeichnet wird als **Bild**, nicht mit einem zweiten 3D-Fenster. Zwei
OpenGL-Kontexte in einer Anwendung sind je nach Grafiktreiber und Sitzung eine
Quelle schwarzer Fenster. Das Bild rechnet numpy mit Tiefenpuffer, ein Bild aus
400.000 Punkten kostet einige zehn Millisekunden — genug, damit Drehen und
Zoomen der Maus folgen, und zuverlässig, geprüft sogar ganz ohne X-Server.

### Optik einmessen

Die Bilder eines Mäanderfluges passen erst zueinander, wenn die Optik stimmt.
Am DRZ-Flug (DJI M30T, 57 m) stimmte sie nicht:

* **RGB-Brennweite ~11 % zu kurz.** COLMAP hält die Optik bewusst fest (sonst
  wölbt sich die Rekonstruktion zur Kuppel) — aber mit dem Nennwert aus dem
  EXIF. Jedes Bild landet dadurch zu klein auf der Karte, am Rand um Meter und
  in jedem Bild in eine andere Richtung: die Bilder wirken **zueinander
  verzerrt**. Die Fotopunkte schweben aus demselben Grund knapp 4 m über der
  Lidar-Oberfläche.
* **Thermal schielt, ist verzeichnet und hat eine andere Brennweite.** Die
  Thermalkamera ist gegen die RGB-Kamera um rund 2° verdreht (2 m am Boden),
  ihr Objektiv hat eine kräftige Tonnenverzeichnung, und die Brennweite weicht
  vom EXIF ab. Bisher wurde mit der RGB-Pose, EXIF-Brennweite und ohne
  Verzeichnung gerechnet.

**„Optik einmessen“** (läuft nach dem ersten Ausrichten von selbst, rund eine
Minute) misst das nacheinander ein, siehe `core/optik.py`:

1. **Höhe** über den Laser-Entfernungsmesser der Drohne — jedes Bild trägt im
   XMP den Abstand zum Boden. Die Höhe muss zuerst feststehen: auf ebenem Boden
   lassen sich Brennweite und Flughöhe gegeneinander tauschen.
2. **RGB-Brennweite** über die Farbkonsistenz: jeder Kartenpunkt wird in alle
   Bilder projiziert, die ihn sehen; stimmt die Brennweite, widersprechen sich
   die Bilder am wenigsten.
3. **Thermaloptik** gegen das RGB-Bild desselben Auslösers — Brennweite,
   Hauptpunkt, Verzeichnung und Schielwinkel, über die Transinformation der
   Grauwerte. Geprüft an Bildpaaren, die nicht zum Einmessen dienten.

Das Ergebnis liegt in `meander/optik_kalibrierung.json`; der Maßstab steht im
Lagetext der Seitenleiste und an den Maßstab-Reglern im Ausrichtfenster,
Einfärben und Farbvorschau benutzen es. ODM/WebODM wurde erwogen und
verworfen: die M30T ist dort nicht unterstützt, eine gekoppelte Verarbeitung von
Weitwinkel und Thermal gibt es nicht, und SfM auf reinen Thermalbildern scheitert
an texturarmen Dächern.

### Automatisch bis zur Farbe

**„Automatisch: ausrichten bis zur Farbe“** macht alles hintereinander, rund
sechs Minuten: Ausrichten → Optik einmessen → Feinausrichten → Einfärben mit
Sichtprüfung. Jeder Schritt gibt es auch als eigenen Knopf. Fehlt noch das
COLMAP-Modell, fragt die Automatik einmal zu Beginn. Startet ein Schritt keinen
nächsten (Hinweis, verneinte Rückfrage), hält sie an, und im Protokoll steht
„Automatik angehalten — der nächste Schritt ist nicht gestartet.“; scheitert ein
Schritt selbst, steht dort „Automatik angehalten — der Schritt davor ist
fehlgeschlagen.“

**Feinausrichten** (`core/optik.py`, `feinausrichten`) legt das Fotomodell auf
die Karte — mit den Maßen, die den jeweiligen Freiheitsgrad wirklich festlegen:

| Freiheitsgrad | woran gemessen | DRZ-Flug |
|---|---|---|
| Neigung, Höhe | Fotopunkte auf der Lidar-Oberfläche (Punkt-zu-Ebene, robust) | −0,04°/−0,18° |
| Versatz in der Ebene | Kantenmaß (Farbkanten gegen Höhenkanten), zwei Stichproben gemittelt | +0,25/+0,45 m |
| Maßstab | Brennweite aus „Optik einmessen“ | 1,086 |
| Gier | bleibt aus dem Ausrichten | — |

Gier und Blockmaßstab werden bewusst **nicht** automatisch gesucht: gemessen
ist das Kantenmaß über ±0,5° Gier flach (zwei Stichproben fanden +0,15° und
+0,45°), und ein Blockmaßstab tauscht gegen Brennweite und Höhe — er zog die
Fotopunkte von der Oberfläche (50 % → 34 %). Übernommen wird eine Korrektur nur,
wenn die Farbkonsistenz der Bilder dabei nicht schlechter wird. Eine neue
Ausrichtung verwirft Feinausrichtung und Höhe und misst sie neu; Brennweite und
Thermaloptik bleiben, die gehören zur Kamera.

### Sichtprüfung beim Einfärben

Bisher bekam jeder Punkt die Farbe aus dem Bild, in dem er am nächsten zur
Bildmitte lag. Von einer Wand sieht dieses Bild aber nichts — davor liegt das
Dach. Das Dachmuster lief die Wände hinunter.

Mit **„Beim Einfärben Sichtbarkeit prüfen (Wände)“** (Standard, `core/sichtbar.py`):

1. Je Kamera wird aus der Karte eine Tiefenkarte gerechnet; ein Punkt bekommt
   nur Farbe aus Bildern, in denen er nicht verdeckt ist.
2. Unter diesen gewinnt das Bild, das am frontalsten auf seine Fläche blickt
   (Normale aus der Karte) — für Dächer die Kamera darüber, für Wände eine von
   der Seite.

Was keine Kamera sieht, bleibt **ungefärbt**: Unterholz, das Innere einer
Halle, das der Lidar durch Tor und Oberlichter gescannt hat, eine zweite
Dachschicht. Am DRZ-Flug rund 30 % der Punkte; von oben fehlt dadurch nichts
(0,2 %). Mit „Nur eingefärbte Punkte“ sind sie ausgeblendet. Ein Auffüllen vom
Nachbarn wurde ausprobiert und verworfen — es verteilte die Farbe weniger
zufällig sichtbarer Punkte zu Klecksen. Die Einfärbung dauert etwa dreimal so
lang; die Farbvorschau im Ausrichtfenster rechnet weiter ohne Sichtprüfung.

### Schieber statt Zahlenfelder

Jeder Versatz — Lage und Maßstab des Mäanderfluges (RGB und Thermal, im
Ausrichtfenster), Hauptpunkt der Optiken, Zusammenführen, Extrinsik — hat
**zwei Schieber**: einen groben für
den Weg und einen feinen für das letzte Stück (Meter bis auf den Zentimeter,
Winkel bis 0,005°, Maßstab bis 0,01 %). Der Wert ist die Summe; das Feld daneben
zeigt sie und nimmt einen getippten Wert an, „0“ setzt zurück.

### Eigene Lage für Thermal

Die Thermalbilder haben eigene Regler für Gier, X und Y — im Ausrichtfenster im
Kasten **Thermal — Zuschlag auf die RGB-Lage**. Sie sind
ein **Zuschlag auf die RGB-Lage**, keine zweite Lage daneben: beide Optiken
hängen an derselben Gimbal. Wird RGB neu ausgerichtet oder nachgezogen, zieht
Thermal mit, und in den Thermalreglern steht nur, was zwischen den Optiken
nicht passt. Mit **Lage übernehmen** bleibt der Wert im Projekt
(`meander/thermal_lage.json`) und wird
beim Einfärben für die Thermalebene verwendet; ihre `meta.json` hält ihn fest.

Das ist der Weg, wenn die automatische Ausrichtung danebenliegt: erst in der
Überlagerung grob schieben, bis Magenta auf Grau liegt, dann in der Farbvorschau
feinjustieren.

Im Ausrichtfenster bedeutet in der Farbvorschau **Grau: von keinem Bild
getroffen**, in der Überlagerung sind **Magenta** die Fotopunkte des Fluges.
Sieht man nur Grau, beantwortet ein Blick auf die magentafarbenen Punkte die
erste Frage sofort — liegen sie weit neben der Wolke, deckt der Mäanderflug
dieses Gebiet nicht ab; liegen sie darüber, stimmt die Ausrichtung nicht.

Die Regler im Ausrichtfenster sind ein **Zuschlag** auf die gefundene Lage, nicht die Lage selbst —
sonst würde jeder Zug auf dem vorigen aufbauen und man käme nie zurück. X, Y
und Z sind Meter; der grobe Schieber geht in Dezimetern, der feine in
Zentimetern. Beim DRZ-Datensatz deckt ein RGB-Pixel rund 5 cm Boden ab — der
feine Schieber bewegt also um Bruchteile eines Pixels. Die Maßstab-Regler sind
kein Zuschlag, sondern der Wert selbst; mit **Lage übernehmen** bleiben sie im
Projekt gespeichert.

In der Seitenleiste verschieben die Regler unter **RGB** und **Thermal** im
Unterblock **Hauptpunkt (wirkt beim nächsten Ausrichten)** den
Bildhauptpunkt in Pixeln. Das wirkt wie eine Verkippung der Kamera gegen die
Achse, die COLMAP angenommen hat, und die Verschiebung am Boden wächst mit dem
Abstand — anders als die Regler für Gier, X und Y im Ausrichtfenster, die starr schieben. Getrennt
je Optik, weil es zwei Objektive sind. Bewusst ohne Automatik: eine
Kennzahl dafür ist nicht zu finden, ein sonnenwarmes Dach ist thermisch
gleichmäßig und optisch strukturiert, ein Schatten umgekehrt.

## Gaussian Splat

Zweiter Weg zur Farbe, für beide Kameras: statt jeden Punkt aus einem Bild (Mäander)
oder dem Median weniger Frames (Onboard) zu holen, werden die Farben so gelernt, dass
**alle Bilder zugleich** erklärt sind. Abschnitt **Gaussian Splat und Fusion** in der
Seitenleiste, oder **Ablauf → Gaussian Splat und Fusion** (**Mäanderflug per Splat
einfärben**, **360°-Kamera per Splat einfärben**, **Beide in einem Splat einfärben**). Die Ergebnisse
sind eigene Ebenen neben der direkten Einfärbung, beide lassen sich umschalten und
vergleichen.

### Warum es besser sein kann — und wo nicht

Die direkte Projektion übernimmt alles, was im einzelnen Bild steckt:

| Fehler der direkten Projektion | Splat |
|---|---|
| Nähte, wo das Nachbarbild anders belichtet ist (Mäander), Belichtungsautomatik der 360°-Kamera (Onboard) | Belichtung je Bild wird mitgelernt (3×3-Matrix und Versatz), die Farbe bleibt frei davon |
| Pose oder Optik um Bruchteile eines Pixels daneben: Bilder wirken zueinander verzerrt | Posen je Bild werden gegen die feste Lidar-Geometrie nachgeführt |
| Spiegelungen, Glanz auf Dächern und Autos | landen in den blickabhängigen Anteilen, nicht in der Grundfarbe |
| Verdeckung: Onboard gar nicht behandelt, Mäander über eine Tiefenkarte | beim Rendern: eine verdeckte Gaussian bekommt keinen Gradienten und bleibt ungefärbt |
| Palette der Thermalbilder skaliert je Bild anders | gelernt werden Temperaturen in °C, gefärbt mit einer festen Palette |

Nicht besser wird, was in keinem Bild steht: ausgebrannter Himmel und Gegenlicht,
Unterholz, das Innere einer Halle, bewegte Autos zwischen Lidar- und Fotoflug. Und
**das Splat ist nicht feiner als sein Ankerraster**: bei 24 Mio. Punkten und 4 Mio.
Gaussians sind das rund 7 cm, der Mäanderflug löst am Boden 5 cm auf.

### Kein freies Splat

Ein Splat allein aus den Fotos legt seine Gaussians dahin, wo die Photogrammetrie
Oberfläche vermutet. Der erste Versuch in PointCloudMerger (Avata-360-Splat) ist genau
daran gescheitert: die Wolke ließ sich nicht auf die Lidar-Karte registrieren. Hier ist
die Geometrie die Karte selbst:

1. **Anker**: die Karte auf ein Voxelraster (ab 5 cm), der Schwerpunkt jeder Zelle wird
   eine Gaussian — eine flache Scheibe entlang der Normalen. Sie darf eine halbe Zelle
   entlang der Normalen gleiten, gelernt werden Farbe, Deckkraft, Form. Das Raster
   wächst, bis die Zahl passt: an der DRZ-Karte 12,9 Mio. Zellen bei 3 cm, gemessen
   wächst ihre Zahl mit dem Raster hoch 1,34 bis 1,69 (Bewuchs ist keine Fläche).
2. **Bilder als Lochkameras im Rahmen der Karte**. Mäander: die COLMAP-Kameras über
   dieselbe Kette wie beim Einfärben, entzerrt. Onboard: je Fisheye fünf Würfelseiten
   zu 90°, jede aus dem Zentrum ihrer Linse — kein Stitching, keine Parallaxe zwischen
   den Linsen. Frames werden nach Bewegung gewählt (0,3 m oder 8°).
3. **Maske je Bild**: nur Pixel, hinter denen die Karte eine Oberfläche hat; Onboard
   zusätzlich Bildkreis, Helligkeitsfenster und Himmelssaum aus dem Abschnitt
   **Einfärbung (360°-Kamera)** und, mit dem Haken **Drohnenteile ausblenden**, dieselbe
   Drohnenmaske wie beim Einfärben (s. „Drohnenteile im Bild“).
4. **Training** in einem eigenen Interpreter mit torch und gsplat
   (`scripts/splat_train.py`). Danach wird je Gaussian aufsummiert, wie viel sie zu den
   Bildern beigetragen hat; unter einem halben Pixel gilt sie als ungesehen, ihre
   Punkte bleiben ungefärbt. Abbrechen beendet das Training binnen Sekunden, auch
   wenn der Trainer gerade nichts ausgibt; nur ein Kernelbau von gsplat (beim
   allerersten Lauf, minutenlang) kann danach noch eine Weile weiterlaufen.

### Gegenprobe

Mit **„Gegenprobe mit zurückgehaltenen Bildern“** (Vorgabe an) wird zuerst ohne jedes
achte Bild trainiert (Onboard: jeden zehnten Frame). An diesen Bildern werden dann das
Splat und die direkte Projektion ohne dieselben Bilder gemessen — nur an Punkten, die
dort sichtbar sind und in beiden eine Farbe haben, und nach einem Belichtungsangleich je Bild, weil kein Verfahren die
Belichtung eines unbekannten Bildes kennen kann. Das Ergebnis steht im Protokoll und in
der `meta.json` der Ebene („Gegenprobe an … Bildern, … Punkte: Splat …, direkt …
(0–255) Abweichung nach Belichtungsangleich … — … besser um … %“). Danach wird mit allen
Bildern für die Ebene trainiert, die Zeit verdoppelt sich.

Damit die Probe fair bleibt, bekommt die direkte Projektion dabei die Tiefenkarte aus
allen Ankern: gefärbt wird nur eine Stichprobe, und aus verstreuten Punkten allein
entstünde keine Oberfläche — jeder verdeckte Punkt gälte als sichtbar, und der Vergleich
fiele zugunsten des Splats aus.

Onboard kann die direkte Einfärbung nicht ohne die Prüfframes neu gerechnet werden;
verglichen wird mit der vorhandenen Ebene, die diese Frames kannte. Die Probe begünstigt
dort die direkte Projektion.

### Fusion ohne Splat

**Fusionieren (ohne Splat)** im selben Abschnitt braucht keine GPU: es gleicht die
Onboard-Farben an den Mäander an und mischt nach Flächenlage — Dächer und Boden aus
dem Mäander, Fassaden aus der 360°-Kamera (`core/fusion.py`). Dafür braucht es eine
Farbebene der 360°-Kamera und eine des Mäanderfluges, sonst ist der Befehl grau; je
Seite wird die Splat-Ebene genommen, wenn es eine gibt. Das Ergebnis ist die Ebene
„RGB Fusion“. **Beide in einem Splat einfärben** lernt beides gemeinsam (Ebene
„RGB Fusion (Splat)“) und startet die Farbabbildung bei einer vorhandenen Fusion.
Passen die beiden Flüge inhaltlich nicht zusammen, taugt die Fusion nicht (s. unten).

### Stand der Prüfung

Nachgeprüft ohne GPU:

* Kamerakette und Entzerrung treffen die Projektion der Mäander-Einfärbung auf
  0,016 px; auf den echten Bildern liegen die projizierten Ebenen deckungsgleich.
* Das Training auf einer synthetischen Szene (CPU, eigener dichter Renderer): die
  Farben kommen trotz Belichtung 0,7 bis 1,3 je Bild auf 0,029 zurück (ohne Ausgleich
  0,045); der Boden unter einem Dach bekommt Gewicht 0,02 gegen 2,4 frei.
* Datensätze, Gegenprobe und Ebenen auf dem Projekt 09-08 12-53-52 mit
  einem Ersatz für das Training.

**Gemessen am is7-Projekt** (RTX 3060 Ti, 3,9 Mio. Gaussians, 4,4 GB auf der Karte),
Fehler an zurückgehaltenen Prüfbildern: für die Mäanderbilder der rohe L1-Fehler des
Renderings (Farbraum des Mäanders), für die Onboard-Bilder mit der gelernten Farbmatrix.

| Lauf | Schritte | Dauer | Mäander L1 | Mäander PSNR | Onboard L1 | gefärbt |
|---|---|---|---|---|---|---|
| nur Mäander | 3000 | 9 min | 0,0828 | 21,2 dB | – | 67 % |
| gemeinsam 1:1 | 3000 | 12 min | 0,0866 | 20,6 dB | 0,132 | 96 % |
| gemeinsam 4:1 | 3000 | 13 min | 0,0839 | 21,1 dB | 0,143 | 96 % |
| **gemeinsam 4:1** | 12000 | 37 min | **0,0795** | **21,5 dB** | 0,133 | 96 % |

„4:1“ heißt: der Mäander wird viermal so oft gezogen wie Onboard (Vorgabe). Je stärker
er zählt, desto näher kommt das gemeinsame Splat an die Mäander-Genauigkeit, bei
gleicher Abdeckung — Wände und Unterseiten sieht ohnehin nur Onboard.

Am is7-Projekt passen Onboard und Mäander inhaltlich schlecht zusammen: Onboard flog
am 08.09. in 2,5–3 m Höhe, der Mäander am 09.09., dazwischen wurden Autos umgeparkt,
und Hallendächer sieht Onboard nur von innen. Beide sind richtig ausgerichtet (der
blaue Container hat in beiden dieselbe Farbe), eine Farbabbildung zwischen ihnen
gibt es aber nicht — die Fusion ohne Splat taugt dort nicht, das gemeinsame Splat
schon.

### Voraussetzungen

Ein Interpreter mit torch und gsplat, gesucht unter `SUPER360_SPLAT_PYTHON`,
`~/.venvs/splat` und der venv im DRZ-Datensatz; **„GPU und Interpreter prüfen“** sagt,
was fehlt. Die Prüfung rechnet einen echten gsplat-Kernel: gsplat ist für bestimmte
Kartenarchitekturen gebaut, und ein Bau nur für eine RTX 50xx (sm_120) bricht auf
einer RTX 3060 Ti (sm_86) erst im Training mit „no kernel image is available“ ab.
Teilen sich Rechner die venv, für alle bauen (`./installieren.sh --splat` baut für
sm_86, sm_89 und sm_120; ein Bau nur für sm_86 läuft auch auf sm_89, etwa einer
RTX 4090 Laptop, nicht aber auf sm_120):

```bash
TORCH_CUDA_ARCH_LIST="8.6;8.9;12.0" CUDA_HOME=~/.venvs/splat/cuda PATH=~/.venvs/splat/cuda/bin:$PATH \
  ~/.venvs/splat/bin/pip install --no-build-isolation --no-deps --force-reinstall \
  --no-binary gsplat gsplat==1.5.3        # rund 15 Minuten
```

Ubuntu 22.04 und 24.04 nehmen dieselben Versionen: torch 2.8.0+cu128, gsplat 1.5.3
aus den Quellen gebaut mit nvcc ab 12.8 (erst das kann sm_120). Unter 24.04 (Python
3.12) legt `python3 -m venv` kein setuptools mehr an, der Bau ohne Isolation braucht
es aber: vorher `~/.venvs/splat/bin/pip install setuptools wheel ninja jaxtyping rich
packaging`. Fertig als Image (venv unter `/opt/venvs/splat`, gsplat für 8.6, 8.9 und
12.0), geprüft mit Selbsttest, gsplat-Kernel und einem Onboard-Splat über das
Hauptfenster:

```bash
docker build -f docker/ubuntu-24.04/splat.Dockerfile -t super360-u2404-splat:latest docker/ubuntu-24.04
MERGER=~/PointCloudMerger docker/ubuntu-24.04/pruefe_splat.sh <bag-ordner> <cache-projekt>
```

Sieht PyTorch keine GPU, weil kein `/dev/nvidiactl` da ist, und Secure Boot
ist an: das DKMS-Modul ist mit dem lokalen MOK-Schlüssel signiert, der eingeschrieben
sein muss —

```bash
sudo mokutil --import /var/lib/shim-signed/mok/MOK.der   # Passwort vergeben
# neu starten, im blauen MOK-Manager "Enroll MOK" bestätigen
```

Datensatz und Ergebnis liegen unter `<projekt>/splat/<ebene>/`, abgeleitet und jederzeit
löschbar; `vergleich/*.jpg` zeigt Prüfbild, Render und Differenz nebeneinander.

Mit 8 GB auf der Karte und wenig Arbeitsspeicher ist es knapp: ein Onboard-Datensatz
mit 3000 Würfelseiten wäre als Tensoren rund 5 GB, deshalb hält der Trainer Bilder nur
bis zu einem Drittel des freien Speichers im RAM und lädt den Rest je Schritt von der
Platte. Die
Ankergrenze ist aus demselben Grund auf 8 Mio. gedeckelt (Vorgabe 4 Mio. ≈ 1,4 GB auf
der Karte).

## Farbquellen

Mehrere Einfärbungen liegen nebeneinander im Projekt und lassen sich unter
**Ansicht → Farbe** oder in der Leiste über der 3D-Ansicht sofort umschalten:

| Quelle | woher |
|---|---|
| **RGB Onboard** | 360°-Kamera an der Super-Drohne, `colors/` |
| **RGB Mäander** | `_V.JPG` des DJI-Fluges, `colors_meander_rgb/` |
| **Thermal Mäander** | `_T.JPG` desselben Fluges, `colors_meander_thermal/` |
| **RGB Onboard (Splat)** | dieselben Frames, gemeinsam gelernt, `colors_onboard_splat/` |
| **RGB Mäander (Splat)** | dieselben `_V.JPG`, gemeinsam gelernt, `colors_meander_splat/` |
| **Temperatur Mäander (Splat)** | Temperaturen der R-JPEGs, `colors_meander_thermal_splat/` |
| **RGB Fusion** | Onboard an den Mäander angeglichen und gemischt, `colors_fusion/` |
| **RGB Fusion (Splat)** | beide Flüge in einem Splat, Farbe im Mäander, `colors_fusion_splat/` |

Nach dem Einfärben einer zusammengeführten Karte steht im Protokoll die Quote je
Abschnitt, nicht nur eine Gesamtzahl — sonst merkt man nicht, wenn ein ganzer
Flug leer geblieben ist. Bleibt alles leer, löst das Programm „Nur eingefärbte
Punkte" von selbst, weil die Ansicht sonst komplett verschwindet.

Angeboten wird nur, was berechnet ist. Der Export schreibt die angezeigte Ebene.

## Zusammenführen

Jeder Flug bekommt von FAST-LIO ein eigenes Weltsystem, verankert im ersten
Scan. Zwei Karten liegen darum beliebig zueinander, auch wenn sie dasselbe
Gebäude zeigen. Der Ablauf im Abschnitt **Zusammenführen (optional)** der
Seitenleiste (Laden unter **Datei**, der Rest unter **Ablauf → Zusammenführen**):

1. **Zweiten Flug laden …** — dessen Karte muss berechnet sein; ist sie es nicht,
   wird mit der zu erwartenden Dauer gefragt und FAST-LIO läuft direkt hier.
   Die zweite Wolke erscheint orange im Viewer. Der offene Flug braucht sein
   Rosbag (Lotrechte und Kamera kommen daraus) und muss ein Einzelflug sein:
   mehr als zwei Flüge kann das Programm nicht, ein schon zusammengeführtes
   Projekt wird abgelehnt.
2. **Automatisch ausrichten** — globale Suche (FGR über FPFH) plus ICP von grob nach
   fein. Dauert Sekunden bis Minuten. **Nur fein ausrichten (ICP)** verfeinert
   stattdessen die aktuelle Lage, was nach einer Handjustage reicht.
3. **X/Y/Z/Gier** schieben und drehen die zweite Wolke von Hand, mit sofortiger
   Vorschau. Gedreht wird um ihren eigenen Schwerpunkt.

Die zweite Wolke ist **orange und halbdurchsichtig** dargestellt. Orange heißt:
Vorschau, noch nicht übernommen. Sie gehört erst nach **Zusammenführen** zur Karte,
und bis dahin ändert kein anderer Schritt etwas an ihr — färbst du in diesem
Zustand ein, wird nur der offene Flug eingefärbt, und das Programm fragt vorher
nach. Über **Ansicht → Zweiten Flug (orange) zeigen** lässt sie sich ausblenden, ohne
sie zu verwerfen.
4. **Zusammenführen** schreibt eine gemeinsame Aufzeichnung und öffnet sie als
   Arbeitswolke. Sie lässt sich danach als Ganzes einfärben und exportieren;
   jeder Abschnitt wird mit der Kamera seines eigenen Bags eingefärbt.
5. **Zweiten Flug verwerfen** entfernt den dazugeladenen Flug wieder.

Was an der alten Wolke hing, gilt für die gemeinsame nicht: Farbebenen, Mesh und
Explorationsgrad fallen weg, auch die einer früheren Zusammenführung derselben
Flüge (Protokollzeile). Die Kachel zeigt einen Strich, weil der Grad je Flug gilt;
**Werkzeuge → Explorationsgrad neu berechnen** lehnt in einem zusammengeführten
Projekt ab. Die Extrinsik aus dem Abschnitt **Kamera-Kalibrierung** wird als
`extrinsic.json` des neuen Projekts gespeichert. Die Lage des Mäanderfluges bleibt
gültig, denn die gemeinsame Wolke liegt im Rahmen des offenen Flugs.

Nach dem Ausrichten stehen Trefferquote und Restfehler im Protokoll. Unter 0,3
Trefferquote überlappen die Wolken zu wenig — dann von Hand grob zusammenschieben
und „Nur fein ausrichten (ICP)" nachlaufen lassen. Ein Restfehler über 0,3 m heißt: die Lage stimmt
grob, sitzt aber nicht sauber.

Ein zusammengeführtes Projekt hat keinen einzelnen Bagpfad, unter dem man es
wiederfände — sein Schlüssel ist ein erfundenes „A+B". Es lässt sich deshalb nur
über **Datei → Projekt aus dem Cache öffnen …** (`Strg+Umschalt+P`) wieder öffnen;
die Liste zeigt alle Projekte des Caches und markiert die zusammengeführten.

Beim Laden liest das Programm die Abschnitte aus der `meta.json` der
Aufzeichnung, nicht aus dem Sitzungsgedächtnis. Nur so färbt jeder Abschnitt aus
der Kamera seines eigenen Bags — sonst bliebe der zweite Flug ungefärbt, weil es
in den Bildern des ersten keine Frames in seinem Zeitfenster gibt.

Grenzen: das 360°-Video und die GPS-Prüfung zeigen weiter den zeitlich ersten
Flug. Zeitlich überlappende Aufnahmen werden abgelehnt, weil die Scan-Reihenfolge
dann nicht mehr eindeutig wäre.

## Kippkorrektur

FAST-LIO richtet sein Weltsystem an der Sensorlage des ersten Scans aus, nicht an
der Schwerkraft. Steht der Livox schräg auf der Drohne, kippt die ganze Karte mit.
Seit dem 08.09.2026 ist er rund 40° gekippt montiert (gemessen 40,1° / 39,7° /
41,5°; davor durchgehend 0,3°–5,6°).

Die GUI misst die Lotrechte deshalb aus dem IMU-Ruhefenster am Bag-Anfang und
dreht die Karte beim Laden gerade — aber erst ab 10° Schräglage, damit die sauber
montierten Flüge unverändert bleiben. Im Protokoll steht dann eine Zeile wie
„Karte lotrecht gedreht: Livox war 40.1° schräg montiert". Gedreht wird nur das
Weltsystem, Einfärbung und Farb-Cache sind davon nicht betroffen.

## Kalibrierung

Die Double-Sphere-Kalibrierung liegt als Kopie in `calib/calib_result_new2.json`,
damit das Repo ohne das Stitcher-Projekt lauffähig ist. Benutzt wird nur diese
Datei; fehlt sie, warnt das Protokoll beim Start, und Panorama und Einfärbung
aus der 360°-Kamera sind nicht verfügbar.

## Extrinsik prüfen

Vor jeder Einfärbung wird die gespeicherte Kamera-Extrinsik geprüft (3–6 s): ein
kurzer Hillclimb startet dort und schaut, ob sie auf einem Gipfel der
Foto-Konsistenz sitzt. Die Güte steht danach im Protokoll, zusammen mit dem besten
erreichbaren Wert und dem Abstand dorthin.

Das ist nötig, weil der absolute Wert zwischen Flügen nicht vergleichbar ist: bei
`rosbag_2026-07-17_13-16-18_Flug0` stand 0,71 gespeichert und sah unauffällig aus,
während 0,84 möglich waren — die Extrinsik war 15,7° verdreht und kostete 26 %
Farbqualität. Erst ab 5° Abstand und 0,08 Vorsprung wird gewarnt; darunter lohnt
der Abbruch nicht (bei 2,5° sind es 3 %).

In einem zusammengeführten Projekt wird jeder Flug für sich geprüft, mit Bildpaaren
aus der Kamera seines eigenen Bags und denselben Schwellen. Je Flug steht eine
Gütezeile im Protokoll, und die Warnung nennt den Flug, der sie auslöst. Ebenso nimmt
**Automatisch kalibrieren (grob)** dort Bildpaare aus allen Flügen. Liegt das Bag
eines Flugs nicht mehr am Ort, wird ohne ihn geprüft bzw. kalibriert, mit einer
Protokollzeile.

Prüfung und Kalibrierung lassen die Drohnenteile weg, solange **Drohnenteile
ausblenden** gesetzt ist (s. „Drohnenteile im Bild“). An fünf Flügen verschob das die
gefundene Lage um 0,5–1,7°; die Farbstreuung derselben Punkte über sieben Frames
änderte sich dabei um −1,4 % bis +0,2 % — kein messbarer Gewinn, aber auch kein
Verlust.

Genauer als das braucht die Kalibrierung nicht zu sein. Unterhalb von etwa 0,5°
ändert eine Verschiebung die Farbqualität nur noch um Bruchteile eines Prozents,
und der Hebelarm zwischen Kamera und Lidar ist bei diesem Aufbau messbar null.

## Einfärbung und der weiße Himmel

Je Scan werden bis zu `K` zeitnächste Kamera-Frames plus zwei Konsens-Frames aus
±0,8 s gesampelt; je Punkt gewinnt der Farb-Median. Dazu kommen zwei Filter gegen
den Himmel, denn der Himmel liefert keine Lidar-Punkte — jede Farbe von dort ist
ein Fehlgriff:

* **Himmelssaum** (Standard 4 px) sperrt den Rand um ausgebrannte Flächen. Reines
  Weiß fängt „Helligkeit bis" schon ab; was Baumkronen weiß überzieht, ist der Saum
  daneben, wo Unschärfe und Farbsaum Himmel und Blattwerk zu Grauweiß mischen. Der
  Wert steht in der Seitenleiste, 0 schaltet die Sperre ab.
* **Vorrang für echte Oberflächen**: hat ein Punkt neben hellen, flauen Proben auch
  eine normale, bestimmen nur die normalen den Median. Punkte, für die es nur helle
  flaue Proben gibt (weiße Wand), bleiben unberührt.

Was das nicht repariert: die 360°-Kamera belichtet im Gegenlicht die ganze Szene
über, nicht nur den Himmel. Kronen bleiben dadurch blasser als in Wirklichkeit.

Gegen Blaulicht von Einsatzfahrzeugen (Nachtflug) gibt es einen dritten Filter: der
Haken **Blaulicht filtern** blendet den Unterblock **Blaulicht** mit Farbton,
Sättigung, Helligkeit und „Restblau neutralisieren“ ein. Proben im Blaubereich zählen
dann nur, wenn es für den Punkt keine andere gibt; **Standardwerte** setzt die am
Nachtflug eingestellten Werte. **Blaumaske zeigen** (auch unter **Ablauf →
Einfärbung (360°-Kamera)**, mit Bag immer frei) markiert im aktuellen Kamerabild
magenta, was als Blaulicht gilt.

### Drohnenteile im Bild

Arme, Motoren, Kabel, Akku und die Kamerahalterung stehen in jedem Kamerabild an
derselben Stelle. Ohne Maske färben sie die Punkte dahinter — als Streifen, die
von der Flugbahn aus in festen Richtungen über Boden und Wände laufen. Mit
**Drohnenteile ausblenden** (Vorgabe an) werden Proben dort verworfen. Punkte, die
dadurch keine Probe mehr haben, holt ein zweiter Durchgang aus Frames bei ±1,5, ±2,5
und ±3,5 s, in denen die Drohne anders steht; was auch dort nicht zu sehen ist,
bleibt ungefärbt statt drohnenfarben.

Gemessen an vier Flügen (09-08, Flug3, Nachtflug 09-19, OP-Saal): wo die Maske eine
Farbe deutlich ändert, liegt sie danach näher an unabhängigen Ansichten desselben
Punkts (mittlere Abweichung 58 → 27, 61 → 45, 64 → 44; nur bei Flug3 ohne Gewinn,
dort sind es 0,05 % der Punkte). Der zweite Durchgang färbt 0,2–3 % der Punkte nach;
deren Abweichung von den Nachbarpunkten sinkt von 40–74 auf 22–48 (normale Punkte
17–33). Der Anteil gefärbter Punkte ist danach so hoch wie ohne Maske oder etwas
höher. Kosten auf der GPU: 3–18 s mehr je Flug.

Die Maske wird je Bag automatisch bestimmt (1–3 s, danach für den Programmlauf
gemerkt): aus bis zu 80 Frames, zwischen denen sich die Drohne mindestens 0,3 m
bewegt oder 8° gedreht hat, gilt als Drohne, was in fast jedem Frame dasselbe
Muster zeigt — gemessen als lokale Korrelation gegen das Median-Bild, die sich um
wechselnde Helligkeit nicht kümmert. Flache Innenflächen (schwarze Motorgehäuse)
werden mitgefüllt, dazu 8 px Saum. An sechs Flügen (Tag, Nacht mit Blaulicht,
innen von Hand getragen) waren das 3–8 % des nutzbaren Bildkreises, mit dem von
Hand gehaltenen Akkukabel 11 %. **Zeigen** (auch **Ablauf → Einfärbung (360°-Kamera)
→ Drohnenmaske zeigen**) markiert die Maske im aktuellen Kamerabild magenta, den
nutzbaren Bildkreis gelb. Stand die Drohne den ganzen Flug (mehr als 25 % des Bildes
starr) oder gibt es weniger als 15 Frames mit Bewegung, gibt es keine Maske; das
Protokoll sagt es. Der Haken gilt ebenso für die Kamera-Kalibrierung, die
Extrinsik-Prüfung und den Onboard-Splat.

**Linsen** wählt, aus welchem Fisheye gefärbt wird: beide (Vorgabe), nur die vordere
oder nur die hintere. Vorne ist die Linse in Flugrichtung, bei diesem Aufbau die
rechte Bildhälfte (Linse 1); bestimmt wird das aus der Extrinsik. Wer die Drohne von
Hand vor sich herträgt, steht in der hinteren Linse und färbt sonst sich selbst in
die Wolke — dann **Nur vordere Linse**. Beim OP-Saal-Datensatz sinkt der gefärbte
Anteil damit von 63 auf 43 %. Gilt auch für den Onboard-Splat, nicht für die
Kalibrierung. Die Vorschauen (Drohnenmaske, Blaumaske) drehen die kopfüber
montierte Kamera aufrecht, beschriften vorne/hinten und dunkeln eine nicht benutzte
Linse ab.

## Projekt mitnehmen

**Datei → Projekt exportieren …** (`Strg+Umschalt+E`) kopiert alles Berechnete in
einen Ordner, den du weiterreichen kannst. Der Dialog zeigt je Teil die Größe,
weil der Unterschied zwischen mit und ohne Rosbag schnell 24 GB ausmacht:

```
<ziel>/
  super360.json      Manifest: was drin ist, woher es kommt, Kennzahlen
  projekt/           recording/, colors*/, pano_*/, meander/, extrinsic/settings
  bags/              nur wenn angehakt
  kalibrierung/      die verwendete calibration.json
```

Die Punktwolke ist immer dabei, ohne sie gibt es kein Projekt. Das **Rosbag ist
per Vorgabe nicht dabei** — es ist der Eingang, nicht das Ergebnis. Ohne Bag
bleiben Karte, Farben, Messen, Höhenschnitt und Export erhalten; das 360°-Video
und ein erneutes Einfärben brauchen es.

**Datei → Exportiertes Projekt öffnen …** (`Strg+I`) öffnet so einen Ordner **an Ort
und Stelle** — ohne Kopie in den Cache und ohne Rückfrage. Gearbeitet wird im
Ordner selbst, jede Änderung landet sofort dort: Einstellungen, Ausrichtung,
Handzuschlag, Optik, Einfärbungen. Mitgenommene Bags werden aus dem Ordner
benutzt, die Bagpfade in der `meta.json` darauf gezogen (auch auf einem anderen
Rechner, gesucht wird über den Ordnernamen). Fehlt ein Bag, sagt das Protokoll
welches, und das Projekt öffnet trotzdem — nur eben ohne die Schritte, die es
braucht.

Ein Zielordner, der nicht leer ist und kein Projekt enthält, wird abgelehnt statt
zugeschüttet.

## Wiedergabe in RViz

Der Abschnitt **Wiedergabe (RViz)** (auch unter **Werkzeuge → RViz-Wiedergabe**)
spielt das geöffnete Bag in RViz ab, samt live gestitchtem Pano. **Starten** ist ein
Schritt wie jeder andere; **Beenden** und **Wiederholen** (leert die Anzeige und
spielt von vorn) gehen auch, während ein anderer Schritt läuft. Darunter steht der
Zustand: „Läuft“, „Gestoppt“ oder „RViz offen — Bag durchgelaufen“. Solange Beenden
oder Wiederholen arbeitet, zeigt die Statusleiste das mit Fortschrittsbalken und
danach „Bereit“ — außer ein Schritt läuft, dann bleibt sie bei ihm. Hat das Bag
eine leere `metadata.yaml` (abgebrochene Aufnahme), wird sie vor dem Abspielen
einmal rekonstruiert. Dafür braucht es ROS 2 und EPIC (s. „Vor dem ersten Start“).

## GPS, Georeferenz und Luftbild

Alles zum GPS steht im Reiter **GPS**, von oben nach unten in der Reihenfolge, in der
man es braucht:

1. **Qualität:** Ampel, Kennzahlen und Gründe. Hat das Bag einen u-blox-Empfänger mit
   Rohdaten (`/gps/f9p/fix` und `/gps/f9p/ubx`), nimmt die App ihn statt des GPS am
   Flugregler und zeigt RTK Fixed/Float und die echte Genauigkeit.
2. **GPS verbessern (SAPOS NRW):** „Mit SAPOS nachrechnen (PPK)“ rechnet die
   Positionen aus den Rohdaten gegen die nächste SAPOS-Station nach (s. „PPK“).
   Darunter die SAPOS-Zugangsdaten.
3. **Georeferenzierung ausführen:** Lage über alle GPS-Fixe, für den LAS-Export in
   UTM (WGS84).
4. **Luftbild:** Lage aus den drei besten Fixen, dann an den amtlichen Karten
   verfeinert; das Luftbild liegt danach unter der Wolke, und der LAS-Export schreibt
   in ETRS89/UTM 32N mit genau dieser Lage (s. „Luftbild“).

Der Abschnitt **9 · Export** sagt in seiner Statuszeile, in welchem System LAS gerade
schreibt; es gilt, was zuletzt gerechnet wurde (Georeferenzierung oder Luftbild).

**Woher die Daten kommen:** Luftbild (DOP 10 cm), Gebäudeumrisse (ALKIS), Oberflächenmodell
(nDOM) und die Referenzdaten für PPK stammen von Geobasis NRW bzw. SAPOS NRW, alle als
Open Data unter der *Datenlizenz Deutschland – Zero 2.0*: frei nutzbar, auch weiterzugeben,
ohne Pflicht zur Quellenangabe. Die App lädt nur, was der Ausschnitt braucht, und legt
es im Projekt ab; dafür braucht sie Internet und einen Flug in Nordrhein-Westfalen.

**Für gute RTK-Aufnahmen:** Der F9P braucht freie Sicht nach oben und eine Antenne mit
Abstand zu Akku, Rechner und Kameras. Im Bag kommt ein guter Empfang mit 40–50 dB-Hz
an (der Bericht von PPK nennt den Wert); am 2026-12-14 waren es 28 dB-Hz: live gar
kein RTK, nachgerechnet nur 18 Epochen RTK Fixed und sonst Meter-Fehler. Live-RTK braucht Korrekturdaten auf der Drohne (etwa
SAPOS per NTRIP an den F9P); fehlen sie im Flug, hilft PPK, solange der UBX-Strom mit
RXM-RAWX aufgezeichnet ist.

**Kompass:** Die App nutzt ihn nicht. Im Bag vom 2026-12-14 war er von der Elektronik
an Bord stark gestört (Störfeld ~55 µT gegen ~18 µT waagrechtes Erdfeld) und die
Einbaulage zum LiDAR stimmt in `/tf_static` nicht; die Drehung aus GPS und Karte ist
ohnehin genauer, als ein Kompass sie liefern könnte. Brauchbar würde er für kurze
Flüge, bei denen das GPS die Drehung nicht festlegt — dafür müsste er kalibriert,
von der Elektronik abgerückt und seine Einbaulage eingetragen sein.

## Luftbild

Im Reiter **GPS** legt **„Luftbild an den 3 besten Fixen ausrichten“** das Luftbild
von Geobasis NRW (DOP, 10 cm, frei unter dl-de/zero-2.0) unter die Punktwolke. Es
braucht eine Karte, GPS-Fixe und Internet; das Bild bleibt im Projekt unter
`luftbild/` und wird je Ausschnitt nur einmal geladen. Danach springt die Ansicht
auf die 3D-Karte; der Knopf **Luftbild** in der Leiste blendet es ein und aus, der
Höhenschnitt lässt es stehen (unteren Griff hochziehen, dann verdecken die
Bodenpunkte es nicht mehr).

Ausgerichtet wird an **drei GPS-Fixen**: zwei legen die Drehung fest, der dritte
stützt ab. Gewählt werden die drei, die zusammen Lage **und** Drehung am
genauesten festlegen — kleine Unsicherheit, weit auseinander (je zwei mindestens
ein Viertel der Flugausdehnung und 20 s), Drohne möglichst ruhig. RTK-Fixe
gewinnen damit von selbst. Die drei stehen orange als „GPS 1–3“ in der Ansicht.
Gedreht wird nur um die Hochachse, die Höhe kommt nicht aus dem GPS: das Bild
liegt auf einer Ebene durch den Boden der Wolke.

**Feinausrichtung an der Karte:** Danach legt die App die Wolke an die amtlichen
Gebäudeumrisse (ALKIS) und das Oberflächenmodell (nDOM) von Geobasis NRW: Wände
sollen auf Gebäudekanten liegen, nichts höher schweben, als dort etwas steht, und
kein Bodenpunkt in einem Gebäude. Gesucht wird ±25 m um die GPS-Lage über alle
Gierwinkel; das dauert etwa eine Minute. Übernommen wird das Ergebnis nur, wenn es
eindeutig ist (genug Wände, kein ähnlich guter anderer Winkel, längs der Wände
bestimmt); sonst bleibt die GPS-Lage, und der Reiter GPS sagt warum. Am Bag vom
2026-12-14 rückte das die Wolke um 3,3 m und 1,25° — die Wände liegen danach auf
den Dachkanten des Luftbilds, vorher 2–3 m daneben. Über freiem Feld ohne Gebäude
gibt es nichts, woran sie sich halten könnte.

**LAS-Export:** Nach dem Luftbild schreibt **LAS speichern** in ETRS89/UTM 32N
(EPSG:25832) mit genau dieser Lage. „Georeferenzierung ausführen“ im Reiter GPS
überschreibt sie wieder mit der Lösung über alle GPS-Fixe (UTM WGS84).

Der Reiter GPS nennt danach Gier, erwartete Genauigkeit, die drei Fixe mit ihrer
Restabweichung, wie weit die übrigen Fixe abweichen (Kontrolle) und was eine
Lösung über alle Fixe ergäbe. Liegt keiner der drei als RTK-Fix vor, steht ein
Hinweis dabei: dann ist das Bild nur so genau wie das GPS.

**RTK-Empfänger:** Hat ein Bag neben einem NavSatFix-Topic `…/fix` den rohen
UBX-Strom `…/ubx` eines u-blox-Empfängers (ab 2026-12-14: `/gps/f9p/fix`,
`/gps/f9p/ubx`), nimmt die App diesen Empfänger statt des GPS am Flugregler und
liest aus dem UBX-Strom RTK Fixed/Float, Satelliten und die echte Genauigkeit
(hAcc). Der Reiter GPS zeigt dann unter „eph“ diese Genauigkeit in cm.

Grenzen: nur Nordrhein-Westfalen (anderswo meldet die App das, ohne etwas zu
laden). Das Luftbild steht in ETRS89. Fixe mit Korrekturdaten (DGPS, RTK
Float/Fixed) kommen von SAPOS und stehen schon in ETRS89; Fixe ohne Korrekturen
stehen im ITRF und werden umgerechnet (2026 rund 0,9 m). Das entscheidet die App je
Fix.

**SAPOS-Zugang:** Im Reiter **GPS** unter „GPS verbessern (SAPOS NRW)“ (Knopf
„SAPOS-Zugangsdaten …“) oder unter **Werkzeuge → SAPOS-Zugang …** lassen sich
Nutzerkennung und Passwort von SAPOS NRW hinterlegen (Registrierung kostenlos unter
registrierung.saposnrw.de) und mit „Anmeldung prüfen“ testen. Sie liegen in
`~/.config/super360studio/sapos_zugang.json`, nur für dich lesbar, nie im Projekt
oder in einem Export. Gedacht sind sie für Daten einer virtuellen Referenzstation
direkt am Flugort (1 s, sofort verfügbar); die SAPOS-Webanwendung gibt die aber nur
als Bestellung in der Web-Oberfläche heraus, das ist noch nicht angebunden. Das
Nachrechnen (PPK, s. unten) braucht keinen Zugang, es nimmt die offenen Tagesdaten.

## PPK: GPS mit SAPOS nachrechnen

Im Reiter **GPS** unter „GPS verbessern (SAPOS NRW)“ rechnet **„Mit SAPOS
nachrechnen (PPK)“** die Positionen des F9P aus seinen Rohdaten nach (UBX-Strom
`/gps/f9p/ubx` im Bag), gegen die nächste SAPOS-Referenzstation. Deren Tagesdaten
(15 s) holt die App ohne Anmeldung aus dem offenen SAPOS-Archiv; sie erscheinen dort
mit einigen Tagen Verzögerung. Das Ergebnis bleibt im Projekt (`ppk/`) und gilt beim
nächsten Öffnen wieder; der Haken **„Nachgerechnete Positionen verwenden“** schaltet
zu den Originalfixen des Empfängers zurück. Georeferenz und Luftbild rechnen danach
mit den gewählten Fixen; ein vorhandenes Luftbild wird beim Umschalten verworfen.

Jede nachgerechnete Position wird an der LiDAR-Bahn geprüft: Passt sie dort nur auf
Meter, bekommt sie diese Meter als Unsicherheit, auch wenn RTKLIB Zentimeter angibt.
Der Bericht nennt Referenzstation und Abstand, wie viele Epochen Fixed, Float und DGPS
wurden, den Rest gegen die LiDAR-Bahn und die Signalstärke am F9P.

**Ergebnis am Bag 2026-12-14:** 18 Fixed, 535 Float, 489 DGPS; der Rest gegen die
LiDAR-Bahn sinkt von 9,7 m auf 3,9 m, Zentimeter gibt es nicht. Grund ist der
Empfang: GPS L1 kommt mit 28 dB-Hz an (eine freie Antenne hat 40–50), nur 9
Satelliten je Epoche. Antenne, Kabel und freie Sicht nach oben prüfen; die Aufnahme
lief getragen zwischen Gebäuden und unter Bäumen.

**RTKLIB** (rtklibexplorer demo5, b34k) wird gebraucht und ist nicht Teil von
`installieren.sh`. Einmal bauen, ohne sudo (braucht gcc und make, sonst vorher
`sudo apt install build-essential`):

```bash
git clone --depth 1 --branch b34k https://github.com/rtklibexplorer/RTKLIB.git ~/rtklib-b34k
make -C ~/rtklib-b34k/app/consapp/convbin/gcc
make -C ~/rtklib-b34k/app/consapp/rnx2rtkp/gcc
mkdir -p ~/rtklib-b34k/bin
cp ~/rtklib-b34k/app/consapp/convbin/gcc/convbin ~/rtklib-b34k/bin/
cp ~/rtklib-b34k/app/consapp/rnx2rtkp/gcc/rnx2rtkp ~/rtklib-b34k/bin/
```

Die App sucht `convbin` und `rnx2rtkp` in `~/rtklib-b34k/bin`, in `$SUPER360_RTKLIB`
und im PATH; fehlen sie, sagt der Tooltip des Knopfes das.

## Cache

Der Cache liegt **außerhalb** des Repos, per Default unter
`~/RosBagSuper_Gui/rosbag_suite/cache`. Ein anderer Ort geht über
die Umgebungsvariable `SUPER360_CACHE_ROOT`.

`<cache_root>/<bagname>-<pfad-hash>/` enthält `recording/` (Punkte/Posen),
`colors/`, `pano_1920/` (gestitchte JPEGs, Breite fest 1920 px), `extrinsic.json`,
`settings.json`, `exploration.json` (Explorationsgrad), `luftbild/` (Luftbild, ALKIS, nDOM)
und `ppk/` (nachgerechnete GPS-Positionen). Direkt in `<cache_root>` liegt `sapos/` mit den
Stationsdaten und Tagesdateien von SAPOS. Löschen ist jederzeit
erlaubt (wird neu berechnet). Direkt in `<cache_root>` steht `seitenleiste.json`
mit der gezogenen Breite der Seitenleiste.

Ein fehlgeschlagener/abgebrochener FAST-LIO-Lauf lässt eine vorhandene
Aufzeichnung unangetastet (Schreiben in `recording.tmp`, Promotion nur bei
Erfolg).

## Bekannte Grenzen

- **GPS ist in allen bisherigen Aufnahmen tot.** Nachgezählt am 2026-09-18 über
  alle 27 Bags in `~/RosBagSuper`: kein einziger Fix mit einer Position, überall
  `lat=lon=0`, `status=-1`, `fix_type=0`, 0 Satelliten, `eph=epv=9999`
  (Sentinel), und `/mavros/global_position/global` bleibt leer. `fix_type=0`
  heißt in MAVLink nicht „kein Fix" (das wäre 1), sondern **kein GPS-Gerät
  erkannt** — es ist also kein Empfangsproblem, sondern der Empfänger meldet
  sich beim Autopiloten gar nicht. Die GUI zeigt das als „GPS unbrauchbar" mit
  Gründen; Georeferenzierung und LAS-Export in UTM sind damit nicht möglich.
  Ab Dezember 2026 gibt es GPS: die Bags vom 2026-12-09 (Flugregler, 3D-Fix) und
  2026-12-14 (zusätzlich u-blox F9P). Im F9P-Bag vom 2026-12-14 kam **keine
  RTK-Lösung** zustande: alle 1735 NAV-PVT-Meldungen haben carrSoln=0 und
  diffSoln=0 (keine Korrekturdaten angekommen), Genauigkeit 2,3 m im besten Fall,
  6,1 m im Median. Das Luftbild liegt dort 4–8 m neben der Wolke; die Drehung passt.
- Luftbild, Kartenausrichtung und PPK gehen nur in Nordrhein-Westfalen (Daten von
  Geobasis NRW und SAPOS NRW). Die Kartenausrichtung braucht Gebäude mit Wänden in der
  Wolke und richtet die Höhe nicht aus. PPK braucht den UBX-Strom des F9P mit
  Rohdaten und RTKLIB; die offenen SAPOS-Tagesdaten erscheinen erst nach einigen
  Tagen. Daten einer virtuellen Referenzstation mit dem SAPOS-Zugang sind noch nicht
  angebunden (die Webanwendung hat dafür keine Schnittstelle).
- Kamera↔Lidar-Extrinsik ist nicht werksseitig kalibriert; „Automatisch
  kalibrieren (grob)“ ist grob (Rotation, ±wenige Grad) — Feinjustage über die
  Schieber im Abschnitt **Kamera-Kalibrierung**, Ergebnis wird pro Bag gespeichert.
- Colorization hat keine Occlusion-Behandlung; bewegte Objekte können
  Farbschlieren bekommen.
- Der obere Polbereich (~5 %) des Panos ist physikalisch von keiner Linse
  abgedeckt (Sensor beschneidet die Fisheye-Kreise).
- Beim Zusammenführen wird nur eine starre Transformation gesucht. Driftet eine
  der beiden LIO-Karten in sich, lässt sich das damit nicht geradebiegen.

## Architektur

Siehe `ARCHITECTURE.md` (Module, Datenformate, Konventionen). Kern Qt-frei
(`core/`), UI in `ui/`, FAST-LIO-Recorder in `scripts/record_fastlio.py`.
