# Super360 Studio — Architektur (VERBINDLICH)

PyQt5-GUI: Rosbag → FAST-LIO2 (dichteste Punktwolke) → 360°-Pano-Player → Einfärbung
der Punktwolke aus den 360°-Bildern (mit Helligkeitsfilter) → GPS-Qualitätsprüfung +
Georeferenzierung → Export. Alle UI-Texte DEUTSCH.

Dieses Dokument friert die Interfaces ein. Module werden parallel implementiert —
**Signaturen, Dateiformate und Konventionen hier sind bindend.** Wer abweichen muss,
dokumentiert es in seinem Abschlussbericht.

## Verzeichnis

```
Super360Studio/
  app.py                 # Einstieg (einziger Start): QApplication, qdarktheme.setup_theme("dark"), MainWindow
  run_gui.sh             # Launcher: python3 app.py
  ARCHITECTURE.md
  core/                  # KOMPLETT Qt-frei (import PyQt5 verboten). Fortschritt via Callbacks.
    __init__.py
    gemeinsam.py         # Kleinhelfer aller core-Module (atomares JSON, Abbruch, Fortschritt, Grau …)
    kalibrierung.py      # welche Kamera-Kalibrierung gilt: CALIB_CANDIDATES, default_calib
    installation.py      # welche Teile installiert sind (ROS, Mäander, COLMAP, Splat)
    bag_reader.py        # rosbags-basiert (kein ROS-Sourcing nötig), ThreadLocalBag
    recording.py         # Datenformat der FAST-LIO-Aufzeichnung, Kippkorrektur
    fastlio_runner.py    # Subprozess-Orchestrierung fast_lio + bag play + Recorder
    stitcher.py          # Double-Sphere-Kamera + Equirect-Stitcher (cv2.remap)
    colorizer.py         # Punktwolken-Einfärbung aus Dual-Fisheye, Helligkeits- und Himmelsfilter,
                         # Extrinsik prüfen und grob kalibrieren
    colorizer_gpu.py     # dieselbe Einfärbung auf der Grafikkarte (OpenCL), bitgleich zur CPU
    drohnenmaske.py      # starre Drohnenteile im Kamerabild finden (Einfärben, Kalibrierung, Splat)
    ebenen.py            # Farbebenen-Dateien: lesen, schreiben, Temperatur, prüfen
    georef.py            # GPS-Qualitätsprüfung + Ausrichtung LIO-Trajektorie ↔ ENU, Export
    luftbild.py          # Luftbild (Geobasis NRW) an den 3 besten GPS-Fixen unter die Karte legen
    karte.py             # Wolke an ALKIS-Gebäuden und nDOM ausrichten (Feinlage des Luftbilds)
    sapos.py             # SAPOS NRW: Zugangsdaten, Referenzstationen, RINEX aus dem Archiv
    ppk.py               # F9P-Rohdaten mit RTKLIB gegen SAPOS nachrechnen, an der LiDAR-Bahn prüfen
    merge.py             # zwei Aufzeichnungen ausrichten (Lotausgleich, FGR+ICP) und zusammenschreiben
    meander.py           # Hülle um colorize_pipeline: DJI-Mäanderflug → Farbebene
    optik.py             # Optik der Mäanderkameras einmessen: Höhe, Brennweite, Thermalkamera
    sichtbar.py          # Mäander-Einfärbung mit Verdeckung und Blickwinkel
    temperatur.py        # Temperaturen aus den R-JPEGs der DJI-Thermalkamera
    splat.py             # Einfärben über ein Gaussian Splat auf den Ankern der Karte
    fusion.py            # Onboard an Mäander angleichen und nach Flächenlage mischen
    mesh.py              # Dreiecksnetz aus der Punktwolke, Farben je Ebene
    exploration.py       # Explorationsgrad: beobachteter Anteil des Zielgebiets
    project.py           # Session/Cache-Verwaltung pro Bag
    bundle.py            # Projekt als Ordner exportieren und an Ort und Stelle öffnen
    rviz_player.py       # RViz-Wiedergabe: rviz2 + ros2 bag play als Subprozesse
  scripts/
    record_fastlio.py    # Standalone rclpy-Recorder (läuft in ROS-Umgebung als Subprozess)
    splat_train.py       # Splat-Training (torch + gsplat, eigener Interpreter, Subprozess)
    pano_publisher.py    # stitcht das Pano live und sendet es für RViz (Subprozess der Wiedergabe)
    rviz_clear.py        # leert die RViz-Anzeigen vor dem Wiederholen (Subprozess der Wiedergabe)
    pruefe_installation.py         # prüft, ob alles für die App da ist, und sagt, was fehlt
    test_cloud_view_steuerung.py   # Test der 3D-Ansicht (Steuerung, Leiste, Temperatur), X-Server/xvfb
    umbau/               # Prüfwerkzeuge des Umbaus und Vorher-Stand (s. Teststrategie)
    versuche/            # Versuchsskripte zu den Nachtbildern des Mäanders, nicht Teil der App
  ui/                    # PyQt5
    __init__.py
    main_window.py       # MainWindow: Zustand, Aufbau, Seitenleiste, Schließen (s. u.)
    fenster/             # Mixins des Hauptfensters, je Fachbereich ein Modul (s. u.):
      __init__.py        #   Regeln der Mixins
      grundgeruest.py    #   Protokoll, Freigabe, Arbeiter starten, Befehlsknöpfe
      einstellungen.py   #   Einstellungstabelle, Laden und Speichern
      projekt.py         #   Abschnitte Aufnahme und Karte; Bag/Projekt öffnen und exportieren
      kalibrierung.py    #   Abschnitt Kamera-Kalibrierung
      zusammenfuehren.py #   Abschnitt Zusammenführen
      einfaerbung.py     #   Abschnitt Einfärbung (360°-Kamera), Blaulicht
      maeander.py        #   Abschnitt Mäander-Einfärbung: Schritte, Automatik, Einfärben
      maeander_justage.py #  Lage und Optik des Mäanderflugs, Ausrichtfenster öffnen
      splat.py           #   Abschnitt Gaussian Splat und Fusion
      mesh.py            #   Abschnitt Mesh, Mesh in der 3D-Ansicht
      export.py          #   Abschnitt Export, Statuszeile Georeferenz
      luftbild.py        #   Luftbild unter der Karte (Knopf im Reiter GPS)
      sapos.py           #   Werkzeuge ▸ SAPOS-Zugang, GPS mit SAPOS nachrechnen (PPK)
      anzeige.py         #   Abschnitt Anzeige, Farbebenen, Farbe und Punktgröße, Menü Ansicht
      wiedergabe.py      #   Abschnitt Wiedergabe (RViz), eigener RViz-Arbeiter
      autotest.py        #   Autotest-Haken (SUPER360_AUTOTEST)
    jobs.py              # Worker: der QThread-Arbeiter aller langen Schritte
    menubar.py           # Befehlstabelle BEFEHLE, baue(win), schalte(actions, zustand, busy)
    bausteine.py         # Bausteine der Seitenleiste (Knöpfe, Felder, Unterblock, still_setzen …)
    collapsible.py       # Section/SectionStack: einklappbare Abschnitte und Unterblöcke
    feinregler.py        # FeinRegler (grober + feiner Schieber) und Rasterfunktionen
    cloud_view.py        # CloudView(QWidget): VTK-Punktwolken-Viewer mit Leiste
    pano_view.py         # PanoView(QWidget): 360°-Player mit Zoom
    gps_panel.py         # GpsPanel(QWidget): Qualitätsbericht + Georeferenzierung + Luftbild
    explorationsgrad.py  # Kachel oben rechts in der Menüleiste: Explorationsgrad
    meander_align_window.py  # Ausrichtfenster des Mäanderflugs: Handjustage, Farbvorschau
    bundle_dialog.py     # Dialog für den Projekt-Export
    sapos_dialog.py      # Dialog SAPOS-Zugang: Nutzerkennung und Passwort hinterlegen, prüfen
  calib/                 # Double-Sphere-Kalibrierung calib_result_new2.json (die einzige, die gilt;
                         # s. core/kalibrierung.py) und zwei ältere, die der Code nicht liest
  config/                # playback.rviz, fastlio/whs_dense.yaml
  assets/                # Anwendungs-Icon, Bilder der README

<cache_root>/<bag_name>-<hash>/   # ausserhalb des Repos, s.u.
                         # Default: ~/RosBagSuper_Gui/rosbag_suite/cache
                         # ueberschreibbar via SUPER360_CACHE_ROOT
<cache_root>/seitenleiste.json    # gezogene Breite der Seitenleiste, app-weit
```

## Fakten (verifiziert, nicht neu recherchieren)

- Bag (ROS2 Humble, sqlite3): Topics
  `/paycam/image_raw/compressed` sensor_msgs/CompressedImage, JPEG 3040×1520, ~20.4 fps.
  Layout: 2 kreisförmige Fisheyes nebeneinander, SPLIT_X=1520, links=cam0, rechts=cam1,
  je 1520×1520, Kreis Ø≈1520 zentriert bei x≈760/2280.
  `/mavros/global_position/raw/fix` NavSatFix 5 Hz; `/mavros/gpsstatus/gps1/raw`
  mavros_msgs/GPSRAW 5 Hz; `/livox/lidar` livox CustomMsg 10 Hz; `/livox/imu` 200 Hz.
- Referenz-Bag: `~/RosBagSuper_Gui/rosbag_2026-07-11_15-37-07_seg0`
  (46 s, 944 Kamera-Frames, 463 Scans). GPS darin TOT (fix_type=0, 0 Sats, lat/lon=0).
- Kalibrierung (Double-Sphere "ds", Basalt-JSON): nur `calib/calib_result_new2.json`
  im Repo (`core.kalibrierung.CALIB_CANDIDATES`, `default_calib()`; fehlt sie, wirft
  `default_calib` einen RuntimeError, das Fenster startet ohne Pano und Einfärbung).
  Basalt-Kalibrierung vom 2026-07-25 mit photometrisch verfeinerter Extrinsik und
  Vignette-Profil (`value0.vignette`).
  JSON: `value0.T_imu_cam` (Liste, [0]=Identität⇒"imu"-Frame==cam0, [1]=Pose cam0→cam1,
  px..qw), `value0.intrinsics[i].intrinsics` = {fx,fy,cx,cy,xi,alpha}. Referenz-Numpy-Code:
  `Super360_Stitcher_rosbag/work/refine_extrinsic.py` (ds_project, rays) und `work/panoviewer.py`.
- FAST-LIO2: ws `~/fastlio2_ws`, Livox-Typen `~/ws_livox`.
  Start: `ros2 launch fast_lio mapping.launch.py config_file:=whs_dense.yaml rviz:=false`.
  Dichteste Daten: `/cloud_registered_body` (PointCloud2 XYZI, IMU-Frame, volle
  unverdünnte Scans, unabhängig von dense_pub_en) + `/Odometry` (nav_msgs, Pose des
  IMU-Body in `camera_init`); Stempel beider Topics sind IDENTISCH (lidar_end_time) →
  1:1-Matching über exakte (sec,nanosec). Erste(r) Scan(s) publizieren nicht (Init).
  PCD-Save im Code ist tot — NICHT verwenden. Publisher-QoS: RELIABLE depth 20.
  Lidar-IMU-Extrinsik (whs_dense.yaml): extrinsic_T=[-0.011,-0.02329,0.04412], R=I.
- Host-Python: numpy 2.2.6, cv2 4.12, PyQt5 5.15.6, vtk 9.1 (+QVTKRenderWindowInteractor
  funktioniert, getestet), pyqtgraph 0.12.4, open3d 0.19, scipy 1.14, rosbags 0.11.2,
  qdarktheme (pyqtdarktheme), pyproj, laspy. KEIN pyvista/PySide6.
  mavros_msgs .msg-Definitionen: `/opt/ros/humble/share/mavros_msgs/msg/GPSRAW.msg`
  (rosbags braucht register_types aus dieser Definition; Abhängigkeit
  `sensor_msgs/NavSatStatus` ggf. mitregistrieren).
- Hardware: Die App läuft auf mehreren Rechnern, die sich das Home-Verzeichnis
  teilen (Cache, venvs, Workspaces), mit verschiedenen NVIDIA-Karten: RTX 3060 Ti
  (sm_86, 8 GB), RTX 4090 Laptop (sm_89) und RTX 50xx (sm_120). Treiber und CUDA
  laden (unter Secure Boot nur mit eingeschriebenem MOK-Schlüssel, s. README).
  gsplat in der geteilten Splat-venv muss deshalb für alle Architekturen gebaut sein
  (`TORCH_CUDA_ARCH_LIST` mit 8.6 und 12.0; Code für sm_86 läuft auch auf sm_89),
  sonst bricht das Training auf einem Rechner, dessen Architektur fehlt, mit
  „no kernel image is available“ ab.
  Ob es auf dem jeweiligen Rechner geht, sagen zur Laufzeit `core.splat.hinweis` und
  `core.colorizer_gpu.available`, nicht diese Zeile.
  Geplant wird für den kleinsten gemessenen Stand: **4 Kerne, 7,5 GB RAM**
  (Rechner mit der RTX 3060 Ti, gemessen 2026-09-16; eine spätere Notiz nennt für
  diesen Rechner 124 GB – vor dem Lockern der Grenze nachmessen). Wer nach einem
  größeren plant, baut Datenstrukturen, die er nicht trägt: eine float64-Kopie der
  Farben aller 24 Mio. Punkte sind 576 MB, ein Onboard-Splat-Datensatz als
  Tensoren bis 5 GB.

## Konventionen

- Koordinaten: FAST-LIO-Welt = `camera_init` (IMU-Frame beim Start). Pose = T_world_imu.
  Punkt Welt: `p_w = R(q) @ p_body + t`. Quaternion-Reihenfolge IMMER (qx,qy,qz,qw).
  `scipy.spatial.transform.Rotation` verwenden.
- Bilder: BGR uint8 (cv2-Konvention) überall in core/. Erst die UI konvertiert zu RGB/QImage.
- Fortschritt: `progress_cb(frac: float, msg: str)` (frac 0..1, msg deutsch),
  weitergereicht über `core.gemeinsam.melde(progress, f, m)` (None-safe).
  Abbruch: `cancel` ist ein `threading.Event` oder ein Callable ohne Argumente
  (z. B. `lambda: cancel.is_set()`); jede lange Schleife ruft
  `core.gemeinsam.pruefe_abbruch(cancel)`, das beide Formen und None annimmt und mit
  `RuntimeError("Abgebrochen")` abbricht. Beide Parameter optional (None-safe).
  Ausnahmen: `recording`, `exploration` und `fastlio_runner` prüfen ein Event
  direkt; `splat.lauf` und `splat.gegenprobe` verlangen das Event des Arbeiters.
  Die UI reicht das Event ihres `Worker` hinein, wo nötig als `lambda: cancel.is_set()`.
- Fehler: Exceptions mit deutscher Message werfen; UI fängt und zeigt QMessageBox.
- Kein `print` in core/ (außer scripts/record_fastlio.py, dessen stdout Protokoll ist).
- Importe absolut (`from core.gemeinsam import write_json_atomic`), kein
  `sys.path`-Eingriff am Modulkopf und keine try/except-Rückfälle beim Import. In
  der Funktion importiert wird, wo sonst ein Kreis entstünde (`core.meander` ↔
  `core.optik`) oder ein Modul nur auf einem Weg gebraucht wird (`colorize_pipeline`
  aus dem Nachbarrepo, `core.sichtbar` im Splat, Selbsttests).
- Gemeinsame Kleinhelfer stehen einmal in `core/gemeinsam.py`, nicht je Modul neu.
  Unter ihrem früheren Modulnamen stehen sie noch als Weiterleitung (Alias):
  `project._write_json_atomic`, `recording._write_json_atomic`, `exploration._de`,
  `optik._modell`, `mesh._p`/`_check`, `fusion._abbruch`, `merge._check_cancel`,
  `colorizer._check_cancel`.

## Cache-Layout (`project.py` verwaltet)

