"""Rosbag-Lesezugriff (rosbags-basiert, kein ROS-Sourcing noetig).

Liest ROS2-Bags (sqlite3) mit rosbags.highlevel.AnyReader. Der Nicht-Standard-Typ
mavros_msgs/GPSRAW wird aus der .msg-Definition der installierten ROS-Distribution
registriert (core.ros_umgebung), ohne mavros_msgs aus einer eingebauten Kurzfassung.
Nur lesen, nie schreiben. Qt-frei.
"""

from __future__ import annotations

import struct
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from rosbags.highlevel import AnyReader
from rosbags.typesys import Stores, get_types_from_msg, get_typestore

from core.ros_umgebung import msg_pfad

GPSRAW_MSG_PATH = msg_pfad("mavros_msgs", "GPSRAW")
GPSRAW_TYPENAME = "mavros_msgs/msg/GPSRAW"
# Fehlt mavros_msgs (ROS nicht installiert oder ohne das Paket), traegt diese
# Kurzfassung die Bags trotzdem: dieselben Felder in derselben Reihenfolge wie
# GPSRAW.msg aus mavros_msgs 2.x (Humble und Jazzy), ohne Konstanten und
# Kommentare. Fuer CDR zaehlen nur Typ und Reihenfolge der Felder.
GPSRAW_ERSATZ = """
std_msgs/Header header
uint8 fix_type
int32 lat
int32 lon
int32 alt
uint16 eph
uint16 epv
uint16 vel
uint16 cog
uint8 satellites_visible
int32 alt_ellipsoid
uint32 h_acc
uint32 v_acc
uint32 vel_acc
int32 hdg_acc
uint16 yaw
uint8 dgps_numch
uint32 dgps_age
"""

_CAMERA_TYPES = ("sensor_msgs/msg/CompressedImage",)
_LIDAR_TYPES = ("livox_ros_driver2/msg/CustomMsg", "sensor_msgs/msg/PointCloud2")
_NAVSATFIX_TYPE = "sensor_msgs/msg/NavSatFix"
_IMU_TYPE = "sensor_msgs/msg/Imu"
_UBX_TYPE = "std_msgs/msg/UInt8MultiArray"

_GPS_MERGE_MAX_DT = 0.3  # s: NavSatFix <-> GPSRAW bzw. NAV-PVT Zuordnung

# u-blox-Empfaenger (F9P) mit eigenem Treiber: neben dem NavSatFix-Topic
# ``<ns>/fix`` liegt der rohe UBX-Strom ``<ns>/ubx``. Nur er sagt, ob eine
# RTK-Loesung stand (NAV-PVT carrSoln) und wie genau sie war (hAcc), deshalb
# wird ein solcher Empfaenger dem Fix des Flugreglers vorgezogen.
#: u-blox fixType -> fix_type wie GPSRAW/MAVLink (GPS_FIX_TYPE)
_UBX_FIX_TYPE = {0: 1, 1: 1, 2: 2, 3: 3, 4: 3, 5: 1}

# Lotrechte aus dem Bag-Anfang. Ein Beschleunigungsmesser misst im Stand UND im
# Schwebeflug die Gegenkraft zur Schwerkraft, der Vektor zeigt also nach oben —
# nur waehrend echter Drehungen taugt er nicht. Rotorvibration mittelt sich raus,
# deshalb wird nicht auf Stille gefiltert, sondern nur auf grobe Drehbewegung.
_UP_GYRO_QUIET = 0.10   # rad/s, echter Stand am Anfang: wenn lang genug, gewinnt er
_UP_GYRO_MAX = 0.50     # rad/s, darueber dreht die Drohne wirklich
_UP_MIN_S = 0.30        # s brauchbare Samples, sonst keine Aussage
_UP_MAX_S = 3.00        # s Auswertefenster ab Bag-Anfang
_UP_MAX_SPREAD_DEG = 10.0  # Streuung der Richtungen, darueber unbrauchbar


@dataclass
class BagInfo:
    path: str
    start: float
    end: float
    duration: float
    topics: dict[str, tuple[str, int]]  # name -> (typ, anzahl)
    camera_topic: str | None
    lidar_topic: str | None
    gps_fix_topic: str | None
    gps_raw_topic: str | None
    imu_topic: str | None = None
    #: roher UBX-Strom des u-blox-Empfaengers neben gps_fix_topic, sonst None
    gps_ubx_topic: str | None = None


@dataclass
class GpsFix:
    """NavSatFix + zeitlich naechster GPSRAW (|dt| <= 0.3 s) gemerged.

    Sentinel-Werte werden ROH durchgereicht (cov 4294967.295 m = UINT32_MAX mm,
    eph/epv 9999); die Bewertung uebernimmt georef.assess().

    Kommt der Fix von einem u-blox-Empfaenger mit UBX-Strom (BagInfo.gps_ubx_topic),
    stammen fix_type, eph_cm, epv_cm und satellites aus dessen NAV-PVT:
    fix_type 5/6 = RTK Float/Fixed (carrSoln), 4 = mit Korrekturdaten (diffSoln),
    eph_cm/epv_cm = hAcc/vAcc in cm, also echte Genauigkeit statt HDOP.
    """

    stamp: float
    lat: float
    lon: float
    alt: float
    status: int
    service: int
    cov_east_m: float
    cov_north_m: float
    cov_up_m: float
    cov_type: int
    fix_type: int | None = None
    eph_cm: int | None = None
    epv_cm: int | None = None
    satellites: int | None = None  # None wenn GPSRAW fehlt
    itow_ms: int | None = None     # GPS-Wochenzeit der NAV-PVT (nur u-blox), fuer PPK