```
cache/<bag_dir_name>-<md5(abspath)[:8]>/
  recording/            # s. recording.py
  colors/colors.bin     # uint8, N×3, RGB (LEDIGLICH RGB, nicht BGR!)
  colors/valid.bin      # uint8 (0/1), N
  colors/meta.json      # {extrinsic, brightness_min, brightness_max, k_frames, ...}
  pano_<W>/index.json   # {"stamps": [...], "width": W}; W ist fest 1920
  pano_<W>/%06d.jpg     # gestitchte Panos (Cache, lazy)
  gps.json              # nur in älteren Projekten: wird nicht mehr geschrieben und nie
                        # gelesen (Project.gps_json bleibt, der Projektexport nimmt sie mit)
  extrinsic.json        # {"T_imu_cam0": [[4x4]]} Kamera-Extrinsik (cam0 im IMU/Body-Frame)
  settings.json         # zuletzt genutzte Einstellungen (49 Schlüssel, s. ui/fenster/einstellungen.py)
  exploration.json      # Explorationsgrad des Bags (s. core/exploration.py); ohne Grad
                        # {"keine_daten": Hinweis}, so auch jede zusammengeführte Karte
  meander/              # Arbeitsordner der Mäander-Pipeline (COLMAP-Modell, Bilder, Lage;
                        # s. core/meander.py, Dateien der Lage)
  mesh/geometrie/<…>/   # Mesh-Geometrie je Aufzeichnung und Parameter (core.mesh.geometry_dir)
  colors_*_splat/       # Farbebenen aus dem Gaussian Splat, Format wie colors/
  colors_fusion/        # Onboard + Mäander verschmolzen (core/fusion.py), Format wie colors/
  colors_fusion_splat/  # Onboard + Mäander aus einem gemeinsamen Splat, Farbe im Mäander
  splat/<ebene>/        # Splat-Datensatz + Ergebnis (s. core/splat.py), abgeleitet
  luftbild/             # dop_<e0>_<n0>_<e1>_<n1>_<m/px>.jpg (+ .json: Dienst, Ausschnitt,
                        # Abrufzeit), alkis_*.gml und ndom_*.tif (core/karte.py) und
                        # ausrichtung.json der letzten Ausrichtung
                        # (s. core/luftbild.py); das Bild wird je Ausschnitt einmal geladen
  ppk/                  # rover.ubx/.obs/.nav, ppk.conf, ppk.pos und ppk.json (Ergebnis je
                        # Epoche, s. core/ppk.py); wird beim Öffnen wieder angewandt
<cache_root>/sapos/     # Stationsparameter.zip und rinex/ (Tagesdaten je Station), app-weit
```

## core/bag_reader.py

```python
@dataclass
class BagInfo:
    path: str; start: float; end: float; duration: float
    topics: dict[str, tuple[str, int]]        # name -> (typ, anzahl)
    camera_topic: str | None; lidar_topic: str | None
    gps_fix_topic: str | None; gps_raw_topic: str | None
    imu_topic: str | None = None
    gps_ubx_topic: str | None = None           # UBX-Strom eines u-blox-Empfängers (s. u.)

@dataclass
class GpsFix:      # NavSatFix + zeitlich nächster GPSRAW (|dt|<=0.3 s) gemerged
    stamp: float; lat: float; lon: float; alt: float
    status: int; service: int
    cov_east_m: float; cov_north_m: float; cov_up_m: float   # sqrt(diag), METER
    cov_type: int
    fix_type: int | None; eph_cm: int | None; epv_cm: int | None
    satellites: int | None                     # None wenn GPSRAW fehlt
    itow_ms: int | None = None                 # GPS-Wochenzeit (nur u-blox, für PPK)
# Nachgerechnete Fixe (core.ppk.wende_an) sind Kopien mit zusätzlich
# bezug="ETRS89" und ppk_q (RTKLIB-Qualität 1 Fixed, 2 Float, 4 DGPS).

class BagReader:
    def __init__(self, bag_path: str): ...     # AnyReader öffnen, GPSRAW-Typ registrieren
    def info(self) -> BagInfo: ...
    def camera_stamps(self) -> np.ndarray: ... # float64 (F,), Header-Stamps, sortiert
    def read_camera(self, idx: int) -> np.ndarray: ...       # BGR (1520,3040,3); LRU-Cache 32
    def read_camera_jpeg(self, idx: int) -> bytes: ...
    def read_imu_accel(self, t_from=None, t_to=None) -> tuple[np.ndarray, np.ndarray]: ...
                                               # Stempel (N,), Beschleunigung (N,3)
    def read_imu_up(self, max_window_s=3.0) -> ImuUp | None: ...   # s. Kippkorrektur
    def read_gps(self) -> list[GpsFix]: ...
    def read_nav_pvt(self) -> list[dict]: ...  # NAV-PVT aus gps_ubx_topic, sonst []
    def read_ubx(self) -> (bytes, enden, zeiten)  # roher UBX-Strom (RAWX/SFRBX für PPK)
    def close(self): ...                       # auch als Kontextmanager

class ThreadLocalBag:                          # Fassade: ein echter BagReader je Thread
    def __init__(self, bag_path: str): ...     # info, camera_stamps, read_camera,
                                               # read_camera_jpeg, read_gps wie oben

def baue_typestore(zusatz=()):                 # ros2_humble + Typen aus .msg-Dateien
def parse_nav_pvt(daten, enden=None, zeiten=None) -> list[dict]:   # UBX-Bytestrom
```
**RTK-Empfänger (u-blox F9P, ab Bag 2026-12-14):** Liegt neben einem NavSatFix-Topic
`<ns>/fix` ein `std_msgs/UInt8MultiArray` `<ns>/ubx` (roher UBX-Strom, z. B.
`/gps/f9p/fix` + `/gps/f9p/ubx`), wird dieser Empfänger statt des Flugregler-GPS
(`/mavros/.../raw/fix` + GPSRAW) genommen: `gps_fix_topic=<ns>/fix`,
`gps_ubx_topic=<ns>/ubx`, `gps_raw_topic=None`. `read_gps` ordnet dann jedem Fix die
NAV-PVT derselben Epoche zu (Bag-Zeit ±0,3 s, bestätigt über Lat/Lon, die der Treiber
unverändert übernimmt) und füllt daraus `fix_type` wie GPSRAW (6 RTK Fixed und 5 RTK
Float aus carrSoln, 4 bei diffSoln, 1 ohne gnssFixOK), `eph_cm`/`epv_cm` = hAcc/vAcc in
cm (echte Genauigkeit, nicht HDOP wie bei mavros), `satellites` = numSV und
`itow_ms` = GPS-Wochenzeit (für die Zuordnung nachgerechneter Positionen). Eine
UBX-Meldung darf über Nachrichtengrenzen reichen; sie bekommt die Bag-Zeit der
Nachricht, in der sie endet.
Implementierung mit `rosbags.highlevel.AnyReader` + `rosbags.typesys` (Store ros2_humble,
GPSRAW aus .msg-Text registrieren; `baue_typestore` nimmt dafür
`(msg_pfad, typname, ersatz)`, auch `core.exploration` baut ihren Store damit). Kamera-Index
(Verbindung→Offsets) beim ersten Zugriff aufbauen. Nur lesen, nie schreiben.
rosbags öffnet sqlite3 nur für den Erzeuger-Thread; die UI hält das Bag deshalb als
`ThreadLocalBag`, und jeder Arbeiter- oder Prefetch-Thread bekommt seinen eigenen Reader.

## core/recording.py

Format auf Platte (`recording/`):
```
points.bin       float32, N×3 konkateniert   (Body/IMU-Frame, Reihenfolge der Scans)
intensity.bin    float32, N
offsets.npy      int64, (S+1,)               # Scan i = points[offsets[i]:offsets[i+1]]
stamps.npy       float64, (S,)               # lidar_end_time je Scan
poses.npy        float64, (S,7)              # x y z qx qy qz qw  (T_world_imu)
meta.json        {"bag": ..., "config": "whs_dense.yaml", "n_scans": S, "n_points": N,
                  "expected_scans": ..., "rate": ..., "created": ...,
                  "gravity_level": {...}}   # s.u., wird beim ersten Laden ergaenzt
```

### Kippkorrektur (gravity_level)

FAST-LIO verankert sein Weltsystem in der IMU-Lage des ersten Scans und richtet
es **nicht** an der Schwerkraft aus. Ein schräg montierter Livox kippt damit die
ganze Karte, nicht nur den ersten Scan — der legt die Lage nur fest. Gemessen ab
2026-09-08: 40,1° / 39,7° / 41,5°, davor durchgehend 0,3°–5,6°.

`BagReader.read_imu_up()` bestimmt die Lotrechte im Sensorsystem aus den ersten 3 s
des Bags. Der Beschleunigungsmesser misst im Stand **und** im Schwebeflug die
Gegenkraft zur Schwerkraft, der Vektor zeigt also nach oben; unbrauchbar wird er
nur während echter Drehungen (Samples über 0,50 rad/s fallen raus). Steht die
Drohne am Anfang still, zählt nur dieser zusammenhängende Abschnitt (Drehrate
unter 0,10 rad/s, mindestens 0,30 s) — nach Drehrate allein zu filtern würde auch
ruhige Momente aus dem Flug mitnehmen, in denen der Sensor beschleunigt. Liefen
die Rotoren beim Aufnahmestart schon, bleibt es beim ganzen Fenster; Vibration
mittelt sich heraus. `spread_deg` (mittlere Winkelabweichung der Einzelrichtungen)
ist das Gütemaß, über 10° gilt die Messung als unbrauchbar.

`Recording.load()` dreht damit das **Weltsystem** lotrecht: `T_neu = R_lot · T_alt`.
Nur die Posen ändern sich. Punkte im Body-Frame, Kamera-Extrinsik und
`rec_fingerprint` bleiben unberührt, der Farb-Cache gilt weiter. Gedreht wird die
kürzeste Drehung, der Gierwinkel bleibt also stehen.

Angewendet erst ab `LEVEL_MIN_TILT_DEG = 10.0`; darunter bleibt die Karte
bitgleich. Das Ergebnis steht als `gravity_level` in der meta.json:
`{quat, tilt_deg, threshold_deg, applied, up_body, mount_tilt_deg, window_s,
samples, spread_deg, scans_in_window}`. Schlägt die Messung fehl (Bag verschoben,
kein IMU-Topic, Drohne von Anfang an in Bewegung), wird nichts geschrieben und die
Karte bleibt, wie sie ist. `load(bag_path=...)` übersteuert den Pfad aus der
meta.json, der nach einem Umbenennen des Bags ins Leere zeigt.

Nachgemessen an den drei September-Flügen: die größte Ebene der ersten acht Scans
(der Boden) steht roh 37,1° / 39,3° / 40,4° schief und nach der Korrektur 5,1° /
2,2° / 0,9°. Die Drohnenlage aus der lotrechten Karte stimmt dann im Median auf
1,8°–2,3° mit `/mavros/local_position/odom` überein, genauso gut wie bei den
sauber montierten Flügen (1,7°–2,4°).
```python
class Recording:
    points: np.ndarray; intensity: np.ndarray; offsets: np.ndarray
    stamps: np.ndarray; poses: np.ndarray; meta: dict
    gravity_level: dict | None
    @staticmethod
    def load(dir_path: str, level: bool = True, bag_path: str | None = None
             ) -> "Recording": ...                    # np.memmap für points/intensity
    def world_points(self, progress_cb=None, cancel=None) -> np.ndarray: ...  # float32 N×3
    def interpolate_pose(self, t: float) -> np.ndarray | None:
        # 4×4 T_world_imu; SLERP(rot)+linear(trans) zwischen Nachbar-Scans,
        # None wenn t außerhalb (Toleranz 0.15 s an den Rändern: Randpose halten)
    def level_note(self) -> str | None: ...           # Protokollzeile zur Kippkorrektur
    def path_positions(self) -> np.ndarray: ...       # (S,3) Trajektorie

def lade_mit_hinweis(rec_dir, bag_path, log, praefix="") -> Recording
    # Recording.load und, falls es eine gibt, die Zeile level_note() an log
```

## core/fastlio_runner.py + scripts/record_fastlio.py

```python
@dataclass
class FastLioResult:
    recording_dir: str; n_scans: int; n_points: int
    expected_scans: int; dropped_scans: int; duration_s: float; log_tail: str

class FastLioRunner:
    def __init__(self, fastlio_ws="~/fastlio2_ws",
                 livox_ws="~/ws_livox", ros_setup="/opt/ros/humble/setup.bash"): ...
    def kill_stale(self) -> list[str]: ...  # tötet fremde fastlio_mapping/rviz per PID (SIGINT→KILL)
    def run(self, bag_path: str, out_dir: str, config: str = "whs_dense.yaml",
            rate: float = 1.0, expected_scans: int | None = None,
            progress_cb=None, cancel=None, log_cb=None) -> FastLioResult: ...
```
Ablauf von `run` (alles `bash -c 'source …humble… && source …livox… && source …fastlio…
&& exec …'`, Prozessgruppen + `start_new_session=True`, Aufräumen garantiert in finally):
1. `kill_stale()` — es darf nur EINE fast_lio-Instanz laufen (geteiltes /laser_mapping).
2. Recorder-Subprozess: `python3 scripts/record_fastlio.py --out <dir> --expected N`.
   Recorder: rclpy-Node, RELIABLE/VOLATILE depth 200, abonniert `/cloud_registered_body`
   + `/Odometry`; Matching über exakten Stamp (sec,nanosec); schreibt points/intensity
   inkrementell (offene .bin-Dateien), sammelt offsets/stamps/poses im RAM; druckt
   `READY`, dann pro Scan `SCAN <n>` auf stdout (line-buffered); auf SIGINT/`STOP`-Zeile:
   Dateien finalisieren, meta.json schreiben, `DONE <n_scans> <n_points>` drucken, Exit 0.
3. fast_lio-Launch (rviz:=false), auf "Node init finished" im Log warten (Timeout 30 s).
4. Auf READY des Recorders warten; dann `ros2 bag play <bag> --rate <rate>`.
5. bag play-Exit abwarten → 3 s Nachlauf → Recorder SIGINT, fast_lio SIGINT (dann
   TERM/KILL-Eskalation). progress = n_scans/expected_scans.
`fastlio_runner` parst Recorder-stdout für progress_cb und reicht fast_lio-stderr/stdout
zeilenweise an log_cb. seg0: expected_scans=463 (ggf. −2 Init-Scans tolerieren).

## core/stitcher.py

```python
class DoubleSphereCamera:
    def __init__(self, fx, fy, cx, cy, xi, alpha): ...
    @staticmethod
    def from_calib(calib_json_path: str) -> tuple["DoubleSphereCamera","DoubleSphereCamera", np.ndarray]:
        # (cam0, cam1, T_cam0_cam1 4×4)  — T aus value0.T_imu_cam[1] (== T_cam0_cam1!)
    def project(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        # pts (N,3) im Kameraframe → uv float32 (N,2), valid bool (N,)
        # DS-Modell: d1=|p|; zeta=xi*d1+z; d2=sqrt(x²+y²+zeta²);
        # den=alpha*d2+(1-alpha)*zeta; u=fx*x/den+cx; v=fy*y/den+cy
        # Gültigkeit: w1 = alpha/(1-alpha) wenn alpha<=0.5 sonst (1-alpha)/alpha;
        # w2=(w1+xi)/sqrt(2*w1*xi+xi²+1); gültig ⟺ z > -w2*d1 und den>eps
    def unproject(self, uv: np.ndarray) -> tuple[np.ndarray, np.ndarray]: ...  # Richtungen+valid

class EquirectStitcher:
    def __init__(self, calib_json_path: str, width=1920,
                 depth_m=10.0, vignette_softness=0.15, expo_norm=True,
                 lut_cache_dir: str | None = None): ...
    # height = width//2. Beim Bau: für jedes Pano-Pixel Richtung (rays), Punkt = ray*depth,
    # in cam0- und cam1-Frame projizieren → 2 remap-Mappaare + Feather-Gewichte
    # (Distanz zum Bildkreisrand / FOV-Grenze, Kosinus-Feather, Breite vignette_softness).
    # LUT-Cache: npz unter lut_cache_dir, Key md5(calib+width+depth).
    def stitch(self, raw_3040: np.ndarray) -> np.ndarray: ...  # BGR (H,W,3)
    # expo_norm: Mittelwerte beider Fisheyes im Überlappband angleichen (Gain je Kamera).
```
Pano-Konvention: Spalte 0..W ⇒ Azimut −π..π (Längengrad), Zeile 0..H ⇒ Polar 0..π.
Ray im cam0-Frame ("imu"==cam0): x=sin(θ)sin(φ)... — exakt wie `refine_extrinsic.py::rays`
(dort nachlesen und übernehmen, damit kompatibel zur bestehenden Kalibrierung).

## core/colorizer.py

```python
@dataclass
class ColorizeParams:
    brightness_min: int = 20      # Graustufen-Schwelle (0..255): dunkler ⇒ Pixel ungültig
    brightness_max: int = 235     # heller ⇒ ungültig (überbelichtet)
    k_frames: int = 3             # bis zu K zeitnächste Kamera-Frames je Scan probieren
    max_dt: float = 0.08          # s; Frames weiter weg werden ignoriert
    min_range: float = 0.5        # m; Punkte näher an der Kamera nicht einfärben
    sky_clip: int = 250           # alle Kanäle ≥ ⇒ Pixel ausgebrannt (Himmel)
    sky_grow: int = 4             # px Saum um die ausgebrannte Fläche; 0 schaltet ab
    sky_prefer: bool = True       # himmelsartige Proben nur, wenn keine andere da ist
    sky_luma: int = 200           # ab hier gilt eine Probe als himmelsartig hell …
    sky_sat: float = 0.15         # … und muss zugleich so flau sein
    lens_best: bool = True        # je Frame die Linse, die den Punkt näher am Zentrum sieht
    linsen: str = "beide"         # oder nur "vorne" / "hinten" (linsen_lage); von Hand
                                  # getragen steht man in der hinteren
    edge_r: float = 600.0         # px; Proben weiter vom Fisheye-Zentrum zurückstellen
    blue_filter: bool = False     # Blaulicht-Proben zurückstellen; Bereich in
                                  # blue_hue_lo/_hi, blue_sat, blue_val, blue_least,
                                  # blue_neutral (Restblau Richtung Grau ziehen)
    drone_mask: bool = True       # Proben auf starren Drohnenteilen verwerfen
                                  # (core/drohnenmaske.py, je Abschnitt aus seinem Bag)
    T_imu_cam0: np.ndarray = ...  # 4×4, Default aus extrinsic.json bzw. Identität

def colorize(rec: Recording, bag: BagReader, calib_json: str, params: ColorizeParams,
             out_dir: str, progress_cb=None, cancel=None,
             parts=None, backend="auto") -> dict:
    # parts: [(bag, scan_von, scan_bis)] einer zusammengeführten Aufzeichnung, je
    # Abschnitt die Kamera seines Bags; backend "auto" | "cpu" | "gpu"
    # (core/colorizer_gpu.py, OpenCL, bitgleich zur CPU).
    # je Scan: Kandidaten-Frames nach |dt| sortiert (<=max_dt, max K);
    # p_cam = T_cam0_imu @ inv(T_world_imu(t_frame)) @ p_world   (Posen-Interpolation!)
    # cam0 projizieren, wo invalid → in cam1 (T_cam1_cam0) projizieren;
    # Bilinear sampeln (cv2.remap auf Punktlisten oder Gather), Grauwert prüfen
    # (brightness_min<=g<=brightness_max UND im Fisheye-Kreis, Radius<=740 px um Zentrum
    # UND ausserhalb des Himmelssaums, s.u., UND nicht auf einem Drohnenteil);
    # je Punkt gewinnt der MEDIAN aller gültigen Proben. colors.bin (RGB!), valid.bin,
    # meta.json schreiben (dazu drone_mask, drohnenmaske je Abschnitt, n_drone_blocked).
    # Zweiter Durchgang: Punkte, die keine Probe behielten und mindestens eine auf
    # der Drohne hatten, nur aus Frames bei ±1,5/2,5/3,5 s (_fern_kandidaten,
    # _teilaufzeichnung); CPU und GPU über dieselbe Funktion durchgang().
    # return {"n_valid": ..., "frac_valid": ..., "n_sky_blocked": ..., "n_sky_outvoted": ...,
    #         "n_drone_blocked": ..., "n_drone_nachgeholt": ..., "n_drone_ungefaerbt": ...,
    #         "drohnenmaske": [{"anteil", "frames", "grund"}]}

def _blown_mask(img_half, clip: int, grow: int) -> np.ndarray | None:
    # Pixel mit min(B,G,R) >= clip sind ausgebrannt, um `grow` px geweitet.

def linsen_lage(T_imu_cam0, calib_json, oben=None) -> dict:
    # {"vorne", "hinten", "kopfueber": (bool, bool)}: vorne = Achse mehr in +x des
    # IMU (bei allen Aufnahmen Linse 1, rechte Bildhälfte); kopfüber, wenn Bild-unten
    # nach oben zeigt (oben = gravity_level.up_body, sonst +z)
def nur_linse(linsen, T_imu_cam0, calib_json) -> int   # "beide" -> -1, sonst 0/1
def aufrecht(img_bgr, kopfueber) -> np.ndarray         # kopfüber liegende Hälften 180° drehen

def abschnittsquote(rec, valid, parts) -> list[tuple]:
    # je nicht leerem Abschnitt (teil ab 1, bag, a, b, Anteil gültiger Punkte in a:b)
```

### Himmelssaum-Sperre

Der Himmel liefert keine Lidar-Punkte, jede Farbe von dort ist ein Fehlgriff. Reines
Weiß fängt schon `brightness_max` ab — das eigentliche Problem ist der **Saum**: an
der Silhouette mischen Unschärfe, JPEG-Ringing und der cyanfarbene Farbsaum Himmel
und Objekt zu Grauweiß, und die bilineare Abtastung zieht direkt an der Kante
zusätzlich Himmel mit hinein. Gemessen an Flug3 (Bäume gegen ausgebrannten Himmel,
19–26 % der Pano-Fläche voll geklippt):

| Abstand zur ausgebrannten Fläche | Median-Luma | davon unter `brightness_max` |
|---|---|---|
| 1 px | 252 | 6–12 % |
| 2 px | 248 | 24–26 % |
| 3 px | 226–241 | 44–59 % |
| 5 px | 187–222 | 58–74 % |
| 8–12 px | 124–201 | 65–81 % |
| fern | 128–190 | 79–90 % |

Deshalb zwei Mechanismen:

1. **`sky_grow`** weitet die geklippte Fläche um n px; Proben darin werden verworfen.
2. **`sky_prefer`** stellt himmelsartige Proben (hell **und** flau) zurück: existiert
   für einen Punkt mindestens eine nicht-himmelsartige Probe, bestimmen nur diese den
   Median. Gibt es ausschließlich himmelsartige (echte weiße Wand), bleibt alles gültig.

Der globale HSV-Filter der früheren WHS-Lösung (V ≥ 0,92 **und** S ≤ 0,12) ist hier
nicht übertragbar: bei Flug3 ist auch der Boden überbelichtet, der Filter würde
8–43 % der Pixel unterhalb des Horizonts mitnehmen.

### Wie genau die Extrinsik sein muss

Gemessen an Flug3 als mittlere Abweichung derselben Punkte zwischen den Frames
(Skala 0–255; das ist das, was die Einfärbung verdirbt):

| Auslenkung ab dem Optimum | alle Punkte | näher als 12 m |
|---|---|---|
| 0 | **10,36** | **12,85** |
| Rotation ±0,5° (je Achse) | 10,35–10,50 | 12,86–13,04 |
| Rotation ±2° | 10,42–11,18 | 13,01–13,76 |
| Hebelarm ±0,15 m | 10,46–10,75 | 13,11–13,54 |
| Hebelarm ±0,30 m | 10,59–11,14 | 13,47–14,20 |

Daraus folgt, was **nicht** zu bauen ist:

* **Kein Hebelarm in der Suche.** Das Optimum liegt in allen drei Achsen bei 0 —
  Kamera und Lidar sitzen praktisch aufeinander. Die WHS-Lösung schätzte 0,4 m mit,
  bei diesem Rig würde das nur Rauschen einbauen.
* **Kein Feinschliff unter 1°.** Zwei zusätzliche Stufen (0,3°/0,1°) heben den ZNCC
  um 0,001–0,005, bewegen die Ausrichtung um 0,3–0,5° und ändern die Farbstreuung um
  +0,3 % bzw. −0,1 % — sie jagen Rauschen. Zum Vergleich: Trainings- und
  Validierungssatz unterscheiden sich am selben Punkt um 0,026.
* **Kein Zeitversatz Kamera↔Lidar.** Das Optimum liegt bei −10 ms, Gewinn 0,5 %.
* **Kein Belichtungsausgleich zwischen Frames.** Die Frames schwanken um 1,5 %.

Was dagegen viel bringt: **eine schiefe gespeicherte Extrinsik überhaupt zu
bemerken**. Der absolute ZNCC ist zwischen Flügen nicht vergleichbar — Flug0 stand
mit 0,708 gespeichert da, während 0,835 möglich waren, und die Farbstreuung war
dadurch 11,96 statt 8,85 (**26 % schlechter**). Genau dafür ist `check_extrinsic`.

Die Schwellen sind gemessen, nicht geraten:

| Fall | Vorsprung | Abstand | Farbstreuung |
|---|---|---|---|
| 07-25 Flug3 | 0,000 | 0,0° | — |
| 09-08 12-53-52 | +0,007 | 1,0° | −2,3 % |
| 09-08 12-56-28 | +0,044 | 2,5° | −3,2 % |
| **07-17 Flug0** | **+0,143** | **15,7°** | **−26 %** |

Nur der letzte Fall rechtfertigt es, einen laufenden Einfärbe-Lauf abzubrechen.
Darunter wird die Güte protokolliert und nicht angemahnt — sonst warnt das
Programm für 3 %, und die Warnung wird wertlos.

```python
def overlay_preview(rec, bag, calib_json, T_imu_cam0, frame_idx: int,
                    stride=50) -> np.ndarray:
    # Pano-großes BGR-Bild: gestitchtes Pano (separater Stitcher) + projizierte
    # Lidar-Punkte (Tiefe→Turbo-Colormap) übergezeichnet → für Extrinsik-Justage.

def check_extrinsic(rec, bag, calib_json, T, frames=None, cancel=None,
                    parts=None, drone_mask=True) -> dict:
    # Kurzer Hillclimb (10/3/1°) ab T. Bleibt er stehen, sitzt T auf einem Gipfel
    # der Foto-Konsistenz; läuft er weg, ist die gespeicherte Extrinsik verdreht.
    # {"score", "best_score", "best_T", "dist_deg", "suspect"};
    # suspect = Vorsprung >= 0.08 UND Abstand >= 5°. Läuft vor jeder Einfärbung (3-6 s).
    # Mit parts (zusammengeführt): je Flug für sich (_check_je_flug), zusätzlich
    # "teil" und "teile" (Ergebnis je Flug, "fehler" bei zu wenigen Paaren);
    # suspect, sobald ein Flug die Schwelle reißt, die Werte vom schlechtesten.

def auto_calibrate(rec, bag, calib_json, T_init=None, frames: list[int] = None,
                   progress_cb=None, cancel=None, parts=None,
                   drone_mask=True) -> tuple[np.ndarray, float]:
    # Grobe Rotationssuche (Translation 0): volles Gitter (30°, dazu Startwerte für die
    # kopfüber montierte Kamera) → beste 5 → _hillclimb mit 10°/3°/1°.
    # Score = Foto-Konsistenz (_PhotoScoreContext): ZNCC der Grauwerte derselben
    # Lidar-Punkte in Frame-Paaren mit Relativbewegung, Anker ~10 gleichverteilte
    # Frames; bewertet wird auf einem eigenen Validierungs-Paarsatz. Mit parts
    # verteilen sich die Anker nach Flugdauer auf die Flüge, jeder Frame aus der
    # Kamera seines Bags (_teil_score_frames, Paare nur innerhalb eines Flugs).
    # Rückgabe (T_imu_cam0, score). Ehrlich bleiben: score mitliefern, UI warnt
    # unter 0,30 (_AUTOCAL_WEAK_SCORE in ui/fenster/kalibrierung.py).
    # drone_mask (beide): Proben auf Drohnenteilen zählen im Score nicht.

def _hillclimb(ctx, start_rot, start_score, max_iter, cancel, schritt_cb=None)
    # Koordinaten-Hillclimb über Gier/Nick/Roll mit 10/3/1°, gemeinsam für
    # check_extrinsic und auto_calibrate -> (score, Rotation)
def _check_lage(ctx, T, cancel) -> dict           # Hillclimb ab T auf einem Paar-Kontext
def _check_je_flug(rec, calib_json, T, frames, cancel, parts) -> dict
def _score_kontext(rec, bag, calib_json, frames, cancel, parts)  # _PhotoScoreContext
def _teil_score_frames(rec, parts, n) -> list[(abschnitt, frame)]
def _zwischen_frames(frames) -> list              # Validierungs-Anker zwischen den Ankern
```
`parts` hat dieselbe Form wie bei `colorize`. Ohne `parts` rechnen beide wie
vorher, bitgleich. Die Schwellen der Prüfung sind an Einzelflügen gemessen und
gelten je Flug unverändert. Die UI reicht nur Abschnitte, deren Bag am Ort liegt
(`KalibrierungMixin._kalibrier_teile`, sonst mit Protokollzeile ohne diesen Flug).

## core/merge.py

Zwei Flüge, zwei Weltsysteme: FAST-LIO verankert jedes in der Sensorlage seines
ersten Scans. Zusammenführen heißt deshalb, die starre Transformation dazwischen
zu suchen und die zweite Aufzeichnung umzuhängen.

```python
def cloud_for_registration(rec, max_points=400_000) -> np.ndarray:
    # gleichmäßig über alle Scans gegriffene Weltpunkte, float64 (N,3)

def lotrechte_aus_flug(rec, teile) -> np.ndarray | None:
    # Lotrechte im Weltsystem von rec: IMU-Beschleunigung über den ganzen Flug
    # (BagReader.read_imu_accel), je Sample mit der Pose gedreht und gemittelt
def kippausgleich(oben_a, oben_b) -> tuple[np.ndarray, float]:
    # kürzeste Drehung (4×4), die oben_b auf oben_a legt, und ihr Winkel in Grad

def register(points_a, points_b, T_init=None, mode="auto"|"icp",
             progress_cb=None, cancel=None) -> dict:
    # auto: Identität + Schwerpunkt + Gier in 30°-Schritten + 10× FGR über FPFH,
    #       jede mit ICP grob→mittel verfeinert (Punkt zu Ebene), Bewertung
    #       fitness - rmse/voxel; Sieger bekommt einen gestuften Feinschliff bis
    #       0,10 m. icp: verfeinert nur T_init.
    # {"T", "fitness", "rmse", "kandidat", "rangliste", "voxel"};
    # fitness < 0.3 ⇒ nicht trauen; rangliste = (bewertung, name, fitness, rmse)

def transform_poses(poses, T) -> np.ndarray          # T_neu = T @ T_alt
def lage_aus_reglern(yaw_deg, versatz_xyz, zentrum, basis=None) -> np.ndarray
    # 4×4 aus den Handreglern des Abschnitts Zusammenführen: Versatz zu basis
    # (Lage der letzten Ausrichtung), gegiert um die Wolkenmitte nach basis

def merge_recordings(rec_a, rec_b, T_ab, out_dir, bag_a, bag_b,
                     info=None, progress_cb=None, cancel=None) -> dict:
    # schreibt eine vollwertige Aufzeichnung nach out_dir
def ableitungen_entfernen(projekt) -> list[str]
    # Farbebenen (Project.LAYERS) und mesh/ des Projekts löschen, meander/ bleibt;
    # liefert die entfernten Ordnernamen
```

**Lotrecht.** `register` sucht nur um die Hochachse breit; Kippen verfeinert ICP
bloß. Startet ein Flug schon in der Luft, findet `Recording.load` kein Ruhefenster
und lässt ihn gekippt. Die UI misst deshalb beim Laden des zweiten Flugs beide
Lotrechten über den ganzen Flug und dreht B mit `kippausgleich` auf A, bevor
gesucht wird (`_merge_T_kipp`); ist eine nicht messbar, bleibt B, wie FAST-LIO ihn
liefert, und das Protokoll sagt es. Die Handregler wirken relativ zur Lage der letzten
Ausrichtung (`_merge_T_basis`).

Der Kniff beim Schreiben: `points.bin` steht im **Body-Frame** des jeweiligen
Scans und ist von der Pose unabhängig. Zusammenführen heißt darum, die
Punktdateien blockweise aneinanderzuhängen und nur die Posen der zweiten
Aufzeichnung umzurechnen (`T_neu = T_ab · T_alt`). Nichts wird neu berechnet,
nichts verzerrt, und die Laufzeit ist die eines Dateikopiervorgangs.

Der **zeitlich frühere Flug kommt zuerst**, damit `stamps.npy` aufsteigend
bleibt — darauf verlässt sich `interpolate_pose` per `searchsorted`.
Überlappende Zeiträume werden abgelehnt statt still falsch geschrieben.

`meta.json` bekommt `sources` mit Bagpfad, Scan- und Punktbereich je Abschnitt.
Daraus baut die UI die Liste `parts` für `colorize()`: jeder Abschnitt wird mit
der Kamera seines eigenen Bags eingefärbt. `gravity_level.applied` steht auf
`false`, denn beide Teile kamen bereits lotrecht herein.

**Was die UI drumherum tut** (`ui/fenster/zusammenfuehren.py`):

- *Vorher ablehnen:* ohne Bag des offenen Flugs (Lotrechte und Kamera kommen daher),
  bei einem offenen Flug, der schon zusammengeführt ist (`merge_recordings` kennt zwei
  Quellen, mehr als zwei Flüge gehen nicht), und wenn das Ziel die gerade offene
  Aufzeichnung wäre (memmap).
- *Im Job nach dem Schreiben:* `ableitungen_entfernen` auf dem Zielprojekt. Fremde
  Ebenen fängt sonst `ebenen.passt`/der Fingerprint ab; werden aber dieselben Flüge
  in neuer Lage noch einmal zusammengeführt, bleiben Scans, Punkte und Stempel
  gleich, und Farben und Mesh der alten Lage gälten weiter. Dazu `exploration.json`
  mit `keine_daten` (`_GRAD_HINWEIS`): der Grad gilt je Flug und lässt sich nicht
  zusammenlegen.
- *Danach im GUI-Thread:* alte Wolke, Farbebenen (`_reload_layers`), Mesh,
  Georeferenz und Explorationsgrad räumen; die Extrinsik der Regler als
  `extrinsic.json` des neuen Projekts speichern. Die Mäander-Lage bleibt, die
  gemeinsame Wolke liegt im Rahmen des offenen Flugs.