@dataclass
class ImuUp:
    """Lotrechte im Sensorsystem, gemessen am Bag-Anfang.

    ``up_body`` ist der Einheitsvektor, der im Sensorsystem nach OBEN zeigt,
    ``tilt_deg`` sein Winkel gegen die Sensor-z-Achse und damit die Schraeglage
    des Einbaus. Einheiten sind egal, nur die Richtung zaehlt (der Livox meldet
    die Beschleunigung in g, nicht in m/s^2). ``spread_deg`` ist die Streuung
    der Einzelrichtungen und damit das Guetemass der Messung.
    """

    up_body: np.ndarray  # (3,) Einheitsvektor
    tilt_deg: float
    window_s: float  # Zeitspanne der verwendeten Samples
    n_samples: int
    spread_deg: float  # mittlere Winkelabweichung der Samples
    t_end: float  # Ende des Fensters (Bag-Zeit, s)


def baue_typestore(zusatz=()):
    """ROS2-Humble-Typestore plus Nicht-Standard-Typen aus .msg-Dateien.

    ``zusatz`` ist eine Folge von ``(msg_pfad, typname, ersatz)``; ``msg_pfad``
    darf None sein (kein ROS installiert). Liegt die .msg-Datei vor, wird ihre Definition registriert, sonst die Kurzfassung
    ``ersatz``. Laesst sich die Datei nicht verarbeiten, springt ebenfalls
    ``ersatz`` ein. Ist ``ersatz`` None, fehlt der Typ ohne Datei, und eine
    beschaedigte Datei wirft.
    """
    store = get_typestore(Stores.ROS2_HUMBLE)
    for datei, typname, ersatz in zusatz:
        pfad = Path(datei) if datei else None
        text = pfad.read_text() if pfad is not None and pfad.is_file() else ersatz
        if text is None:
            continue
        try:
            store.register(get_types_from_msg(text, typname))
        except Exception:  # noqa: BLE001 — beschaedigte .msg: Kurzfassung genuegt
            if ersatz is None:
                raise
            store.register(get_types_from_msg(ersatz, typname))
    return store


def parse_nav_pvt(daten: bytes, enden: np.ndarray | None = None,
                  zeiten: np.ndarray | None = None) -> list[dict]:
    """UBX-NAV-PVT-Meldungen (Klasse 0x01, Id 0x07) aus einem Bytestrom.

    ``enden``/``zeiten``: kumulierte Endoffsets und Bag-Zeiten der Nachrichten,
    aus denen ``daten`` zusammengesetzt ist; eine Meldung bekommt die Zeit der
    Nachricht, in der sie endet (Meldungen duerfen ueber Nachrichtengrenzen
    reichen). Ohne sie ist t = None. Meldungen mit falscher Pruefsumme fallen weg.
    """
    out: list[dict] = []
    n = len(daten)
    i = daten.find(b"\xb5\x62")
    while 0 <= i <= n - 8:
        laenge = int.from_bytes(daten[i + 4:i + 6], "little")
        ende = i + 8 + laenge
        if ende > n:
            break
        ck_a = ck_b = 0
        for b in daten[i + 2:i + 6 + laenge]:
            ck_a = (ck_a + b) & 0xFF
            ck_b = (ck_b + ck_a) & 0xFF
        if ck_a != daten[ende - 2] or ck_b != daten[ende - 1]:
            i = daten.find(b"\xb5\x62", i + 1)
            continue
        if daten[i + 2] == 0x01 and daten[i + 3] == 0x07 and laenge >= 92:
            p = daten[i + 6:i + 6 + laenge]
            itow, = struct.unpack_from("<I", p, 0)
            lon, lat, h, _hmsl, h_acc, v_acc = struct.unpack_from("<iiiiII", p, 24)
            flags = p[21]
            t = None
            if enden is not None and zeiten is not None and len(enden):
                k = min(int(np.searchsorted(enden, ende, side="left")), len(enden) - 1)
                t = float(zeiten[k])
            out.append({"t": t, "itow_ms": int(itow), "fix_type": int(p[20]),
                        "fix_ok": bool(flags & 0x01), "diff": bool(flags & 0x02),
                        "carr": int((flags >> 6) & 0x03), "num_sv": int(p[23]),
                        "lat": lat * 1e-7, "lon": lon * 1e-7, "h_m": h / 1000.0,
                        "h_acc_m": h_acc / 1000.0, "v_acc_m": v_acc / 1000.0})
        i = daten.find(b"\xb5\x62", ende)
    return out


def _pvt_in_fix(fix: "GpsFix", pvt: dict) -> None:
    """fix_type, eph_cm, epv_cm und satellites eines Fixes aus seiner NAV-PVT."""
    if not pvt["fix_ok"]:
        ft = 1
    elif pvt["carr"] == 2:
        ft = 6
    elif pvt["carr"] == 1:
        ft = 5
    else:
        ft = _UBX_FIX_TYPE.get(pvt["fix_type"], 1)
        if ft == 3 and pvt["diff"]:
            ft = 4
    fix.fix_type = ft
    fix.eph_cm = int(min(round(pvt["h_acc_m"] * 100.0), 65534))
    fix.epv_cm = int(min(round(pvt["v_acc_m"] * 100.0), 65534))
    fix.satellites = int(pvt["num_sv"])
    fix.itow_ms = int(pvt["itow_ms"])