Grenzen: das 360°-Video und die GPS-Prüfung hängen weiter am führenden Bag.
„Explorationsgrad neu berechnen“ lehnt in einem zusammengeführten Projekt ab
(erkannt an `sources` in `recording/meta.json`), statt den Grad des führenden Bags
einzutragen.

## core/meander.py

Hülle um `colorize_pipeline` aus dem Repo PointCloudMerger. Das Verfahren selbst
bleibt dort, hier stehen nur die drei Anpassungen für Super360 Studio, dazu die
Schritte, die die Arbeitsthreads der UI brauchen, und die kleinen Dateien des
Arbeitsordners.

```python
def find_pipeline()                       # colorize_pipeline importieren
def find_colmap_python() -> str | None    # Interpreter mit pycolmap
def build_pipeline(points, photo_dir, work_dir, thermal=False, rgb_versatz=None,
                   thermal_versatz=None, log=None, cancel=None) -> Pipeline
def prepare(pipe, progress=None) -> dict  # Fotos, COLMAP, Georeferenzierung
def align(pipe, progress=None) -> dict    # Gierwinkel + Verschiebung
def pruefe_ausrichtung(kennwerte) -> str | None   # Meldung, wenn der Lage nicht zu trauen ist
def set_manual(pipe, yaw_deg, t)          # Lage setzen und als align.json festschreiben
def lage_affine(pipe, yaw_deg, t) -> (A, b)       # Affin einer Lage, samt Feinausrichtung
def thermal_lage(rgb_yaw_deg, rgb_t, zuschlag) -> (yaw, t)   # RGB-Lage + Thermal-Zuschlag
def colorize_points(points, cams, image_dir, A, b, progress=None, cancel=None,
                    temperatur=None) -> (rgb, maske[, temperatur])

# Schritte für die Arbeitsthreads der UI
def bauen(args, log) -> Pipeline          # build_pipeline aus den im GUI-Thread gesammelten args
def bereit_machen(pipe, args, th_zuschlag, optik_jetzt, progress, cancel, log, von, bis)
    # -> (pipe, thermal_zuschlag, optik); ohne pipe: bauen, prepare, align und prüfen
def kameras(p, opt, th, thermal=True) -> dict
    # rgb_faktor, thermal_faktor, yaw_deg, A, b, rgb, thermal, temperatur, yaw_th, A_th, b_th
    # (thermal_faktor null in optik_kalibrierung.json gilt als 1.0)
def zaehle_rgb_jpeg(ordner) -> int; def hat_modell(work_dir) -> bool

# Dateien im Arbeitsordner
def load_thermal_zuschlag(work_dir) -> (gier, x, y); def save_thermal_zuschlag(work_dir, z)
def load_rgb_zuschlag(work_dir) -> dict | None;      def save_rgb_zuschlag(work_dir, d)
save_layer = core.ebenen.speichern        # Weiterleitung, von ui/fenster/maeander.py benutzt
load_layer = core.ebenen.laden            # Weiterleitung, nur noch für Selbsttest und
load_temperatur = core.ebenen.lade_temperatur   # Prüfwerkzeuge (scripts/umbau/proben_maeander.py)

class LivePreview:                        # Farbvorschau des Ausrichtfensters
    def __init__(self, cams, image_dir, scale=1/6, progress=None, cancel=None)
    def colorize(self, points, A, b, cams=None) -> (rgb, maske)
```

**Güte der Ausrichtung.** `align` ergänzt `anteil_auf_flaeche_optik` und
`faktor_tiefe`: der Anteil der Fotopunkte auf der Karte mit der Brennweite, die
die Fototiefe verlangt (`optik.schaetze_rgb_faktor_tiefe`). Die Pipeline misst
mit der EXIF-Brennweite, und die Kandidatenwahl zieht die Höhe auf das
Kantenmaß, das die Kameras richtig setzt statt der Punkte. Am is7-Flug gab das
für die richtige Lage 0,8 % und einen Fehlalarm, ein um 17° falscher Kandidat
wäre mit 51 % durchgekommen; mit dem Faktor aus der Tiefe (1,087) sind es 62 %
gegen 51 %. `pruefe_ausrichtung` nimmt den neuen Wert, wenn es ihn gibt.

**LivePreview** ist der volle Weg in klein und dient der Farbvorschau RGB und
Thermal im Ausrichtfenster (`ui/meander_align_window.py`). Der teure Teil beim
Einfärben ist nicht die Rechnung, sondern das Laden von 255 Bildern je Durchlauf.
Also einmal alle Bilder verkleinert in den Speicher (Faktor 1/6 ⇒ ~40 MB, 3,2 s)
und statt aller Punkte eine Stichprobe. Die UI lädt die Bilder nach jedem
„Ausrichten“ in einem Arbeiter (`_start_live_preview`, gehalten in `_live` und
`_live_th`); die Automatik und das selbsttätige Einmessen hängen an diesem
Schritt. Gemessen an den 255 M4T-Bildern (Messung; das Fenster färbt eine
Stichprobe von 150.000 Punkten):

| Stichprobe | Dauer je Durchlauf |
|---|---|
| 10.000 Punkte | 21 ms |
| 25.000 | 46 ms |
| 50.000 | 84 ms |
| 100.000 | 161 ms |

Die Projektion ist dieselbe wie im vollen Lauf; nur die Bildkoordinaten werden
am Ende mit dem Faktor multipliziert. Intrinsik und Verzeichnung gelten weiter
für das Originalbild, damit die Vorschau nicht woanders sitzt als das Ergebnis —
bei Faktor 1 ist sie bitgleich mit `colorize_points`, das prüft der Selbsttest.
Eine Vorschau in der 3D-Ansicht des Hauptfensters gibt es nicht.

Die drei Anpassungen:

1. **Wolke hineinreichen ohne Datei.** `Pipeline.load_cloud` liest ihren
   Zwischenstand aus `work/cloud.npy` und überspringt das Einlesen, wenn er da
   ist. `build_pipeline` legt die (ausgedünnte) Arbeitswolke genau dort ab — der
   Umweg über eine PCD- oder PLY-Datei entfällt.
2. **Volle Wolke einfärben.** Die Pipeline färbt die ausgedünnte Wolke für ihren
   PLY-Export; Super360 Studio braucht je Punkt eine Farbe. `colorize_points`
   macht dasselbe über alle Punkte und gibt zusätzlich eine **Maske** zurück
   statt nur einer Quote. Mit Sichtbarkeitsprüfung färbt stattdessen
   `core.sichtbar.colorize_sichtbar` (Verdeckung und Blickwinkel).
3. **Ebenen im Projektformat**, gleiche Dateien wie `colors/` (`core/ebenen.py`).

Externe Abhängigkeit: das Paket muss unter einem der Pfade in
`PIPELINE_CANDIDATES` liegen (Vorgabe `~/PointCloudMerger`). Fehlt es, sagt die
Fehlermeldung wo gesucht wurde. Für die Rekonstruktion wird ein Interpreter mit
`pycolmap` gebraucht; `sfm.find_python()` kennt die venv im DRZ-Datensatz.

### Lage und Handjustage

Von Hand justiert wird **nur im Ausrichtfenster** (`ui/meander_align_window.py`,
geöffnet über „Im Fenster justieren …“ in der Seitenleiste und im Menü
Ablauf ▸ Mäander-Einfärbung; es gibt höchstens eines, ein zweiter Klick holt es nach
vorn). Dort liegen alle neun Regler (RGB Gier, X, Y, Z und Maßstab; Thermal Gier, X,
Y und Maßstab), die Überlagerung und die Farbvorschau. Wirksam wird erst
„Lage übernehmen“; „Schließen“ verwirft. Hat sich die Lage seit dem Öffnen geändert
(neu ausgerichtet, eingemessen, anderer Flug), wird nicht übernommen und ein neuer
Klick ersetzt das Fenster. Stehen dessen Regler anders als beim Öffnen
(`MeanderAlignWindow.geaendert`, verglichen mit `_reglerstand` beim Bau), fragt
`_meander_fenster_ersetzen` vorher (Vorgabe Nein, dann bleibt das alte vorn); der
Text sagt, ob „Lage übernehmen“ im alten Fenster noch sichert (nur die
Vorschaubilder sind neu) oder nicht mehr (andere Lage).

Solange ein Schritt läuft, ist „Lage übernehmen“ gesperrt: `_freigabe_maeander`
reicht `busy` an `MeanderAlignWindow.sperre_uebernahme` (Knopf grau, Grund im
Tooltip); der Schritt rechnet mit der Pipeline, deren Lage die Übernahme setzt.
Kommt eine Übernahme trotzdem an, lehnt `_on_meander_fenster_lage` sie mit
Protokollzeile und Hinweis ab, und das Fenster bleibt mit seinen Reglern offen. Beim
Projektwechsel schließt `_clear_bag_state` das Fenster ohne Rückfrage.

Im Hauptfenster gibt es dafür keine Regler, sondern Zustand
(`ui/fenster/maeander_justage.py`): die Lage selbst steckt in der Pipeline
(`pipe.yaw`, `pipe.t`), `_th_zuschlag` hält den Thermal-Zuschlag (Gier Grad, X m,
Y m) auf die RGB-Lage, `_optik` die Maßstäbe (`rgb_faktor`, `thermal_faktor`) und
die Thermal-Einmessung. Zuschlag und Maßstäbe liegen auf dem Raster der früheren
Regler (`ui.feinregler.raster_grad`/`raster_meter`/`raster_prozent`: 0,005°, 1 cm,
0,01 %). Die Seitenleiste zeigt sie im Lagetext (`_lbl_meander_lage`: Gier,
Maßstäbe, Thermal-Zuschlag). Der Hauptpunkt-Versatz je Optik bleibt als Regler im
Unterblock „Hauptpunkt (wirkt beim nächsten Ausrichten)“, weil er in den Bau der
Pipeline eingeht.

Dateien der Lage im Arbeitsordner `meander/`:

| Datei | Inhalt |
|---|---|
| `align.json` | die Lage der Pipeline (Gier, Verschiebung), geschrieben von `set_manual` |
| `rgb_zuschlag.json` | `yaw, x, y, z`; wird immer mit Nullen geschrieben, die ganze Lage steht in `align.json`. Ein Zuschlag ungleich null aus einem älteren Programmstand wird beim Ausrichten auf eine gespeicherte Lage eingerechnet (mit Protokollzeile), danach steht dort null |
| `thermal_lage.json` | Thermal-Zuschlag `gier_grad, x, y` auf die RGB-Lage |
| `optik_kalibrierung.json` | Optik (`core.optik.laden`/`speichern`): Maßstäbe, Thermal-Einmessung, Feinausrichtung |

Die Einstellung `meander_solo` wird weiter gelesen und gespeichert, wirkt aber
nicht mehr.

### Farbebenen

`Project.LAYERS` bildet Schlüssel auf Unterordner ab: `onboard` → `colors/`
(Name aus Kompatibilität), `onboard_splat`, `meander_rgb`, `meander_splat`,
`meander_thermal`, `meander_thermal_splat`, `fusion`, `fusion_splat` →
`colors_<schlüssel>/`. Jede Ebene ist `colors.bin` (uint8 N×3 RGB) + `valid.bin`
(uint8 N) + `meta.json`, Thermal-Ebenen (`core.ebenen.THERMAL`) zusätzlich mit der
Temperatur je Punkt; alle gegen die Punktzahl geprüft (`core.ebenen.laden`,
`lade_farbdateien`). Die UI hält sie in `_layers` und schiebt beim Umschalten nur die
Referenz in die `CloudView` — kein Neuladen.

## core/splat.py + scripts/splat_train.py

Farben aus allen Bildern zugleich lernen, auf Gaussians, die auf der Karte
sitzen. Kein freies Splat: die Geometrie ist die Lidar-Karte, gelernt wird die
Farbe. Das Training braucht torch + gsplat + CUDA und läuft deshalb wie COLMAP
in einem eigenen Interpreter als Subprozess; `core/splat.py` bleibt im
System-Python und Qt-frei.

```python
def find_splat_python() -> (str|None, dict)   # SUPER360_SPLAT_PYTHON, ~/.venvs/splat, DRZ-venv
def hinweis(info) -> str|None                 # warum es nicht geht (z. B. Secure Boot)
def interpreter() -> (str, dict)              # wie find_splat_python, wirft RuntimeError(hinweis)
def anker(punkte, voxel=0.05, max_anker=4e6) -> {"pos","normal","voxel","index","anzahl"}
def ansichten_aus_colmap(cams, A, b) -> (viewmats (V,4,4), {"massstab","abweichung"})
def entzerrung(model, params, size, bild_groesse, skala) -> (map_x, map_y, K, gueltig)
def abdeckung(pos, voxel, viewmat, K, W, H, min_weite=0) -> bool (H,W)
def datensatz_maeander(ordner, ak, cams, bild_ordner, A, b, temperatur=None, halte_jedes=0, …)
def datensatz_onboard(ordner, ak, rec, teile, calib_json, T_imu_cam0, bmin, bmax, …,
                      drohne=True,          # Drohnenteile aus core/drohnenmaske.py
                      linsen="beide")       # nur Würfelseiten der vorderen/hinteren Linse
def datensatz_gemeinsam(ordner, ak, punkte, maeander={…}, onboard={…}, abbildung=None, …)
def trainieren(python, ordner, progress, cancel, log, alle_bilder=False) -> {"bericht","pruefung"}
def punkt_farben(ordner, n_punkte) -> {"rgb","maske"[, "temperatur"]}
def probe(ak, zellen=60000, seed=0) -> Punktindizes ganzer Zellen
def vergleich(ordner, ak, punkte, normalen, {name: (werte, maske)}) -> {"bilder","punkte","methoden"}

# Ablauf eines Splat-Schritts, gemeinsam für Mäander, 360°-Kamera und beide zusammen
def lauf(py, ordner, cfg, progress, cancel, log, von, bis, alle) -> dict
    # ein trainieren() mit Fortschritt von..bis, Posen und Prüfbilder ins Protokoll
def gegenprobe(ordner, ak, welt, pf, direkt_w, temp, cancel, log) -> dict
    # Splat gegen direkte Projektion an den zurückgehaltenen Bildern
def trainingsfolge(py, ordner, cfg, spannen, gegenprobe_cb, progress, cancel, log)
    # spannen = (von, mitte, weiter, bis); mit cfg["pruefen"]: Lauf ohne Prüfbilder,
    # gegenprobe_cb, Lauf mit allen Bildern; -> (Ergebnis des letzten Laufs, Gegenprobe|None)
def splat_meta(ak, cfg, posen) -> dict        # Eintrag "splat" in der meta.json der Ebene
```
`cancel` von `lauf` und `gegenprobe` muss das `threading.Event` des Arbeiters sein.
`trainieren` liest die Ausgabe des Trainers in einem eigenen Faden und prüft den
Abbruch im Takt `_TAKT` (0,2 s), auch wenn der Trainer minutenlang schweigt
(Kernelbau). Beendet wird mit `terminate`, nach `_FRIST` (3 s) mit `kill`.

Datensatz `splat/<ebene>/` (vom System-Python geschrieben, vom Trainer gelesen):

```
anker.npz        pos float32 (M,3), normal float32 (M,3), voxel, [farbe0 (M,C) 0..1]
ansichten.npz    viewmat float32 (V,4,4) Welt(Karte)→Kamera, OpenCV-Achsen (x rechts, y unten, z Blick)
                 K float32 (V,3,3) Lochkamera ohne Verzeichnung, Pixel k hat die Mitte k+0,5
                 breite, hoehe, bild, maske (Pfade), holdout bool, quelle (Originalname)
                 t_lo, t_hi (Temperatur: Bild = (°C − t_lo)/(t_hi − t_lo); RGB: NaN), art
bilder/NNNN.jpg  RGB 8 Bit, oder .npy float16 (H,W) normierte Temperatur
bilder/NNNN_m.png  Maske (255 = Pixel belehrt das Splat)
param.json       schritte, sh_grad, posen, … (Vorgaben in splat_train.VORGABE)
ergebnis.npz     farbe (M,C), gewicht (M,) Pixel, deckkraft, versatz_m, belichtung_*, pose_*
bericht.json     verlauf, pruefung (je Prüfbild l1/psnr), posen (Median/Max)
vergleich/*.jpg  Prüfbild | Render | Differenz ×3
```

Protokoll des Trainers auf stdout: `INFO`, `STEP i n verlust psnr`,
`EVAL bild l1_roh l1_angepasst psnr n`, `DONE`. `--alle` trainiert die
Prüfbilder mit (zweiter Lauf nach der Gegenprobe, gleicher Datensatz),
`--selbsttest` läuft ohne CUDA auf einem dichten Renderer in reinem torch.

Konventionen, die hier leicht kippen:

* **Kamerakette Mäander.** `p_cam = Rcw·A⁻¹(p − b) + tcw` mit `A = s·Q` wird
  zu `R = Rcw·Qᵀ`, `t = s·tcw − R·b` (Kamerakoordinaten mit s gestreckt ändern
  kein Pixel). Nachgeprüft gegen `colorize_pipeline.colorize._project`
  inklusive Entzerrung: 0,016 px.
* **Pixelmitten.** COLMAP-Parameter und gsplat: Pixel k bei k+0,5; `cv2.remap`
  tastet Pixel k bei k ab → `map = u·(iw/W) − 0,5`. Das Double-Sphere-Modell
  wird wie im Colorizer direkt an `cv2.remap` gegeben.
* **Quaternionen der Gaussians** in gsplat-Reihenfolge (w, x, y, z) — anders
  als `poses.npy`.
* **Gewicht** = Gradient eines Renders mit Farbe 1 nach dieser Farbe (Summe
  der Blendgewichte). Gerechnet mit harten Flächen (Deckkraft ≥ 0,3 → 0,999,
  Breite ×1,5), sonst sammelt verdeckter Boden Leckgewicht über der Schwelle.
* **Onboard-Ansichten** je Linse aus ihrem eigenen Zentrum
  (`T_world_imu · T_imu_cam0 · T_cam0_cami · R_seite`), keine Parallaxe
  zwischen den Linsen.
* **Speicher.** `Datenquelle` im Trainer hält die Bilder im RAM, solange sie
  unter einem Drittel des freien Speichers bleiben (`speichergrenze`, mindestens
  1,2 GB), sonst kommt je Schritt eines von der Platte — 3000 Würfelseiten
  wären 5 GB auf dem kleinsten Rechner mit 7,5 GB.
  `farbe0` rechnet aus demselben Grund stückweise.
* **Gegenprobe.** Die direkte Projektion bekommt dort `tiefe_punkte=ak["pos"]`
  (s. `core/sichtbar.py`): gefärbt wird nur eine Probe, und aus verstreuten
  Punkten entsteht keine Tiefenkarte — ohne das gälte jeder verdeckte Punkt als
  sichtbar und die Gegenprobe fiele zugunsten des Splats aus.
* **Gemeinsamer Datensatz** (`splat/fusion_splat/`, Ebene `fusion_splat`): beide
  Teile entstehen in `maeander/` und `onboard/`, `ansichten.npz` im Hauptordner
  verbindet sie und trägt je Ansicht `bezug`, `herkunft`, `reichweite` und
  wahlweise `bel0_D/_e`. Die Mäanderansichten sind Bezug und werden nicht
  belichtet. Die Onboard-Ansichten teilen sich eine Matrix (`gem_D/_e`, lernt
  bei jedem Onboard-Schritt), je Ansicht kommt nur eine Abweichung dazu, mit
  Halt bei `bel0` (die Abbildung aus `core/fusion.py`, wenn sie
  `fusion.unplausibel` besteht). Eine Matrix je Ansicht allein lernt nichts:
  2373 Onboard-Ansichten in 1500 Onboard-Schritten, am is7-Flug blieb sie bei
  0,997. Die Farbe des Splats steht im Farbraum des Mäanders. Gezogen wird
  abwechselnd je Herkunft, gewichtet mit `ziehen` (z. B. `{"maeander": 2}`).
  Für Onboard-Prüfbilder meldet der Bericht zusätzlich `l1_gemeinsam`: der
  Fehler mit der gelernten gemeinsamen Matrix statt einer nachträglichen. `reichweite` gilt je Ansicht: Onboard 60 m, Mäander
  unbegrenzt. Der Selbsttest prüft das mit fremder Farbmatrix auf der halben
  Szene.
* **`abdeckung`** streicht Pixel wieder, vor denen etwas näher als `min_weite`
  steht (Onboard-Start: der Boden direkt unter der Drohne).

## core/fusion.py

Onboard sieht Fassaden, der Mäander Dächer und Boden; nebeneinander passen die
Farben nicht (anderer Sensor, Weißabgleich, Belichtung). Ohne GPU, direkt auf
den fertigen Farbebenen:

```python
def schaetze_abbildung(quelle, ziel, gewicht=None) -> (M (3,3), t (3,))
def gewicht_maeander(normalen) -> float32 (N,)   # Anteil des Mäanders je Punkt
def fusioniere(onboard, maeander, normalen, …) -> {"rgb","maske","M","t","bericht"}
def quellen(vorhandene) -> (onboard_ebene, maeander_ebene) | None
    # welche Ebenen fusioniert werden; eine Splat-Ebene geht der direkten vor
```

1. **Farbabbildung** Onboard → Mäander, `ziel ≈ M·quelle + t`, auf den Punkten,
   die beide Ebenen gefärbt haben. Dasselbe Modell wie `belichtung_D/_e` im
   Splat-Trainer, nur einmal für den ganzen Flug. Bezug ist der Mäander. Robust
   geschätzt (Huber, IRLS), vorgewichtet mit der Flächenlage: auf waagerechten
   Flächen ist der Mäander verlässlich. Geschätzt auf einer Hälfte der
   Überlappung, geprüft auf der anderen (`abstand_vorher/_nachher`, Median in 0–255).
2. **Mischung** nach `|n_z|` mit weichem Übergang zwischen 0,4 und 0,8 und
   mindestens 10 % je Quelle, wo beide färben. Wo nur eine färbt, bleibt sie
   (Onboard angeglichen).

Die UI nimmt je Seite die Splat-Ebene, falls vorhanden, sonst die direkte
Projektion. Welche es war, steht in `meta.json` zusammen mit `M`, `t` und dem
Bericht. Grenze: bei stark wechselnder Belichtung an Bord reicht eine Abbildung
für den ganzen Flug nicht. Dann gehört die Anpassung je Bild ins gemeinsame
Splat (`datensatz_gemeinsam`), und `M`, `t` von hier dienen dort als Startwert
der Onboard-Matrix.

`unplausibel(M, t, bericht)` sagt, wann die Abbildung kein Kameraunterschied
ist: Diagonale unter 0,4 oder Nebendiagonale über 60 % der Diagonale, oder der
Abstand sinkt nicht unter 60 %. Das passiert, wenn beide Flüge Verschiedenes
zeigen — am is7-Projekt Onboard vom 08.09. aus 2,5–3 m Höhe, Mäander vom 09.09.,
dazwischen umgeparkte Autos; die Matrix bekam negative Spalten (111 → 66).

## core/bundle.py

Ein Projekt lebt im Cache unter einem Namen aus einem Pfad-Hash — von außen nicht
zu finden und nicht mitzunehmen. `bundle` macht daraus einen Ordner und zurück.

```python
TEILE = {"recording": (…, Pflicht), "colors", "panos", "meander", "bags"}

def describe(project, bag_paths=None) -> dict      # was da ist, wie groß
def pruefe_ziel(dest) -> (ok, zustand)             # neu/leer/projekt ok; fremd/datei abgelehnt
def export_project(project, dest, teile, bag_paths=None, calib_path=None,
                   meta_extra=None, progress=None, cancel=None) -> dict
def read_manifest(src) -> dict
def bag_paths_after_import(src, manifest) -> list
def oeffnen(src) -> {"manifest", "project", "bags", "fehlende_bags", "zusammengefuehrt"}
```

Entscheidungen dahinter:

* **Das Bag ist optional und per Vorgabe nicht dabei.** Es ist der Eingang, nicht
  das Ergebnis, und mit 24 GB der große Brocken. Ohne Bag bleibt alles erhalten,
  was aus dem Cache lebt.
* **Mitgenommene Bags bleiben im Exportordner** und werden von dort referenziert;
  ein zweites Mal 24 GB zu kopieren wäre Verschwendung.
* **Geöffnet wird an Ort und Stelle** (`oeffnen`, Menü Datei ▸ Exportiertes Projekt
  öffnen …): gearbeitet wird direkt in `<ordner>/projekt`, ohne Kopie in den
  Cache. `oeffnen` zieht die Bagpfade in `recording/meta.json` (auch die in
  `sources` einer zusammengeführten Aufzeichnung) über den Ordnernamen des Bags auf
  den Ort nach, an dem sie jetzt wirklich liegen — sonst zeigt das Projekt ins Leere
  des fremden Rechners.
* **Ein nicht leerer fremder Zielordner wird abgelehnt** (`pruefe_ziel`), sonst
  schüttet der Export fremde Daten zu. Ist das Ziel eine Datei, lässt der
  Export-Dialog OK ohne Hinweis zu; erst `export_project` lehnt dann ab.
* `recording` ist Pflicht, alles andere wählbar.

## core/georef.py

```python
FIX_TYPE_TEXT = {fix_type: (kurz, lang)}   # 0 "kein GPS" … 8 "PPP"; Gründe und GPS-Reiter

@dataclass
class GpsQuality:
    usable: bool
    reasons: list[str]            # DEUTSCH, z.B. "fix_type=0 (kein GPS-Gerät erkannt)"
    n_total: int; n_good: int
    fix_type_hist: dict[int,int]; median_eph_cm: float | None
    median_sats: float | None; baseline_m: float
    per_fix_good: np.ndarray      # bool (n_total,)

def assess(fixes: list[GpsFix]) -> GpsQuality:
    # Kriterien je Fix: NavSatFix.status>=0, lat/lon != 0, fix_type>=3 (3D),
    # satellites>=6, eph_cm<=500, cov_east/north<=10 m (Sentinels 4294967.295 m
    # u. 9999 cm erkennen!). usable ⟺ n_good>=20 UND baseline_m>=5.

@dataclass
class GeorefResult:
    T_enu_world: np.ndarray       # 4×4: LIO-Welt → lokales ENU (Ursprung=erster guter Fix)
    origin_llh: tuple[float,float,float]
    utm_epsg: int; rms_m: float; n_used: int
    utm_offset: tuple[float,float]  # ENU-Ursprung in UTM

def align(rec: Recording, fixes, quality, progress_cb=None) -> GeorefResult:
    # 1) gute Fixe → ENU (WGS84→ECEF→ENU um ersten guten Fix; pyproj)
    # 2) LIO-Pose zu jedem Fix-Stempel interpolieren
    # 3) 4-DOF gewichtete Ausrichtung (Yaw+xyz; Gewichte 1/eph²): Horizontal-Umeyama
    #    ohne Skalierung + z-Offset  → T_enu_world
    # 4) RMS der Residuen; RuntimeError (deutsch) wenn RMS > max(3 m, 2×median_eph).

def export_las(points_xyz, colors_rgb, georef: GeorefResult | None, path: str): ...
def export_ply_pcd(points_xyz, colors_rgb, path: str): ...   # open3d, Endung entscheidet
```

## core/luftbild.py

Luftbild unter der Karte, über GPS ausgerichtet; Qt-frei. Dienst: WMS Geobasis NRW
`nw_dop_rgb` (DOP 10 cm, ETRS89/UTM 32N EPSG:25832, höchstens 5000 px je Seite,
Lizenz dl-de/zero-2.0); außerhalb NRW bricht `berechne` vor jedem Abruf ab.
```python
def berechne(rec, fixes, welt, cache_dir, progress_cb=None, cancel=None,
             bezug=GPS_BEZUG) -> Luftbild
@dataclass
class Luftbild:   # bild (BGR, Zeile 0 = Norden), ecken (3,3) Welt: unten links,
                  # unten rechts, oben links; lage: LuftbildLage, boden, bbox_utm, res_m, datei
@dataclass
class LuftbildLage:   # T_enu_world (Gier + Ost/Nord), origin_llh (ETRS89), fixe (3×
                      # GewaehlterFix: Zeit, Art, σ, Tempo, LIO-Position, Rest),
                      # gier_grad, sigma_gier_grad, sigma_lage_m, Kontrolle, Vergleich
kandidaten(rec, fixes) / beste_drei(k, mitte, streuung) / ausrichten(rec, fixes, wolke_xy)
bodenebene(punkte) -> {a, b, c, neigung_grad, n_zellen, rms_m}
bild_bereich(lage, wolke_xy) / hole_dop(bbox, res, cache_dir) / ecken_welt(bbox, lage, ebene)
```
* **Gegen Ausreißer:** Die 300 Dreiergruppen mit kleinstem Lagefehler werden an
  allen übrigen Fixen geprüft (Stützung = Median von Rest/σ, ideal 1,18). Gewählt
  wird die mit kleinstem Lagefehler unter denen, die höchstens 1,3-mal (bzw.
  +0,2) so schlecht gestützt sind wie die beste und deren eigene drei Fixe nicht
  über 3σ danebenliegen. Ohne das nahm der Selbsttest einen falschen „RTK-Fix“
  (σ 2 cm, 8 m daneben) und lag 2,45° falsch.
* **Welche drei Fixe:** brauchbar sind Fixe mit Fix (fix_type ≥ 3 oder unbekannt,
  Status ≥ 0), bekannter Unsicherheit σ ≤ 10 m (zuerst aus der NavSatFix-Kovarianz,
  sonst eph_cm) und LIO-Pose zur selben Zeit. σ wächst um Tempo × 0,1 s (möglicher
  Versatz der Zeitstempel). Unter allen Dreiergruppen (je Rasterzelle der beste Fix,
  höchstens 100) gewinnt die mit dem kleinsten erwarteten RMS-Lagefehler über der
  Wolke, `2/Σw + E|x−c|²/Σw|d|²` (w = 1/σ²). Je zwei der drei müssen ¼ der
  Flugausdehnung und 20 s auseinanderliegen (bei kleinen Flügen schrittweise
  gelockert): GPS-Fehler ändern sich langsam, zwei Fixe kurz nacheinander stützen
  sich nicht ab. RTK-Fixe gewinnen damit von selbst.
* **Ausrichtung:** nur Gier und Ost/Nord (gewichteter 2D-Umeyama ohne Maßstab); die
  Karte ist lotrecht (s. Kippkorrektur). Die übrigen brauchbaren Fixe sind die
  Kontrolle (Median der Restabweichung), eine Lösung über alle Fixe der Vergleich.
  Hinweise, wenn keiner der drei RTK ist oder die Drehung unsicherer als 5° ist.
* **Feinausrichtung an der Karte** (`_an_karte`, core/karte.py) nach der GPS-Lage:
  übernommen nur, wenn `KartenAusrichtung.pruefe` sie für eindeutig hält; dann
  `T_enu_world ← M · T_enu_world`, `nachpruefen` rechnet Rest und Kontrolle der
  Fixe neu (= Abstand der Fixe zur Kartenlage), GPS-Hinweise fallen weg. Fehlt
  Netz oder Kartendienst, bleibt die GPS-Lage mit Hinweis. `berechne(karte=False)`
  lässt sie aus (Selbsttest).
* **Georeferenz:** `als_georef(lage)` macht aus der Lage ein `georef.GeorefResult`
  in ETRS89/UTM 32N (EPSG:25832); das Fenster setzt es nach jedem Luftbild für den
  LAS-Export. z: Median über alle brauchbaren Fixe (ENU-z minus LIO-z), nicht nur
  die drei. pyproj rechnet WGS84 ↔ ETRS89 ohne Verschiebung („ETRS89 to WGS 84
  (1)“), `export_las` schreibt die ETRS89-Lage also unverändert; geprüft: LAS gegen
  Luftbild-Lage 0,5 mm.
* **Kompass** (`/gps/compass/mag`) wird nicht genutzt. Am Bag 2026-12-14 lag ein
  festes Störfeld von ~55 µT auf dem Kompass (waagrechtes Erdfeld ~18 µT), die
  Nordrichtung sprang je 30 s um 20–60° und lag ~130° neben der GPS-Drehung;
  `/tf_static` nennt den Livox ungedreht auf dem Flugregler, er ist aber 40° gekippt.
  Die Drehung aus GPS (PPK ±0,8°) und Karte ist ohnehin genauer als ein Kompass.
* **Höhe:** nicht aus dem GPS. Das Bild liegt auf einer Ebene durch den Boden der
  Wolke (je 2-m-Zelle das 5-%-Quantil der Höhe, Zellen weit über der Ebene
  schrittweise verworfen), 0,3 m darunter, damit Bodenpunkte sichtbar bleiben.
* **Bezugssystem je Fix** (`fix_bezug`): ohne Korrekturdaten (fix_type ≤ 3)
  `GPS_BEZUG = "ITRF2014"`, vor allem anderen zur Messepoche nach ETRS89 umgerechnet
  (Ende 2026 in Gelsenkirchen 0,91 m nach 229°); mit Korrekturdaten (fix_type 4–6:
  DGPS, RTK Float/Fixed) `KORREKTUR_BEZUG = "ETRS89"`, weil sie von SAPOS kommen; ein
  Fix mit eigenem Attribut `bezug` (nachgerechnet) bringt ihn selbst mit. Der
  Bericht nennt den Bezug der drei gewählten Fixe.
* **Bildlage:** UTM-Ausschnitt über der Wolke (0,5–99,5-%-Perzentil + 15 m, auf
  10 m gerundet, höchstens 3 km), 0,1 m/px, gröber erst über 5000 px. Drei Ecken
  UTM → ETRS89 → ENU → Welt; UTM ↔ ENU ist auf einigen Kilometern affin
  (Meridiankonvergenz, Maßstab), die vierte Ecke weicht um weniger als 1 mm ab.
* Gemessen am Bag 2026-12-14 (F9P ohne RTK-Lösung, σ ≥ 2,3 m): 1113 brauchbare
  Fixe, Gier erwartet ±2,4°, die übrigen Fixe weichen im Median 12 m ab; Gebäude
  der Wolke liegen 4–8 m neben denen im Luftbild, die Drehung passt.