class BagReader:
    """Lesezugriff auf ein ROS2-Bag: Info, Kamera-Frames (JPEG/BGR), GPS-Fixe."""

    def __init__(self, bag_path: str):
        self.bag_path = str(bag_path)
        p = Path(self.bag_path)
        if not p.exists():
            raise FileNotFoundError(f"Bag nicht gefunden: {self.bag_path}")
        if p.is_dir():
            self._validate_bag_dir(p)
        self._typestore = baue_typestore(
            [(GPSRAW_MSG_PATH, GPSRAW_TYPENAME, GPSRAW_ERSATZ)])
        try:
            self._reader = AnyReader([p], default_typestore=self._typestore)
            self._reader.open()
        except Exception as exc:
            raise RuntimeError(f"Bag konnte nicht geoeffnet werden: {exc}") from exc

        self._info: BagInfo | None = None
        # Kamera-Index (lazy): Header-Stamps sortiert + zugehoerige Log-Zeitstempel (ns)
        self._cam_conn = None
        self._cam_stamps: np.ndarray | None = None
        self._cam_log_ns: np.ndarray | None = None
        # Dekodierte Frames: LRU auf Instanzebene (OrderedDict) statt
        # functools.lru_cache ueber die gebundene Methode — letzteres haelt
        # self in einem Referenzzyklus fest (Reader + ~440 MB Cache wuerden
        # erst von der zyklischen GC freigegeben). close() leert den Cache.
        self._frame_cache: OrderedDict[int, np.ndarray] = OrderedDict()
        self._frame_cache_size = 32

    @staticmethod
    def _validate_bag_dir(p: Path) -> None:
        """Klare deutsche Diagnose, bevor rosbags den Ordner als ROS1-Datei anfasst.

        Ein ROS2-Bag-Ordner braucht metadata.yaml. Ohne sie versucht AnyReader
        den ORDNER als ROS1-.bag-Datei zu öffnen und scheitert mit dem
        nichtssagenden 'Is a directory'.
        """
        if (p / "metadata.yaml").is_file():
            return
        db3 = sorted(p.glob("*.db3"))
        if db3:
            msg = (f"'{p.name}' ist ein unvollständiges ROS2-Bag: {len(db3)} "
                   ".db3-Datei(en), aber keine metadata.yaml — die Aufnahme "
                   "wurde vermutlich nicht sauber beendet (korrupt).")
            recovered = sorted(x.name for x in p.parent.glob(p.name + "_*")
                               if (x / "metadata.yaml").is_file())
            if recovered:
                msg += ("\nWiederhergestellte Varianten gefunden — bitte eine "
                        "davon öffnen: " + ", ".join(recovered))
            raise RuntimeError(msg)
        sub_bags = sorted(x.name for x in p.iterdir()
                          if x.is_dir() and (x / "metadata.yaml").is_file())
        if sub_bags:
            shown = ", ".join(sub_bags[:6]) + (" …" if len(sub_bags) > 6 else "")
            raise RuntimeError(
                f"'{p.name}' ist selbst kein Bag, enthält aber Bag-Ordner — "
                f"bitte einen davon öffnen: {shown}")
        raise RuntimeError(
            f"'{p.name}' ist kein ROS2-Bag (weder metadata.yaml noch "
            ".db3-Dateien gefunden).")

    # ------------------------------------------------------------------ info

    def info(self) -> BagInfo:
        if self._info is not None:
            return self._info
        topics: dict[str, tuple[str, int]] = {}
        for conn in self._reader.connections:
            typ, count = conn.msgtype, conn.msgcount
            if conn.topic in topics:
                typ, count = topics[conn.topic][0], topics[conn.topic][1] + count
            topics[conn.topic] = (typ, count)

        def pick(candidates: list[str], prefer_substr: str | None = None) -> str | None:
            if not candidates:
                return None
            if prefer_substr is not None:
                preferred = [t for t in candidates if prefer_substr in t]
                if preferred:
                    candidates = preferred
            return max(candidates, key=lambda t: topics[t][1])

        cam = pick([t for t, (typ, n) in topics.items() if typ in _CAMERA_TYPES and n > 0])
        lidar = pick([t for t, (typ, n) in topics.items() if typ in _LIDAR_TYPES and n > 0])
        navsat = [t for t, (typ, n) in topics.items() if typ == _NAVSATFIX_TYPE and n > 0]
        gps_ubx = None
        for t in sorted(navsat):
            ubx = t.rsplit("/", 1)[0] + "/ubx"
            if t.endswith("/fix") and topics.get(ubx, ("", 0))[0] == _UBX_TYPE \
                    and topics[ubx][1] > 0:
                gps_ubx = ubx
                break
        if gps_ubx is not None:
            gps_fix = gps_ubx.rsplit("/", 1)[0] + "/fix"
            gps_raw = None       # GPSRAW gehoert zum Empfaenger des Flugreglers
        else:
            gps_fix = pick(navsat, prefer_substr="raw/fix")
            gps_raw = pick([t for t, (typ, n) in topics.items()
                            if typ == GPSRAW_TYPENAME and n > 0])
        imu = pick([t for t, (typ, n) in topics.items() if typ == _IMU_TYPE and n > 0],
                   prefer_substr="livox")

        start = self._reader.start_time * 1e-9
        end = self._reader.end_time * 1e-9
        self._info = BagInfo(
            path=self.bag_path,
            start=start,
            end=end,
            duration=end - start,
            topics=topics,
            camera_topic=cam,
            lidar_topic=lidar,
            gps_fix_topic=gps_fix,
            gps_raw_topic=gps_raw,
            imu_topic=imu,
            gps_ubx_topic=gps_ubx,
        )
        return self._info

    # ---------------------------------------------------------------- camera

    def _ensure_camera_index(self) -> None:
        if self._cam_stamps is not None:
            return
        info = self.info()
        if info.camera_topic is None:
            raise RuntimeError("Kein Kamera-Topic (CompressedImage) im Bag gefunden.")
        conns = [c for c in self._reader.connections if c.topic == info.camera_topic]
        self._cam_conn = conns
        stamps: list[float] = []
        log_ns: list[int] = []
        for conn, timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            stamps.append(msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9)
            log_ns.append(timestamp)
        order = np.argsort(np.asarray(stamps), kind="stable")
        self._cam_stamps = np.asarray(stamps, dtype=np.float64)[order]
        self._cam_log_ns = np.asarray(log_ns, dtype=np.int64)[order]

    def camera_stamps(self) -> np.ndarray:
        """Header-Stamps aller Kamera-Frames, float64 (F,), sortiert."""
        self._ensure_camera_index()
        assert self._cam_stamps is not None
        return self._cam_stamps

    def _fetch_camera_raw(self, idx: int):
        self._ensure_camera_index()
        assert self._cam_log_ns is not None
        n = len(self._cam_log_ns)
        if not 0 <= idx < n:
            raise IndexError(f"Kamera-Frame {idx} ausserhalb des Bereichs 0..{n - 1}.")
        target = int(self._cam_log_ns[idx])
        for conn, timestamp, rawdata in self._reader.messages(
            connections=self._cam_conn, start=target, stop=target + 1
        ):
            if timestamp == target:
                return self._reader.deserialize(rawdata, conn.msgtype)
        raise RuntimeError(f"Kamera-Frame {idx} konnte nicht aus dem Bag gelesen werden.")

    def read_camera_jpeg(self, idx: int) -> bytes:
        """Rohe JPEG-Bytes des Frames idx."""
        return bytes(self._fetch_camera_raw(idx).data.tobytes())

    def _read_camera_uncached(self, idx: int) -> np.ndarray:
        msg = self._fetch_camera_raw(idx)
        buf = np.frombuffer(msg.data, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"JPEG-Dekodierung fehlgeschlagen (Frame {idx}).")
        return img

    def read_camera(self, idx: int) -> np.ndarray:
        """Dekodiertes BGR-Bild (H,W,3) uint8; LRU-Cache 32 Frames (nicht mutieren!)."""
        idx = int(idx)
        cache = self._frame_cache
        img = cache.get(idx)
        if img is not None:
            cache.move_to_end(idx)
            return img
        img = self._read_camera_uncached(idx)
        cache[idx] = img
        while len(cache) > self._frame_cache_size:
            cache.popitem(last=False)
        return img

    # ------------------------------------------------------------------- imu

    def read_imu_accel(self, t_from: float | None = None,
                       t_to: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Header-Stempel (N,) und Beschleunigung (N,3) des IMU-Topics.

        Optional auf [t_from, t_to] begrenzt (Header-Zeit, dieselbe Uhr wie die
        Scan-Stempel der Aufzeichnung). Ohne IMU-Topic zwei leere Arrays.
        """
        info = self.info()
        leer = (np.empty(0, dtype=np.float64), np.empty((0, 3), dtype=np.float64))
        if info.imu_topic is None:
            return leer
        conns = [c for c in self._reader.connections if c.topic == info.imu_topic]
        if not conns:
            return leer
        stamps: list[float] = []
        accel: list[tuple[float, float, float]] = []
        for conn, timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            hdr = getattr(msg, "header", None)
            t = (hdr.stamp.sec + hdr.stamp.nanosec * 1e-9) if hdr is not None else timestamp * 1e-9
            if (t_from is not None and t < t_from) or (t_to is not None and t > t_to):
                continue
            a = msg.linear_acceleration
            stamps.append(t)
            accel.append((a.x, a.y, a.z))
        if not stamps:
            return leer
        return np.asarray(stamps, dtype=np.float64), np.asarray(accel, dtype=np.float64)

    def read_imu_up(self, max_window_s: float = _UP_MAX_S) -> "ImuUp | None":
        """Lotrechte im Sensorsystem aus dem Anfang des Bags.

        Gemittelt werden die Richtungen der Beschleunigungsvektoren der ersten
        ``max_window_s``, ohne die Samples mit einer Drehrate ueber
        _UP_GYRO_MAX — waehrend einer Drehung misst der Sensor nicht mehr nur
        die Schwerkraft. Vibration der laufenden Rotoren stoert nicht, sie
        mittelt sich heraus.

        Liefert None, wenn es kein IMU-Topic gibt, zu wenig brauchbare Samples
        zusammenkommen oder die Richtungen zu stark streuen (dann war die
        Drohne von Anfang an in Bewegung und die Einbaulage ist aus diesem Bag
        nicht bestimmbar).
        """
        info = self.info()
        if info.imu_topic is None:
            return None
        conns = [c for c in self._reader.connections if c.topic == info.imu_topic]
        if not conns:
            return None

        dirs: list[np.ndarray] = []
        times: list[float] = []
        gyros: list[float] = []
        t0: float | None = None
        for conn, timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            # Header-Stempel, damit t_end in derselben Uhr liegt wie die
            # Scan-Stempel der Aufzeichnung; Log-Zeit nur als Rueckfall.
            hdr = getattr(msg, "header", None)
            t = (hdr.stamp.sec + hdr.stamp.nanosec * 1e-9) if hdr is not None else timestamp * 1e-9
            if t0 is None:
                t0 = t
            if t - t0 > max_window_s:
                break
            w = msg.angular_velocity
            if float(np.sqrt(w.x * w.x + w.y * w.y + w.z * w.z)) > _UP_GYRO_MAX:
                continue  # dreht gerade: dieses Sample nicht verwenden
            a = msg.linear_acceleration
            v = np.array([a.x, a.y, a.z], dtype=np.float64)
            n = float(np.linalg.norm(v))
            if n < 1e-9:
                continue
            dirs.append(v / n)
            times.append(t)
            gyros.append(float(np.sqrt(w.x * w.x + w.y * w.y + w.z * w.z)))

        if len(dirs) < 2 or (times[-1] - times[0]) < _UP_MIN_S:
            return None
        arr = np.asarray(dirs)
        ts = np.asarray(times)
        # Steht die Drohne am Anfang wirklich still, ist genau dieser Abschnitt
        # die beste Messung — er endet beim ersten Sample daraus. Nur der
        # ZUSAMMENHAENGENDE Anfang zaehlt: wer bloss nach Drehrate filtert, nimmt
        # auch ruhige Momente aus dem Flug mit, in denen der Sensor beschleunigt
        # und der Vektor eben nicht mehr die Lotrechte ist. Reicht der Anfang
        # nicht (Rotoren liefen beim Aufnahmestart schon), bleibt es beim ganzen
        # Fenster: im Schwebeflug zeigt der Vektor im Mittel weiter nach oben.
        quiet = np.asarray(gyros) < _UP_GYRO_QUIET
        n_prefix = int(np.argmin(quiet)) if not quiet.all() else len(quiet)
        if n_prefix >= 2 and (ts[n_prefix - 1] - ts[0]) >= _UP_MIN_S:
            arr = arr[:n_prefix]
            ts = ts[:n_prefix]
        mean = arr.mean(axis=0)
        norm = float(np.linalg.norm(mean))
        if norm < 1e-9:
            return None
        up = mean / norm
        spread = float(np.degrees(np.arccos(np.clip(arr @ up, -1.0, 1.0))).mean())
        if spread > _UP_MAX_SPREAD_DEG:
            return None
        return ImuUp(
            up_body=up,
            tilt_deg=float(np.degrees(np.arccos(float(np.clip(up[2], -1.0, 1.0))))),
            window_s=float(ts[-1] - ts[0]),
            n_samples=int(len(arr)),
            spread_deg=spread,
            t_end=float(ts[-1]),
        )

    # ------------------------------------------------------------------- gps

    def read_ubx(self) -> tuple[bytes, np.ndarray, np.ndarray]:
        """Roher UBX-Strom: (Bytes, kumulierte Nachrichtenenden, Bag-Zeiten [s]).

        Leer ohne gps_ubx_topic. Die Bytes sind, was der Empfaenger schickte
        (u. a. RXM-RAWX/SFRBX fuer PPK), in Reihenfolge der Bag-Zeit.
        """
        info = self.info()
        if info.gps_ubx_topic is None:
            return b"", np.zeros(0, np.int64), np.zeros(0)
        conns = [c for c in self._reader.connections if c.topic == info.gps_ubx_topic]
        teile: list[bytes] = []
        enden: list[int] = []
        zeiten: list[float] = []
        n = 0
        for conn, timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            b = bytes(msg.data)
            teile.append(b)
            n += len(b)
            enden.append(n)
            zeiten.append(timestamp * 1e-9)
        return b"".join(teile), np.asarray(enden, np.int64), np.asarray(zeiten)

    def read_nav_pvt(self) -> list[dict]:
        """NAV-PVT-Meldungen aus dem UBX-Strom (leer ohne gps_ubx_topic).

        Je Meldung: t (Bag-Zeit des Abschlusses, s), itow_ms, fix_type (u-blox),
        fix_ok, diff, carr (0 keine, 1 Float, 2 Fixed), num_sv, lat, lon (Grad),
        h_m (ellipsoidisch), h_acc_m, v_acc_m.
        """
        daten, enden, zeiten = self.read_ubx()
        return parse_nav_pvt(daten, enden, zeiten) if daten else []

    def read_gps(self) -> list[GpsFix]:
        """Alle NavSatFix-Fixe, je mit zeitlich naechstem GPSRAW gemerged.

        Mit UBX-Strom (u-blox-Empfaenger) statt GPSRAW die NAV-PVT derselben
        Epoche, s. GpsFix.
        """
        info = self.info()
        if info.gps_fix_topic is None:
            return []
        if info.gps_ubx_topic is not None:
            return self._read_gps_ubx()

        raw_stamps: np.ndarray | None = None
        raw_msgs: list = []
        if info.gps_raw_topic is not None:
            conns = [c for c in self._reader.connections if c.topic == info.gps_raw_topic]
            stamps_list: list[float] = []
            for conn, _timestamp, rawdata in self._reader.messages(connections=conns):
                msg = self._reader.deserialize(rawdata, conn.msgtype)
                stamps_list.append(msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9)
                raw_msgs.append(msg)
            if raw_msgs:
                order = np.argsort(np.asarray(stamps_list), kind="stable")
                raw_msgs = [raw_msgs[i] for i in order]
                raw_stamps = np.asarray(stamps_list, dtype=np.float64)[order]

        fixes: list[GpsFix] = []
        conns = [c for c in self._reader.connections if c.topic == info.gps_fix_topic]
        for conn, _timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            cov = np.asarray(msg.position_covariance, dtype=np.float64)
            fix = GpsFix(
                stamp=stamp,
                lat=float(msg.latitude),
                lon=float(msg.longitude),
                alt=float(msg.altitude),
                status=int(msg.status.status),
                service=int(msg.status.service),
                cov_east_m=float(np.sqrt(max(cov[0], 0.0))),
                cov_north_m=float(np.sqrt(max(cov[4], 0.0))),
                cov_up_m=float(np.sqrt(max(cov[8], 0.0))),
                cov_type=int(msg.position_covariance_type),
            )
            if raw_stamps is not None and len(raw_msgs) > 0:
                j = int(np.searchsorted(raw_stamps, stamp))
                best, best_dt = None, _GPS_MERGE_MAX_DT
                for k in (j - 1, j):
                    if 0 <= k < len(raw_msgs):
                        dt = abs(raw_stamps[k] - stamp)
                        if dt <= best_dt:
                            best, best_dt = raw_msgs[k], dt
                if best is not None:
                    fix.fix_type = int(best.fix_type)
                    fix.eph_cm = int(best.eph)
                    fix.epv_cm = int(best.epv)
                    fix.satellites = int(best.satellites_visible)
            fixes.append(fix)
        fixes.sort(key=lambda f: f.stamp)
        return fixes

    def _read_gps_ubx(self) -> list[GpsFix]:
        """NavSatFix des u-blox-Empfaengers mit der NAV-PVT derselben Epoche.

        Zugeordnet wird ueber die Bag-Zeit (|dt| <= 0,3 s) und bestaetigt ueber
        Lat/Lon, die der Treiber unveraendert aus NAV-PVT uebernimmt; unter
        mehreren Kandidaten gewinnt der mit gleicher Position.
        """
        info = self.info()
        pvt = self.read_nav_pvt()
        t_pvt = np.asarray([p["t"] for p in pvt], dtype=np.float64)
        fixes: list[GpsFix] = []
        conns = [c for c in self._reader.connections if c.topic == info.gps_fix_topic]
        for conn, timestamp, rawdata in self._reader.messages(connections=conns):
            msg = self._reader.deserialize(rawdata, conn.msgtype)
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            cov = np.asarray(msg.position_covariance, dtype=np.float64)
            fix = GpsFix(
                stamp=stamp,
                lat=float(msg.latitude),
                lon=float(msg.longitude),
                alt=float(msg.altitude),
                status=int(msg.status.status),
                service=int(msg.status.service),
                cov_east_m=float(np.sqrt(max(cov[0], 0.0))),
                cov_north_m=float(np.sqrt(max(cov[4], 0.0))),
                cov_up_m=float(np.sqrt(max(cov[8], 0.0))),
                cov_type=int(msg.position_covariance_type),
            )
            if len(pvt):
                t = timestamp * 1e-9
                j = int(np.searchsorted(t_pvt, t))
                best, best_key = None, None
                for k in range(max(0, j - 3), min(len(pvt), j + 3)):
                    dt = abs(t_pvt[k] - t)
                    if dt > _GPS_MERGE_MAX_DT:
                        continue
                    gleich = (abs(pvt[k]["lat"] - fix.lat) < 5e-8
                              and abs(pvt[k]["lon"] - fix.lon) < 5e-8)
                    key = (not gleich, dt)
                    if best_key is None or key < best_key:
                        best, best_key = pvt[k], key
                if best is not None:
                    _pvt_in_fix(fix, best)
            fixes.append(fix)
        fixes.sort(key=lambda f: f.stamp)
        return fixes

    # --------------------------------------------------------------- cleanup

    def close(self) -> None:
        # Cache sofort freigeben (~440 MB bei vollem Cache), nicht erst per GC.
        self._frame_cache.clear()
        if self._reader is not None and self._reader.isopen:
            self._reader.close()

    def __enter__(self) -> "BagReader":
        return self

    def __exit__(self, *exc) -> None:
        self.close()



class ThreadLocalBag:
    """BagReader-Fassade mit einem echten Reader je Thread.

    rosbags öffnet sqlite3-Verbindungen ohne ``check_same_thread=False`` —
    ein Reader darf daher nur in seinem Erzeuger-Thread lesen. Worker- und
    Prefetch-Threads bekommen hier je einen eigenen BagReader (Aufbau des
    Kamera-Index dauert < 0,2 s).
    """

    def __init__(self, bag_path: str):
        self.bag_path = str(bag_path)
        self._local = threading.local()

    def _bag(self) -> BagReader:
        bag = getattr(self._local, "bag", None)
        if bag is None:
            bag = BagReader(self.bag_path)
            self._local.bag = bag
        return bag

    def info(self) -> BagInfo:
        return self._bag().info()

    def camera_stamps(self) -> np.ndarray:
        return self._bag().camera_stamps()

    def read_camera(self, idx: int) -> np.ndarray:
        return self._bag().read_camera(idx)

    def read_camera_jpeg(self, idx: int) -> bytes:
        return self._bag().read_camera_jpeg(idx)

    def read_gps(self):
        return self._bag().read_gps()

    def read_nav_pvt(self):
        return self._bag().read_nav_pvt()

    def read_ubx(self):
        return self._bag().read_ubx()


if __name__ == "__main__":
    import os
    import time

    BAG = "/home/lena/RosBagSuper_Gui/rosbag_2026-07-11_15-37-07_seg0"
    OUT = (
        "/tmp/super360_modtests/"
        "bag_reader"
    )
    os.makedirs(OUT, exist_ok=True)

    reader = BagReader(BAG)
    info = reader.info()
    print("BagInfo:")
    print(f"  path         = {info.path}")
    print(f"  start/end    = {info.start:.3f} / {info.end:.3f}  (dauer {info.duration:.2f} s)")
    for name, (typ, n) in sorted(info.topics.items()):
        print(f"  topic {name}: {typ} x{n}")
    print(f"  camera_topic = {info.camera_topic}")
    print(f"  lidar_topic  = {info.lidar_topic}")
    print(f"  gps_fix_topic= {info.gps_fix_topic}")
    print(f"  gps_raw_topic= {info.gps_raw_topic}")

    t0 = time.perf_counter()
    stamps = reader.camera_stamps()
    t_index = time.perf_counter() - t0
    print(f"camera frames = {len(stamps)} (index in {t_index:.2f} s), "
          f"span {stamps[-1] - stamps[0]:.2f} s, monoton={bool(np.all(np.diff(stamps) >= 0))}")
    assert len(stamps) == 944, f"erwartet 944 Frames, erhalten {len(stamps)}"

    for idx in (0, 943):
        t0 = time.perf_counter()
        img = reader.read_camera(idx)
        dt = time.perf_counter() - t0
        print(f"frame {idx}: shape={img.shape} dtype={img.dtype} decode={dt * 1e3:.1f} ms")
        assert img.shape == (1520, 3040, 3) and img.dtype == np.uint8

    t0 = time.perf_counter()
    _ = reader.read_camera(0)
    print(f"frame 0 (LRU-Cache): {1e3 * (time.perf_counter() - t0):.3f} ms")

    jpeg = reader.read_camera_jpeg(0)
    assert jpeg[:2] == b"\xff\xd8", "kein JPEG-Header"
    print(f"frame 0 jpeg bytes = {len(jpeg)}")

    cv2.imwrite(os.path.join(OUT, "frame_000000.png"), reader.read_camera(0))
    print(f"Beweis-PNG: {OUT}/frame_000000.png")

    fixes = reader.read_gps()
    print(f"gps fixes = {len(fixes)}")
    assert len(fixes) == 226, f"erwartet 226 Fixe, erhalten {len(fixes)}"
    assert all(f.fix_type == 0 for f in fixes), "fix_type != 0 gefunden"
    assert all(f.satellites == 0 for f in fixes), "satellites != 0 gefunden"
    assert all(f.eph_cm is not None for f in fixes), "GPSRAW-Merge fehlt"
    f0 = fixes[0]
    print(f"fix[0]: stamp={f0.stamp:.3f} lat={f0.lat} lon={f0.lon} status={f0.status} "
          f"fix_type={f0.fix_type} sats={f0.satellites} eph_cm={f0.eph_cm} "
          f"cov_e={f0.cov_east_m:.3f} m cov_u={f0.cov_up_m:.3f} m")
    sentinel = sum(1 for f in fixes if f.cov_east_m > 4.0e6)
    print(f"fixe mit Sentinel-Kovarianz (~4294967.295 m): {sentinel}/{len(fixes)}")
    print(f"fixe mit eph_cm==9999: {sum(1 for f in fixes if f.eph_cm == 9999)}/{len(fixes)}")

    up = reader.read_imu_up()
    assert up is not None, "read_imu_up() liefert nichts"
    assert abs(np.linalg.norm(up.up_body) - 1.0) < 1e-9, "up_body nicht normiert"
    assert 0.0 <= up.tilt_deg <= 180.0 and up.n_samples >= 2
    assert up.spread_deg <= _UP_MAX_SPREAD_DEG
    assert up.window_s >= _UP_MIN_S
    print(f"imu_up: Einbau {up.tilt_deg:.1f} Grad, up_body={np.round(up.up_body, 3)}, "
          f"Fenster {up.window_s:.2f} s, n={up.n_samples}, Streuung {up.spread_deg:.1f} Grad")
    assert up.tilt_deg < 10.0, (
        f"dieser Flug war flach montiert, gemessen {up.tilt_deg:.1f} Grad")

    reader.close()

    # Kurzfassung GPSRAW_ERSATZ: ohne mavros_msgs muss das Bag genauso lesbar
    # sein, und wo die echte .msg liegt, muss die Kurzfassung dieselben Bytes
    # gleich deuten (lauter verschiedene Werte, damit ein Versatz auffaellt).
    _msg_echt, GPSRAW_MSG_PATH = GPSRAW_MSG_PATH, None
    try:
        ohne = BagReader(BAG)
        fixes_ohne = ohne.read_gps()
        ohne.close()
    finally:
        GPSRAW_MSG_PATH = _msg_echt
    assert [(f.stamp, f.fix_type, f.eph_cm, f.epv_cm, f.satellites) for f in fixes_ohne] \
        == [(f.stamp, f.fix_type, f.eph_cm, f.epv_cm, f.satellites) for f in fixes], \
        "ohne mavros_msgs andere GPS-Fixe"
    print(f"ohne mavros_msgs: {len(fixes_ohne)} Fixe, gleich — OK")
    if GPSRAW_MSG_PATH and Path(GPSRAW_MSG_PATH).is_file():
        voll = baue_typestore([(GPSRAW_MSG_PATH, GPSRAW_TYPENAME, None)])
        kurz = baue_typestore([(None, GPSRAW_TYPENAME, GPSRAW_ERSATZ)])
        Typ, Hdr, Zeit = (voll.types[GPSRAW_TYPENAME], voll.types["std_msgs/msg/Header"],
                          voll.types["builtin_interfaces/msg/Time"])
        werte = dict(fix_type=3, lat=515700001, lon=70300002, alt=123456, eph=101,
                     epv=202, vel=303, cog=404, satellites_visible=17,
                     alt_ellipsoid=170000, h_acc=5005, v_acc=6006, vel_acc=7007,
                     hdg_acc=-8008, yaw=9009, dgps_numch=4, dgps_age=1234567)
        roh = voll.serialize_cdr(Typ(header=Hdr(stamp=Zeit(sec=7, nanosec=8),
                                                frame_id="gps"), **werte), GPSRAW_TYPENAME)
        m = kurz.deserialize_cdr(roh, GPSRAW_TYPENAME)
        assert {k: getattr(m, k) for k in werte} == werte and m.header.frame_id == "gps", \
            "GPSRAW_ERSATZ deutet die Bytes anders als GPSRAW.msg"
        print(f"GPSRAW_ERSATZ gleich {GPSRAW_MSG_PATH} — OK")
    else:
        print("GPSRAW.msg nicht installiert — Vergleich mit der Kurzfassung entfaellt")

    # UBX/NAV-PVT: Meldungen ueber Nachrichtengrenzen, Muell dazwischen,
    # eine mit kaputter Pruefsumme; Zuordnung der Fix-Art wie GPSRAW
    def _ubx(cls, mid, nutz):
        rumpf = bytes([cls, mid]) + len(nutz).to_bytes(2, "little") + nutz
        a = b = 0
        for x in rumpf:
            a = (a + x) & 0xFF
            b = (b + a) & 0xFF
        return b"\xb5\x62" + rumpf + bytes([a, b])

    def _pvt(itow, fix_type, flags, num_sv, lat, lon, h_acc_mm):
        p = bytearray(92)
        struct.pack_into("<I", p, 0, itow)
        p[20], p[21], p[23] = fix_type, flags, num_sv
        struct.pack_into("<iiiiII", p, 24, int(round(lon * 1e7)), int(round(lat * 1e7)),
                         96000, 50000, h_acc_mm, 2 * h_acc_mm)
        return _ubx(0x01, 0x07, bytes(p))

    strom = (b"\x00\xb5" + _pvt(1000, 3, 0x01 | 0x80, 24, 51.57, 7.02, 14)    # RTK fixed
             + _ubx(0x02, 0x15, bytes(40))                                    # RAWX, egal
             + _pvt(1200, 3, 0x01 | 0x40, 22, 51.57, 7.02, 120)               # RTK float
             + _pvt(1400, 3, 0x01 | 0x02, 12, 51.57, 7.02, 900)               # DGPS
             + _pvt(1600, 3, 0x01, 11, 51.57, 7.02, 2300)                     # 3D
             + _pvt(1800, 3, 0x00, 4, 51.57, 7.02, 50000))                    # fixOK fehlt
    kaputt = bytearray(_pvt(2000, 3, 0x01, 9, 51.0, 7.0, 1000))
    kaputt[-1] ^= 0xFF
    strom += bytes(kaputt)
    # Meldungsenden 102, 250, 350, 450, 550 (2 Byte Muell, PVT 100, RAWX 48);
    # die erste endet genau mit der dritten Nachricht, die zweite in der fuenften
    schnitte = [7, 60, 102, 151, 333, len(strom)]
    pvts = parse_nav_pvt(strom, np.asarray(schnitte), np.arange(len(schnitte)) + 100.0)
    assert [p["itow_ms"] for p in pvts] == [1000, 1200, 1400, 1600, 1800], pvts
    assert [p["t"] for p in pvts] == [102.0, 104.0, 105.0, 105.0, 105.0], \
        [p["t"] for p in pvts]
    arten = []
    for p in pvts:
        fx = GpsFix(stamp=0.0, lat=p["lat"], lon=p["lon"], alt=0.0, status=0, service=1,
                    cov_east_m=1.0, cov_north_m=1.0, cov_up_m=1.0, cov_type=2)
        _pvt_in_fix(fx, p)
        arten.append((fx.fix_type, fx.eph_cm, fx.satellites))
        assert fx.itow_ms == p["itow_ms"]
    assert arten == [(6, 1, 24), (5, 12, 22), (4, 90, 12), (3, 230, 11), (1, 5000, 4)], arten
    assert abs(pvts[0]["lat"] - 51.57) < 1e-7 and abs(pvts[0]["h_acc_m"] - 0.014) < 1e-9
    print("UBX NAV-PVT: 5 Meldungen ueber 6 Nachrichten, Fix-Arten RTK Fixed/Float, "
          "DGPS, 3D, ohne fixOK — OK")
    print("bag_reader SELFTEST OK")