## core/karte.py

Feinlage der Wolke an amtlichen Karten (Geobasis NRW, dl-de/zero-2.0), Qt-frei; aus
der Auswertung vom 2026-12-09 (ausrichtung_karte.py, geodaten.py) übernommen und auf
ETRS89-ENU umgestellt.
```python
ausrichten(wolke_enu, bahn_enu, boden, origin_llh, cache_dir, progress_cb, cancel)
    -> KartenAusrichtung       # lädt nDOM (WCS) und ALKIS (WFS), ruft suche
suche(wolke_enu, pivot, boden, e0, n1, n, ndom_g, ringe_enu, ...)   # ohne Netz
KartenAusrichtung: dpsi_deg, t_en, pivot, score, anteil_wand/frei/boden, n_waende,
    winkel_kurve, unbestimmt_m, gilt, grund; matrix() (4×4 auf ENU), pruefe(sigma_gier)
```
* **Bewertung** je Gierwinkel (2°, dann 0,25° um den besten) und Verschiebung bis
  ±25 m (FFT-Korrelation, Raster 0,25 m, ±70 m um die Bahnmitte): Wandpunkte
  (RANSAC-Ebenen, senkrecht, > 4 m lang, > 2 m hoch) nahe ALKIS-Kanten (Gauß 0,4 m)
  minus Punkte über nDOM + 1,5 m minus Bodenpunkte in Gebäuden. Höhe unverändert.
* **Übernommen** (`pruefe`) nur mit Score ≥ 0,15, Wandanteil ≥ 0,3, Drehung innerhalb
  3σ der GPS-Drehung (mindestens ±3°), ohne einen anderen Winkel in diesem Fenster
  (> 4° daneben) mit weniger als 0,1 Abstand im Score, und längs der Hauptwand auf
  ≤ 2 m bestimmt (Bereich innerhalb 2 % der Spitze).
* **Gemessen:** Bag 2026-12-14 (PPK-Lage als Start): +1,25°, 3,26 m (Ost +1,75,
  Nord +2,75), Score 0,45 gegen −0,06 für den nächsten Winkel, längs der Hauptwand
  auf 0,25 m bestimmt, 60 s für den ganzen Luftbild-Schritt; in der Draufsicht liegen
  die Wände danach auf den Dachkanten (vorher 2–3 m daneben). Bag 2026-12-09 (GPS-
  Drehung ±198°): nicht übernommen, zweiter Winkel 0,49 gegen 0,54.

## core/sapos.py

SAPOS NRW, Qt-frei; Grundlage der nachträglichen RTK-Auswertung (PPK) der F9P-Rohdaten.
```python
zugang_datei() / zugang_laden() -> (benutzer, passwort) | None
zugang_speichern(benutzer, passwort) / zugang_loeschen() / zugang_pruefen(benutzer, passwort)
stationen(cache_dir) -> list[Station]      # aus Stationsparameter.zip (Sitelogs), 30 Tage Cache
naechste(liste, lat, lon, n=3) -> [(Station, km)]
hole_station_tag(tag, kennung, ziel_dir) -> (obs.rnx, nav.rnx)   # offenes Archiv, 15 s
crx_nach_rnx(text) -> str                  # Compact RINEX 3.0 (Hatanaka) entpacken
utc_tage(t0, t1) -> [date]
```
* **Zugangsdaten** app-weit in `~/.config/super360studio/sapos_zugang.json` (Datei 0600,
  Ordner 0700, Umgebungsvariable `SUPER360_SAPOS_ZUGANG` für Tests), nie im Projekt.
  `zugang_pruefen` meldet sich bei https://gppspro.saposnrw.de an (POST `index.php`,
  Felder `username`/`password`) und wieder ab; angemeldet ist, wem „abmelden“
  angeboten wird. Die Webanwendung liefert mit Anmeldung Daten einer virtuellen
  Referenzstation (VRS) am Flugort im 1-s-Takt, höchstens 90 Tage zurück — nur als
  Bestellung in der Web-Oberfläche, eine Schnittstelle dafür ist nicht dokumentiert.
* **Offenes Archiv** (`ARCHIV`, OpenGeodata NRW, dl-de/zero-2.0): je UTC-Tag ein Zip
  (~220 MB) mit Compact RINEX 3 aller 37 NRW-Stationen (15 s, GPS/GLO/GAL/BDS) und
  den Bahndaten `BRDM00NRW…MN.rnx`; es erscheint mit einigen Tagen Verzögerung.
  `hole_station_tag` liest über HTTP-Range (`_HttpDatei`, Blöcke à 2 MB) nur das
  Inhaltsverzeichnis, die Station und die Bahndaten: für Essen am 2026-12-14 7
  Teilabrufe, 5 s.
* **Stationen:** Koordinaten der Sitelogs in ETRS89/DREF91 (Marker), Antenne und
  Marker→ARP aus dem letzten nummerierten Eintrag 4.x. Nächste zu Gelsenkirchen:
  ESSEN 2582 (12,9 km, LEIAR25.R4 LEIT), HALTERN 2601 (21,5 km), WESEL 2578 (30,7 km).
* **Compact RINEX:** Epochenzeile und Flaggen als Textdifferenz (Leerzeichen = wie
  vorher, `&` = Leerzeichen), Messwerte als Differenzen bis zur Ordnung des Bogens
  (`k&Wert` beginnt einen Bogen, eine Lücke beendet ihn). Geprüft an Essen
  2026-12-14: 5760 Epochen, glatte zweite Differenzen, Code minus Phase ändert sich
  von Epoche zu Epoche um 0,24 m (Code-Rauschen).

## core/ppk.py

Nachrechnen der F9P-Positionen (PPK), Qt-frei. Braucht RTKLIB: rtklibexplorer demo5
b34k, gebaut in `~/rtklib-b34k/bin` (README, Abschnitt PPK); `werkzeuge()` sucht dort,
in `$SUPER360_RTKLIB` und im PATH.
```python
rechne(bag, fixes, rec, ppk_dir, sapos_dir, progress_cb=None, cancel=None) -> PpkErgebnis
wende_an(fixes, epochen) -> list          # Kopien mit nachgerechneter Lage, Rest unverändert
laden(ppk_dir) -> PpkErgebnis | None      # ppk/ppk.json
lio_pruefung(rec, stamps, enu, sigma_rtk) -> {sigma, rest, mit_bahn, rest_median}
lies_pos(pfad) / schreibe_konfig(pfad, basis_xyz, arp) / obs_zeitraum(pfad) / cn0_median(pfad)
```
* **Ablauf:** UBX-Strom (`BagReader.read_ubx`) → `convbin` (RINEX 3.04) → nächste
  SAPOS-Station (> 70 km: Abbruch) und ihre Tagesdaten je UTC-Tag (core.sapos) →
  `rnx2rtkp` kinematisch mit `KONFIG` (vorwärts + rückwärts, GPS/GLO/GAL/BDS,
  GLONASS ohne Mehrdeutigkeit, fix-and-hold, `misc-timeinterp` für die 15-s-Basis),
  Basis an der Sitelog-Koordinate mit ARP-Exzentrizität (ohne ANTEX).
* **Zuordnung** über die GPS-Wochenzeit (`GpsFix.itow_ms` = NAV-PVT iTOW = `.pos`
  im GPST-Wochenformat). Q1 → fix_type 6, Q2 → 5, Q3/Q4 → 4; Einzellösungen (Q5)
  bleiben beim Original. Nachgerechnete Fixe tragen `bezug="ETRS89"` und `ppk_q`.
* **Ehrliche Unsicherheit:** RTKLIBs σ ist bei schlechtem Empfang viel zu klein
  (Bag 2026-12-14: Float σ 0,3 m, tatsächlich 3–4 m daneben). `lio_pruefung` richtet
  alle Epochen robust (Cauchy-Gewichte) an der LiDAR-Bahn aus und setzt je Epoche
  σ = max(σ RTKLIB, Median des Rests im Fenster ±10 s / 1,1774). Das Luftbild und
  die Georeferenz gewichten danach.
* **Im Fenster** (`ui/fenster/sapos.py`): Knopf „Mit SAPOS nachrechnen (PPK)“ im
  Reiter GPS (frei mit Bag mit `…/ubx`, Karte und RTKLIB), Haken „Nachgerechnete
  Positionen verwenden“ (`_fixes` ↔ `_fixes_roh`); jede Umschaltung bewertet die
  Fixe neu (`georef.assess`) und verwirft Georeferenz und Luftbild. Beim Öffnen
  wendet `_ppk_aus_projekt` ein gespeichertes `ppk/ppk.json` an.
* **Gemessen am Bag 2026-12-14** (Basis ESSEN, 12,9 km, 15 s): 18 Fixed, 535 Float,
  489 DGPS; 1019 von 1735 Fixen übernommen; Rest gegen die LiDAR-Bahn im Median
  3,9 m (vorher 9,7 m). Keine Einstellung (Systeme, Höhen-/Signalmaske, AR-Modus) kam
  unter 1 m. Ursache ist der Empfang: GPS L1 28 dB-Hz im Median (SAPOS Essen 42–47),
  9 Satelliten je Epoche, Galileo E5b ohne Phase, BeiDou nur B1I. Die Aufnahme lief
  1,5 m über dem Startpunkt mit 1,4 m/s (getragen), zuletzt im Gebäude.

## core/exploration.py

Explorationsgrad: welchen Anteil des Zielgebiets der Flug beobachtet hat — dieselbe
Rechnung wie `BA_Evaluation/auswertung_exploration.py`, damit GUI und Bachelorarbeit
dieselben Zahlen zeigen (nachgeprüft an drei Flügen, identisch bis zur
Nachkommastelle: 2026-09-18 98,4 % / 100,0 % und 19,5 Prozentpunkte Zuwachs,
2026-09-08 96,8 % / 100,0 %, Flug6 69,9 % / 99,2 % und 38,7 Prozentpunkte).

```python
TOPIC_BOX = "/exploration/box"; TOPIC_SCAN = "/quad0_pcl_render_node/cloud"
TOPIC_ODOM = "/quad_0/lidar_slam/odom"; TOPIC_STATUS = "/epic/bridge_status"
TOPIC_MODE = "/mavros/state";  VOXEL_M = 0.5

class KeineExplorationsdaten(RuntimeError): ...   # Bag ohne EPIC-Topics (kein Defekt)

@dataclass
class Explorationsgrad:
    prozent: float | None          # im Explorationsmodus (None = keine Phase im Bag)
    prozent_flaeche: float | None  # dasselbe für die Grundfläche (Draufsicht)
    prozent_gesamt: float; prozent_flaeche_gesamt: float      # ganzer Flug
    stand_beginn: float | None; stand_ende: float | None; zuwachs: float | None
    box_min: list[float]; box_max: list[float]
    volumen_m3: float; flaeche_m2: float; voxel_m: float
    phasen: list[tuple[float, float]]; quelle: str            # woher die Phasen stammen
    dauer_s: float; strecke_m: float
    scans: int; scans_phase: int; bag_dauer_s: float; bag: str
    verlauf_t: list[float]; verlauf_p: list[float]            # ganzer Flug über der Zeit
    hat_phase: bool      # Property
    wert: float          # Property: prozent, sonst prozent_gesamt
    bezug: str           # Property: "Explorationsmodus" | "ganzer Flug"
    def kurz(self) -> str; def text(self) -> str              # Anzeige bzw. Bericht
    def als_dict(self) -> dict; @classmethod aus_dict(cls, d) -> "Explorationsgrad"

def berechne(bag_path: str, voxel: float = VOXEL_M, progress=None, cancel=None
             ) -> Explorationsgrad: ...
def lies_box(reader); def lies_flugbahn(reader); def lies_phasen(reader)

# für den Arbeiter der UI, jeweils -> (Explorationsgrad | None, Hinweis)
def rechnen_und_ablegen(bag_path, project, log_cb, progress_cb, cancel, von=0.0, bis=1.0)
    # rechnen und als exploration.json ablegen; fehlende EPIC-Daten oder ein Fehler
    # werfen das Öffnen nicht um, nur ein Abbruch geht nach oben
def holen(bag_path, project, log_cb, progress_cb, cancel, von=0.0, bis=1.0)
    # wie rechnen_und_ablegen, nimmt aber exploration.json, wenn brauchbar
def aus_cache(gespeichert) -> (Grad | None, Hinweis)   # wirft TypeError/ValueError
```

Verfahren: Box aus `/exploration/box` (CUBE-Marker) in Zellen von `voxel` zerlegen; je
Scan aus `/quad0_pcl_render_node/cloud` jeden Strahl Sensor→Messpunkt in Schritten von
`voxel/2` abtasten (Sensorposition = zeitlich nächste `/quad_0/lidar_slam/odom`,
Reichweite gekappt an der entferntesten Box-Ecke); jede getroffene Zelle gilt als
beobachtet. **Zwei Raster in einem Durchlauf**: alle Scans (ganzer Flug) und nur die
Scans im Explorationsmodus — der Vergleichswert kostet damit nichts extra.
Explorationsmodus = `FEEDING` aus `/epic/bridge_status`, ersatzweise `OFFBOARD` aus
`/mavros/state`; gibt es beides nicht, flog niemand autonom: `prozent` ist dann `None`
und `wert` fällt auf den ganzen Flug zurück (`bezug` sagt, was gilt).

Gelesen wird das Bag direkt (`rosbags`, eigener Typestore mit `mavros_msgs/State`),
**nicht** die FAST-LIO-Aufzeichnung des Studios: Box, Scans und Bahn stammen so alle
aus dem Weltsystem der Onboard-Kartierung. Die lotrecht gedrehte Studio-Karte
(`gravity_level`) würde gegen die Box verkippen. Laufzeit rund 3 s für 1000 Scans; das
Ergebnis liegt danach als `exploration.json` im Projekt.

## ui/explorationsgrad.py — `class ExplorationsgradAnzeige(QFrame)`

Kachel in der rechten Ecke der Menüleiste
(`menuBar().setCornerWidget(w, Qt.TopRightCorner)`), in jedem Bereich sichtbar:
Überschrift, Bezug (`Explorationsmodus · 83,0 s` bzw. `ganzer Flug`) und rechts groß der
Wert; Ampel ab 85 % grün, ab 60 % gelb, darunter orange. Zustände: `leeren()`,
`rechnet()`, `ohne_daten(grund)`, `setze(grad)`; ein Klick meldet `angeklickt` → das
Fenster zeigt `grad.text()` im Dialog. **Die Breiten von Text und Wert sind fest**: die
Menüleiste fragt die Größe der Ecke nur einmal ab, ein wachsender `sizeHint` würde
abgeschnitten.

## ui/cloud_view.py — `class CloudView(QWidget)`

VTK (QVTKRenderWindowInteractor). API (alles Slots-tauglich, Aufruf aus GUI-Thread):
```python
def set_cloud(self, points: np.ndarray, colors: np.ndarray | None = None,
              intensity: np.ndarray | None = None, valid: np.ndarray | None = None): ...
def set_path(self, positions: np.ndarray | None): ...   # Polyline der Trajektorie
# Optionen (Setter; das Fenster setzt sie aus seinem Zustand und den Einstellungen,
# s. AnzeigeMixin._push_display_settings):
set_point_size(float 0,5..10, Viertelschritte); set_color_mode(str in {"rgb","hoehe","intensitaet","uniform"});
set_only_colored(bool)    # valid-Maske anwenden ("nur eingefärbte Punkte")
set_voxel_display(float)  # 0=aus, sonst Anzeige-Downsample in m (numpy-Grid-Hash)
set_background(str in {"dunkel","hell"}); set_eyedome(bool)  # EDL, Fallback ohne
def reset_camera(self); def screenshot(self, path: str)
# Leiste und Zusatzschichten
set_farbmodi(eintraege: [(schluessel, text, verfuegbar)], aktuell); setze_farbmodus(key)
set_temperatur(temp | None); set_temperatur_anzeigen(bool)
set_mesh(vertices, triangles, normals); set_mesh_farben(rgb, ok); set_mesh_restpunkte(maske)
set_mesh_schalter(bool, text=None); mesh_an() -> bool
set_preview_cloud(points | None, color); set_preview_visible(bool)   # zweiter Flug, orange
set_luftbild(rgb | None, ecken=None, marken=None); luftbild_an() -> bool
                          # texturiertes Viereck + nummerierte Marken (GPS 1..3, orange)
set_measure(bool); clear_measure(); cut_planes() -> (unten, oben) | None
messen_folgt(action)      # Knopf Messen folgt ab jetzt der QAction (aktionsknopf)
# Signale
measured(object, object); farbmodus_gewaehlt(str); punktgroesse_geaendert(float)
temperatur_umgeschaltet(bool); mesh_umgeschaltet(bool)
```
Den Knopf **Messen** ersetzt das Fenster beim Bau über `messen_folgt` durch einen
Knopf der Aktion `measure` (in `_messen_gruppe`): Freigabe, Tooltip und Haken kommen
von ihr, ein Klick löst sie aus, ihr Handler schaltet `set_measure`. Ohne Aktion
(Selbsttest) schaltet der Knopf das Messen selbst.
**Leiste über der Ansicht** (`_leiste_bauen`): Farbe, Punktgröße (Schieber in
Viertelpixeln), Messen, Temperatur anzeigen, Mesh, Luftbild (ein/aus, frei erst mit
Bild), Ansicht zurücksetzen und rechts
ein Hinweis zur Maus. Sie ist der einzige Ort für Farbe und Punktgröße; dieselbe
Farbe trägt das Menü Ansicht ▸ Farbe, beide aus der Tabelle `_FARBEN` in
`ui/fenster/anzeige.py` (Farbmodi und Farbebenen, fehlende Ebenen grau). Die Leiste
meldet nur über ihre Signale, Messen über die Aktion (s. o.); Zustand ist
`_color_mode`, `_layer_key` und `_point_size` am Fenster, `_setze_farbe` gleicht
Leiste, Menü und Ansicht ab.
`_Leistenfluss` legt die Gruppen in Reihen und bricht bei schmaler Arbeitsfläche
um, statt sie breit zu halten; `_Hinweis` kürzt den Hinweis mit „…“ (voller Text im
Tooltip) und lässt ihn unter 60 px ganz weg.
Rechts am Rand der Höhenschnitt (`CutBar`, vtkPlane am Mapper).

vtkPolyData + vtkVertexGlyphFilter vermeiden bei 9 Mio Punkten — stattdessen
`vtkPolyData` mit direktem `vtkCellArray` aus arange (oder `vtkGlyph3DMapper`); Farben
als `vtkUnsignedCharArray` (RGB). Höhe: Turbo/Viridis-Colormap über z-Perzentile 2..98.
EDL: `vtkRenderStepsPass`+`vtkEDLShading` (try/except → Checkbox deaktivieren).
`if __name__=="__main__":` Selbsttest 2 Mio Zufallspunkte + screenshot.

## ui/pano_view.py — `class PanoView(QWidget)`

```python
class PanoSource:   # abstrakt, threadsicher
    count: int; stamps: np.ndarray; fps: float
    def get_pano(self, idx: int) -> np.ndarray: ...  # BGR

class StitchingPanoSource(PanoSource):
    # BagReader + EquirectStitcher + JPEG-Disk-Cache (pano_<W>/, quality 92) + RAM-LRU(8);
    def __init__(self, bag, calib_json, width, cache_dir): ...

class PanoView(QWidget):
    def set_source(self, src: PanoSource): ...
    frameChanged = pyqtSignal(int, float)   # (idx, stamp) — für Kopplung an 3D später
```
Player: Play/Pause (Space), Frame ±1 (←/→), Speed-Combo 0.25/0.5/1/2/4×, Zeit-Slider,
Label "Frame i/N — t=…s". Anzeige: QGraphicsView, Mausrad-Zoom 10 %–1600 % auf
Mauszeiger (AnchorUnderMouse), Drag-Pan (ScrollHandDrag), Doppelklick/Knopf "Einpassen",
Knopf "Bild speichern …" (aktuelles Pano als Datei). Dekodier-/Stitch-Arbeit in QThread-Prefetcher (aktuellen + nächste 4
Frames vorladen), UI nie blockieren; Drop-Frames wenn zu langsam (Stamps-basiert).
`if __name__=="__main__":` Selbsttest mit synthetischer Quelle.

## ui/gps_panel.py — `class GpsPanel(QWidget)`

Zeigt GpsQuality: Ampel (rot/gelb/grün), Kennzahlen-Tabelle (fix_type-Histogramm,
Satelliten, eph, Baseline), Gründe-Liste, Knopf "Georeferenzierung ausführen"
(nur aktiv wenn usable) → zeigt GeorefResult (EPSG, RMS, Ursprung) + Hinweistext.
Signal `georefReady = pyqtSignal(object)`. Unter den Gründen der Abschnitt **GPS
verbessern (SAPOS NRW)**: Zeile, ob ein SAPOS-Zugang hinterlegt ist
(`zeige_sapos_zugang`, liest core.sapos), Knopf „SAPOS-Zugangsdaten …“ sendet
`saposZugangGewuenscht`, das Fenster öffnet den Dialog (`ui/fenster/sapos.py`, wie
Werkzeuge ▸ SAPOS-Zugang) und frischt die Zeile danach auf. Im selben Abschnitt
„Mit SAPOS nachrechnen (PPK)“ (`ppkGewuenscht`, Freigabe über `set_ppk_moeglich`
mit Grund im Tooltip), Haken „Nachgerechnete Positionen verwenden“
(`ppkUmgeschaltet`) und der Bericht (`set_ppk`). Darunter der Abschnitt
**Luftbild**: Knopf
„Luftbild an den 3 besten Fixen ausrichten“ (frei mit Karte und ≥ 3 Fixen) sendet
`luftbildGewuenscht`; das Hauptfenster rechnet im Arbeiter (`ui/fenster/luftbild.py`,
`core.luftbild.berechne`), zeigt das Bild in der 3D-Ansicht und den Bericht über
`set_luftbild(ergebnis)`. Jedes `set_quality` (neues Bag, neue Karte, Zusammenführen)
leert ihn und sendet `luftbildVerworfen`, das Fenster nimmt das Bild dann aus der
Ansicht. Der Inhalt des Reiters liegt in einem Rollbereich.

## ui/main_window.py — `class MainWindow(QMainWindow)`

Gestartet wird nur über `app.py` (bzw. `run_gui.sh`); `ui/main_window.py` hat keinen
eigenen Start und keinen Selbsttest. Fenster: 1600×950, Titel "Super360 Studio",
qdarktheme dark + Akzent #4FC3F7.

### Aufbau: Mixins und Besitzregel

`MainWindow` erbt von je einem Mixin pro Fachbereich (`ui/fenster/*.py`, s.
Verzeichnis) und zuletzt von `QMainWindow`; `self` ist in jedem Mixin das
Hauptfenster. `ui/main_window.py` selbst enthält nur `__init__` (der ganze
Sitzungszustand), `_build_ui`, `_SECTIONS`, `_build_sidebar`, die Breite der
Seitenleiste (`_leiste_*`) und `closeEvent`. Regeln (s. `ui/fenster/__init__.py`):

- Den Sitzungszustand legt nur `MainWindow.__init__` an; kein Mixin hat ein eigenes
  `__init__`.
- Jede Mixin-Datei nennt in ihrem Kopf, welche Attribute des Fensters sie schreibt.
- Neue Helfer tragen ein Bereichspräfix (`_merge_…`, `_meander_…`, `_mesh_…`,
  `_splat_…`, `_leiste_…`); kein Name darf in zwei Mixins vorkommen, sonst überdeckt
  einer still den anderen (`scripts/umbau/pruefe_alles.sh`, Stufe `namen`).
- Abschnitte der Seitenleiste baut je eine Methode `_abschnitt_<schlüssel>`.

### Layout

Arbeitsfläche links, Seitenleiste rechts, beide in einem waagerechten `QSplitter`.
Arbeitsfläche: QTabWidget "3D-Karte" (CloudView mit Messzeile darunter) /
"360°-Video" (PanoView) / "GPS" (GpsPanel) / "Protokoll" (QPlainTextEdit, alle
log_cb-Zeilen). Statusleiste: aktueller Schritt, Frame-Anzeige, Fortschrittsbalken
(nur während eines Schritts) und Abbrechen-Knopf. Oben rechts in der Menüleiste die
Explorationsgrad-Kachel (s. ui/explorationsgrad.py); sie wird beim Öffnen eines Bags
mitgerechnet (aus `exploration.json`, sonst frisch, `core.exploration.holen`) und über
*Werkzeuge → Explorationsgrad neu berechnen* am Cache vorbei erneuert (nicht in einer
zusammengeführten Karte, s. core/merge.py).

**Seitenleiste** (`QScrollArea` um einen `SectionStack`), frei in der Breite:

- Untergrenze ist der breiteste Abschnittskopf (`SectionStack.kopfbreite()`) plus
  Rahmen und senkrechte Scrollleiste. Darunter lässt sie sich nicht ziehen, auch
  nicht ganz zu (`_splitter.setCollapsible(1, False)`): eine auf 0 px gezogene Leiste
  gälte weiter als sichtbar, und Ctrl+B holte sie nicht zurück.
- Schmaler als ihr Inhalt brechen die Formzeilen um (Beschriftung über dem Feld,
  `bausteine._wrappable`), Knopfreihen stellen sich untereinander
  (`bausteine._Knopfreihe`, Höhe nach `heightForWidth`), Hinweiszeilen über die volle
  Breite brechen um, ebenso lange Haken, Aktionsknöpfe und Unterblock-Köpfe
  (`bausteine._Umbruch`, s. Bausteine). Bis zur Untergrenze braucht es so keine
  waagerechte Scrollleiste; sie bleibt als Rückfall, statt abzuschneiden. Breiter
  gezogen wachsen Auswahlen und Zahlenfelder mit.
- Startbreite ohne gespeicherten Wert: gemessen am breitesten Abschnitt bzw. an
  breitester Beschriftung plus breitestem Feld über alle Abschnitte (400–720 px).
- Die gezogene Breite gilt app-weit und über einen Neustart: `<Cache-Wurzel>/
  seitenleiste.json` als `{"breite": <int>}` (atomar). Geschrieben wird nur, wenn der
  Splitter wirklich gezogen wurde (`splitterMoved`, 1 s entprellt, und in
  `closeEvent`); ausgeblendet (0) zählt nicht. Fehlt die Datei oder ist sie kaputt,
  gilt die gemessene Breite ohne Meldung; ein Wert unter der Untergrenze wird
  angehoben. Kein QSettings, kein Schlüssel in settings.json.
- Passt eine breite Leiste neben die Mindestbreite der Arbeitsfläche nicht ins
  Fenster, wird das Fenster beim Start verbreitert, höchstens auf die Bildschirmbreite.
- Ctrl+B (Ansicht ▸ Seitenleiste) blendet sie aus; gemerkt in der Einstellung `sidebar`.
  Menühaken und Einstellung lesen `not isHidden()`, nicht `isVisible()`: vor dem
  ersten `show()` ist nichts sichtbar, der Haken stünde sonst nach dem Start falsch.

### Die 11 Abschnitte (`_SECTIONS`, Ablauffolge)

Nummern tragen nur die Schritte des Ablaufs. Der Zustand auf/zu steht in der
Einstellung `sections`, samt den einklappbaren Unterblöcken.

| Schlüssel | Titel | Start | Mixin | Inhalt |
|---|---|---|---|---|
| aufnahme | 1 · Aufnahme | offen | projekt | `Rosbag öffnen …` \| `Projekt öffnen …`, Info-Tabelle |
| karte | 2 · Karte (FAST-LIO2) | offen | projekt | Konfiguration (whs_dense.yaml „Maximal dicht“, mid360.yaml „Schnell“), Abspielrate 0,25–2,0, `Karte berechnen`, Kennzahlen |
| extrinsik | 3 · Kamera-Kalibrierung | zu | kalibrierung | Gier/Nick/Roll/X/Y/Z (FeinRegler), `Automatisch kalibrieren (grob)` \| `Überlagerung prüfen`, `Extrinsik zurücksetzen` (mit Rückfrage, speichert) |
| zusammen | 4 · Zusammenführen (optional) | zu | zusammenfuehren | `Zweiten Flug laden …`, Lage X/Y/Z/Gier, `Automatisch ausrichten` \| `Nur fein ausrichten (ICP)`, `Zusammenführen` \| `Zweiten Flug verwerfen`, Haken `Zweiten Flug (orange) zeigen` |
| einfaerbung | 5 · Einfärbung (360°-Kamera) | offen | einfaerbung | Helligkeit von/bis, Frames je Scan, Himmelssaum, Haken `Drohnenteile ausblenden` mit `Zeigen`, Linsen (beide/vordere/hintere), Linse, Linsenrand; Haken `Blaulicht filtern` blendet den Unterblock Blaulicht ein (mit `Blaumaske zeigen`); `Einfärben` |
| maeander | 6 · Mäander-Einfärbung | zu | maeander, maeander_justage | Flug wählen, Thermal-Haken, `Automatisch: ausrichten bis zur Farbe`, `Ausrichten` \| `Optik einmessen`, `Feinausrichten` \| `Einfärben`, Sichtbarkeits-Haken, `Im Fenster justieren …`, Lagetext; einklappbarer Unterblock Hauptpunkt |
| splat | 7 · Gaussian Splat und Fusion | zu | splat | `GPU und Interpreter prüfen`, gemeinsame Parameter; Unterblöcke Mäanderflug, 360°-Kamera, Beide gemeinsam (`Fusionieren (ohne Splat)`, `Beide in einem Splat einfärben`) |
| mesh | 8 · Mesh | zu | mesh | Mesh-Raster, Detail (Tiefe), Ränder kürzen, Hybrid |
| export | 9 · Export | offen | export | `PLY/PCD speichern …`, `LAS speichern …`, Statuszeile Georeferenz (`_lbl_georef`), `Projekt exportieren …` |
| anzeige | Anzeige | offen | anzeige | Nur eingefärbte Punkte, Anzeige-Voxel, Hintergrund, Kantenbetonung (EDL), Flugbahn zeigen |
| wiedergabe | Wiedergabe (RViz) | zu | wiedergabe | `Starten` \| `Beenden` \| `Wiederholen`, Zustand |

Farbe und Punktgröße stehen nicht in der Seitenleiste, sondern nur in der Leiste über
der 3D-Ansicht und im Menü Ansicht ▸ Farbe (s. ui/cloud_view.py). Die Mäander-
Handjustage gibt es nur im Ausrichtfenster (s. core/meander.py, Lage und Handjustage).

### Menüs und Befehlstabelle (`ui/menubar.py`)

Menüs: **Datei** (öffnen, laden, exportieren, speichern, beenden) · **Ablauf**
(`Karte berechnen (FAST-LIO2)` und je ein Untermenü für Kamera-Kalibrierung,
Zusammenführen, Einfärbung (360°-Kamera), Mäander-Einfärbung, Gaussian Splat und
Fusion, mit den Knopftexten) · **Ansicht** (Farbe ▸, Hintergrund ▸, Bereich ▸,
Kantenbetonung (EDL), Ansicht zurücksetzen, Höhenschnitt aufheben, Zweiten Flug
(orange) zeigen, Seitenleiste, alle Abschnitte auf/zu) · **Werkzeuge** (Messen,
Explorationsgrad neu berechnen, RViz-Wiedergabe ▸, Einstellungen auf Vorgabe,
Installierte Teile prüfen, SAPOS-Zugang …) · **Hilfe**. 15 Kürzel (u. a. Ctrl+O, F5, F6, F7, M, R,
Ctrl+B).

`BEFEHLE` beschreibt jeden der 48 Befehle an einer Stelle (`Befehl`: schluessel,
text, handler, menue, kuerzel, tooltip, braucht, frei_bei_busy, schaltbar, signal,
knopf, trenner). `baue(win)` legt Menü und Aktionen an, bevor die Seitenleiste
entsteht, und scheitert laut, wenn dem Fenster ein Handler fehlt. Knöpfe der
Seitenleiste entstehen über `_befehlsknopf(schluessel)` (`bausteine.aktionsknopf`):
sie folgen ihrer Aktion in Freigabe und Tooltip, tragen den Knopftext der Tabelle
und lösen beim Klick genau einmal `action.trigger()` aus. `_update_enabled` rechnet
einen Zustand (`bag`, `rec`, `world`, `calib`, `flug`, `lage`, `thermal`,
`zweitflug`, `fusion`) und ruft `schalte(actions, zustand, busy)`: ein gesperrter
Befehl nennt im Tooltip, was fehlt (`GRUENDE`), während eines Schritts
`GRUND_BESCHAEFTIGT`, außer er ist `frei_bei_busy`.

`braucht` nennt außerdem die nachrüstbaren Teile aus `core.installation.TEILE`:
`ros` (Karte berechnen), `maeander` (alle Mäanderbefehle, Mäander- und
Gemeinsam-Splat), `colmap` (Ausrichten, Automatisch, Einfärben, Mäander- und
Gemeinsam-Splat), `splat` (die drei Splat-Befehle). Fehlt eins, ist der Befehl
grau, und der Tooltip nennt nur `grund_installation(…)`: „Nicht installiert:
<Teil> – mit ./installieren.sh nachrüsten.“, auch während eines Schritts. Abschnitte und Knöpfe bleiben sichtbar.
Das Fenster erkennt die Teile einmal in `__init__` (`_installiert`), Werkzeuge ▸
Installierte Teile prüfen (`_on_teile_pruefen`) erkennt neu. `_freigabe_teile`
lässt `colmap` gelten, solange kein Flug samt Projekt gewählt ist oder im
Arbeitsordner `meander/` schon ein COLMAP-Modell liegt (`meander.hat_modell`).
Außerhalb der Tabelle: die RViz-Wiedergabe (`_refresh_rviz_state`) ist ohne `ros`
gesperrt und nennt den Grund an allen drei Befehlen; „Zweiten Flug laden“ fragt
ohne `ros` nicht nach einer Kartenberechnung, sondern meldet sie als nicht möglich.
`splat_pruefen` und `meander` bleiben frei.

### Einstellungen (`ui/fenster/einstellungen.py`)

Eine Tabelle `_EINSTELLUNGEN` mit allen 49 Schlüsseln der `settings.json` (Schlüssel,
Vorgabe, Bindung am Fenster, Lesart, Art); `_LESEN` und `_SCHREIBEN` setzen je
Lesart um, `_DEFAULT_SETTINGS` (30 vorbelegte) ist daraus abgeleitet. Ohne Wirkung,
aber weiter gelesen und gespeichert: `pano_width` (die Breite ist fest 1920),
`meander_solo` und `mesh_stand` (immer mit der Vorgabe); sie bleiben, damit das
Dateiformat stabil bleibt. Gespeichert wird bei jeder Änderung und beim Schließen in
`cache/<bag>/settings.json`; scheitert das Schreiben (`OSError`), steht es im
Protokoll („Einstellungen nicht gespeichert: …“). „Einstellungen auf Vorgabe“ setzt
die Werte zurück, nicht den Klappzustand der Abschnitte.

### Bausteine (`ui/bausteine.py`, `ui/collapsible.py`, `ui/feinregler.py`)

- `knopf`, `aktionsknopf`, `aktionshaken`, `knopfzeile` (`_Knopfreihe`: nebeneinander,
  sonst untereinander), `zahl`, `auswahl`, `haken`, `schieber`, `reglergruppe`,
  `Unterblock` (einklappbar oder nur Überschrift), `still_setzen` (Wert ohne Signal,
  auch an einer QAction), `bgr_zu_pixmap`, `speicherpfad`, `einmal_timer`; dazu
  `_ImageDialog`, `_compact_combo`, `_wrappable`.
- Umbrechende Texte: `_Umbruch` bricht den Text an Wortgrenzen um, wenn die Breite
  nicht reicht (nicht schmaler als das längste Wort, Höhe über `heightForWidth`,
  `text()` bleibt der volle Wortlaut); breit genug zeichnet Qt wie sonst.
  `_UmbruchHaken` (QCheckBox; `haken`, `aktionshaken`, in voller Fläche anklickbar),
  `_UmbruchKnopf` (QPushButton; `aktionsknopf`), `_UmbruchKopf` (QToolButton; Kopf
  eines `Unterblock`, über `Section._kopf_klasse`). Die Köpfe der Abschnitte brechen
  nicht um, sie bestimmen die Untergrenze der Seitenleiste.
- `Section`/`SectionStack`: `add`, `finish`, `melde_an` (einklappbaren Unterblock mit
  Schlüssel anmelden, z. B. `maeander.hauptpunkt`), `sections`, `kopfbreite`,
  `states`/`set_states`/`set_all`.
- `FeinRegler` (grober + feiner Schieber, nach außen wie QDoubleSpinBox), Fabriken
  `regler_meter`, `regler_grad`, `regler_prozent`, `regler_pixel`,
  `regler_millimeter`; Rasterfunktionen `auf_raster`, `raster_meter`, `raster_grad`,
  `raster_prozent` rechnen ohne Qt, was der Regler zeigen würde.
  `FeinRegler.maximum` hat in der App keinen Aufrufer mehr und bleibt für die
  Prüfwerkzeuge (`scripts/umbau/schnappschuss.py`).

### Arbeiter (`ui/jobs.py`)

EIN generisches `class Worker(QThread)`: `fn(progress_cb, cancel, log_cb)`, Signale
progress(float,str)/finished(object)/failed(str)/log(str), `cancel` ist ein
`threading.Event`; `cancellable=False` lässt den Abbrechen-Knopf gesperrt. Der Job
fasst kein `self` und keine Widgets an; was er braucht, sammelt der Handler vorher im
GUI-Thread ein (Stufe `threadregel` der Sammelprüfung). `_start_worker` startet einen
Schritt nach dem anderen: läuft schon einer, lehnt es ab (Protokoll, Dialog
„Beschäftigt“, Automatik angehalten). Während eines Schritts sind die Befehle
gesperrt; das Abbrechen setzt das Event.

Die Mäander-Automatik (`_auto_kette`) lebt davon, dass jeder Schritt im Fertig-Zweig
den nächsten startet. Tut er das nicht (Hinweis, verneinte Rückfrage, Fehler im
Fertig-Zweig), setzt `_worker_done` die Kette zurück, mit Protokollzeile; ebenso
`_on_meander_auto`, wenn schon der erste Schritt nicht anläuft. Ein späterer
Einzelschritt läuft so nicht in die Kette weiter. Die COLMAP-Rückfrage
(`_meander_ask_colmap`) stellt die Automatik einmal beim Start, nicht noch einmal im
Ausrichten.

**RViz-Arbeiter** (`ui/fenster/wiedergabe.py`): `Starten` ist ein Schritt wie jeder
andere. `Beenden` und `Wiederholen` laufen über `_rviz_job(…, eigener=True)` in einem
eigenen Arbeiter (`_rviz_worker`) neben dem Schritt, setzen weder `_busy` noch
`_worker` und sperren, solange sie laufen, die drei Befehle der Wiedergabe. Ein
700-ms-Takt gleicht die Knöpfe an die echte Prozesslage an. `closeEvent` wartet auf
den Schritt und auf den RViz-Arbeiter, bevor der Player geräumt wird.
Die Statuszeile gehört dem Schritt; läuft keiner, zeigt sie den RViz-Arbeiter
(`_rviz_status` mit seinem Text `_rviz_text`, Fortschritt über `_rviz_fortschritt`)
und danach „Bereit“ bzw. „Fehlgeschlagen — … (s. Protokoll)“. Endet ein Schritt,
während der RViz-Arbeiter noch läuft, gibt `_set_busy` ihm die Statuszeile zurück.
`RvizPlayer.ensure_metadata` rekonstruiert unter einer eigenen Sperre
(`_meta_lock`, nicht `_lock`, das der Takt abfragt): ein zweiter Aufruf wartet und
findet dann die Datei, statt ein zweites reindex zu starten.

### Öffnen

Beim Bag-Öffnen: project.py-Cache prüfen und Vorhandenes (Recording/Farben/Panos)
sofort laden; Farbebenen liest `_reload_layers`. Projekt aus dem Cache öffnen
(Ctrl+Shift+P) und exportiertes Projekt öffnen (Ctrl+I, `core.bundle.oeffnen`) laufen
über `_oeffne_projekt`: ein einzelner Flug, dessen Bag da ist, geht den Weg des
Bag-Öffnens; ein zusammengeführter oder einer ohne Bag wird ohne Bag geöffnet — Karte,
Farben und Export sind da, 360°-Video und GPS-Prüfung nicht.

Jeder Projektwechsel geht durch `_clear_bag_state`: ein offenes Ausrichtfenster
schließt (es rechnet mit Wolke und Lage des alten Projekts), und der Mäanderflug wird
vergessen; das neue Projekt bringt seinen aus der Einstellung `meander_dir` mit
(`_setze_maeanderordner`, samt Thermal-Haken nach den vorhandenen _T.JPG). Bricht man
das Vorbereiten des 360°-Videos ab, lädt die Karte trotzdem (`_on_pano_ready` mit
None); nur das Video bleibt leer.

**Autotest-Haken:** Ist `SUPER360_AUTOTEST=<bagpfad>` gesetzt, öffnet das Fenster
beim Start dieses Bag, wartet auf die Cache-Artefakte, schaltet durch alle Reiter,
legt Screenshots unter `SUPER360_AUTOTEST_OUT` ab und beendet sich mit Exit-Code 0;
2 bei einem Fehler im Arbeitsschritt oder fehlenden Screenshots, 3 nach sieben
Minuten ohne Ergebnis (`ui/fenster/autotest.py`).

## core/project.py

```python
DEFAULT_CACHE_ROOT                 # SUPER360_CACHE_ROOT, sonst ~/RosBagSuper_Gui/rosbag_suite/cache
def lies_aufzeichnungs_meta(rec_dir) -> dict   # recording/meta.json; wirft OSError/ValueError

class Project:
    def __init__(self, bag_path: str, cache_root=DEFAULT_CACHE_ROOT): ...
    dir: str                       # cache/<bag_name>-<md5(abspath)[:8]>
    @classmethod
    def from_dir(cls, dir_path) -> "Project"     # ohne Bagpfad (zusammengeführt, Export)
    @staticmethod
    def list_projects(cache_root=DEFAULT_CACHE_ROOT) -> list   # Kennzahlen, neueste zuerst
    LAYERS: dict                   # Farbebene -> Unterordner (s. core/meander.py, Farbebenen)
    def recording_dir(self); def colors_dir(self); def pano_dir(self, width)
    def layer_dir(self, key); def has_layer(self, key) -> bool; def meander_work_dir(self)
    def gps_json(self); def extrinsic_json(self); def settings_json(self)
    def has_recording(self) -> bool; def has_colors(self) -> bool   # = has_layer("onboard")
    def load_settings(self) -> dict; def save_settings(self, d: dict)
    def load_extrinsic(self) -> np.ndarray | None; def save_extrinsic(self, T)
    def exploration_json(self); def has_exploration(self) -> bool
    def load_exploration(self) -> dict | None   # None auch bei beschädigter Datei
    def save_exploration(self, d: dict)
```
`colors_dir()` ist eine Hülle um `layer_dir("onboard")`. Cache-Ordner ohne Hash im
Namen (aus sehr alten Ständen) werden nicht übernommen: das Projekt beginnt dann neu,
der alte Ordner bleibt liegen.

## core/gemeinsam.py, core/kalibrierung.py, core/ebenen.py

Kleinhelfer, die mehrere Module brauchen, stehen je einmal hier.

```python
# core/gemeinsam.py — nur Standardbibliothek, importiert nichts aus core
GRAU_EBENE = 107                   # Grau für ungefärbte Punkte in einer Farbebene
GRAU_ANZEIGE = 90                  # … in der 3D-Ansicht und im Export
def write_json_atomic(path, obj, indent=2)     # über .tmp und os.replace
def pruefe_abbruch(cancel)         # Event, Callable oder None; wirft RuntimeError("Abgebrochen")
def melde(progress, f, m)          # Fortschritt, sofern es einen Empfänger gibt
def kamera_modell(cams) -> str     # Kameramodell aus npz-/dict-Eintrag
def de(x, n=1) -> str              # Dezimalkomma
def fmt_int(n) -> str              # Tausenderpunkte

# core/kalibrierung.py
REPO_WURZEL; CALIB_CANDIDATES = (calib/calib_result_new2.json,)
def default_calib() -> str         # erster vorhandener Kandidat, sonst RuntimeError

# core/ebenen.py — Farbebenen im Projektformat
THERMAL = ("meander_thermal", "meander_thermal_splat")   # Ebenen mit Temperatur
def lade_farbdateien(colors_dir, n_points, …)            # colors.bin/valid.bin gegen n prüfen
def speichern(out_dir, rgb, maske, meta, temperatur=None)
def laden(out_dir, n_points) -> (rgb, maske) | None
def lade_temperatur(out_dir, n_points) -> np.ndarray | None
def meta_lesen(ordner) -> dict | None; def passt(ordner, **soll) -> bool
    # meta_lesen: None auch, wenn meta.json kein JSON-Objekt ist; passt dann False
```

## core/installation.py

Welche nachrüstbaren Teile da sind, nur über Dateien und Pfade (kein Interpreter
wird gestartet, rund 1 ms). `TEILE` = {Schlüssel: Name in der Oberfläche}.

```python
VARIABLE = "SUPER360_TEILE"   # "alle", "keine" oder "ros,splat": legt das Ergebnis fest
def erkennen() -> dict         # {"ros", "maeander", "colmap", "splat": bool}
# ros:          ros_setups() alle da (/opt/ros/<humble|jazzy>, ws_livox, fastlio2_ws, je
#               install/setup.bash; Distribution und Workspaces aus core.ros_umgebung)
# maeander:     colorize_pipeline/ in einem von meander.PIPELINE_CANDIDATES
# colmap:       Pipeline da und ein Interpreter aus colorize_pipeline.sfm._KANDIDATEN
#               mit pycolmap (eigener: find_spec, sonst <prefix>/lib/python3*/*-packages)
# splat:        ein Interpreter aus splat.PYTHON_KANDIDATEN mit torch und gsplat
```

Ob ein Interpreter wirklich rechnet, prüfen erst „GPU und Interpreter prüfen“
(`splat.find_splat_python`) und die Pipeline (`meander.find_colmap_python`).
exiftool ist kein Teil: die Pipeline liest die Geotags ohne ihn mit Pillow. Die
Prüfwerkzeuge unter `scripts/umbau/` setzen `SUPER360_TEILE=alle`
(`basis.wurzel_setzen`), `teile_probe.py` fährt die Freigabe je Teil am echten Fenster.

## Teststrategie

Die Module haben einen `if __name__ == "__main__":`-Selbsttest (synthetisch oder
gegen seg0) und legen Beweis-PNGs/Ausgaben unter `/tmp/super360_modtests/<modul>/` ab.
Ohne Selbsttest: `core.ebenen`, `core.kalibrierung`, `core.rviz_player`, `ui.jobs`,
`ui.main_window` und die Mixins unter `ui/fenster/` (die prüfen Schnappschuss und
Ablauf-Proben, s. u.).

Die GPS-Module prüfen ohne Netz und ohne Bag, damit sie in jeder Prüfkette laufen:
`core.luftbild` (synthetische Flugbahn mit bekannter Drehung: drei RTK-Fixe unter 300
ungenauen, falscher „RTK-Fix“, Bezug je Fix, Bodenebene, Bildecken, Bild aus dem
Cache, außerhalb NRW), `core.karte` (künstliche Gebäude: bekannte Lage wird
gefunden, eine einzelne lange Wand abgelehnt), `core.sapos` (Zugangsdatei 0600,
Sitelog, Hatanaka-Rundreise), `core.ppk` (.pos, Konfiguration, Zuordnung über die
Wochenzeit, Prüfung an der Bahn), `ui.sapos_dialog`; `core.bag_reader` prüft
zusätzlich den UBX-Parser. Was am echten Bag 2026-12-14 gemessen wurde, steht in den
Abschnitten der Module.

Gestartet wird immer als Modul aus der Repo-Wurzel, nie als Datei (die Importe sind
absolut):

```
python3 -m core.meander
QT_QPA_PLATFORM=offscreen python3 -m ui.menubar
xvfb-run -a python3 -m ui.cloud_view
xvfb-run -a python3 scripts/test_cloud_view_steuerung.py
```

UI-Selbsttests: `QT_QPA_PLATFORM=offscreen` wenn möglich (VTK braucht evtl. :0 oder
xvfb — dann Fenster sofort wieder schließen). Tests laufen nie gegen den echten
Cache: `SUPER360_CACHE_ROOT` auf eine frische Kopie setzen.

**Prüfwerkzeuge `scripts/umbau/`** halten fest, dass ein Umbau das Verhalten nicht
ändert, gemessen gegen einen Vorher-Stand (`scripts/umbau/vorher/`):

- `basis.py` — gemeinsame Grundlage (Repo-Wurzel, frische Projektkopie, Fenster bauen).
- `numerik_probe.py` mit `proben_colorizer.py`, `proben_geometrie.py`,
  `proben_maeander.py`, `proben_splat.py` — feste Eingaben, Ausgaben als SHA-256 gegen
  den Vorher-Stand (Numerik in `core/` bleibt bitgleich). Die Vergleichswerte
  `vorher/numerik_*.npz` (16 MB) liegen nicht mehr im Repo; für einen Vergleich holt
  `git checkout fehlerwelle -- scripts/umbau/vorher` sie aus dem Tag zurück.
- `ablauf_probe.py` mit `ablaeufe_projekt.py`, `ablaeufe_maeander.py` — fährt die
  Handler des Hauptfensters mit ersetzten Blattfunktionen und vergleicht Aufruffolge,
  Fortschritt, Protokoll und meta-dicts; gewollte Abweichungen über `--erwartet`.
- `schnappschuss.py` — Widget-Baum, Freigaben, Menüs und Einstellungen des echten
  Fensters; `soll_gui.json` ist der Soll-Stand der Bedienoberfläche.
- `zerlege.py`, `vergleiche_methoden.py`, `aufteilung.json` — Zerlegung von
  `ui/main_window.py` in die Mixins, Methode für Methode AST-gleich.
- `pruefe_alles.sh` — Sammelprüfung in Stufen: kompilieren, pyflakes, import, namen
  (kein Name in zwei Mixins), threadregel (kein Job fasst `self` an), selbsttests
  (`python3 -m core.<modul>`), gpu, ui, ui-zeit, autotest, echtcache. Kinder laufen
  mit `OMP_NUM_THREADS=8` und `OMP_WAIT_POLICY=PASSIVE`; sonst belegt die
  Open3D-Poisson im Selbsttest von `core.mesh` unter Fremdlast alle Kerne und läuft
  ins Zeitlimit.
