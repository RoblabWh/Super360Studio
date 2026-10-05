#!/usr/bin/env bash
# Richtet Super360 Studio auf Ubuntu 22.04 ein (ROS 2 Humble, Python 3.10) und
# holt auf Wunsch den neuen Stand aus git.
#
#   ./installieren.sh                 fragt nach Update und Bestandteilen
#   ./installieren.sh --ros --splat   ohne Auswahl, nur diese dazu
#   ./installieren.sh --alles --ja    alles, ohne Rückfrage
#
# Die App ist immer dabei (apt- und Python-Pakete), wählbar sind:
#   --ros       ROS 2 Humble, Livox-SDK2, livox_ros_driver2, FAST_LIO_ROS2
#               mit config/fastlio/whs_dense.yaml (Karte berechnen, RViz)
#   --colmap    Interpreter mit pycolmap unter ~/.venvs/colmap (Mäander ohne
#               fertiges COLMAP-Modell; braucht das Nachbarrepo PointCloudMerger)
#   --splat     Interpreter mit torch und gsplat unter ~/.venvs/splat, gebaut
#               für sm_86, sm_89 und sm_120 (NVIDIA-GPU, Treiber für CUDA 12.8)
#   --cloudcompare  CloudCompare aus apt (Wolke dort öffnen)
#   --starter   Eintrag „Super360 Studio“ im Anwendungsmenü
#   --alles     alle fünf
#   --ja        jede Rückfrage mit ja beantworten (Update, sudo, Branchwechsel)
#   --kein-update   nicht nach neuem Stand sehen
#
# Was schon da ist, wird erkannt und übersprungen; ein zweiter Aufruf rüstet
# nach. sudo ruft das Skript selbst auf, nur für fehlende apt-Pakete, und zeigt
# die Liste vorher. Nicht mit sudo starten: venvs und Workspaces gehören dem
# Benutzer. Am Ende läuft scripts/pruefe_installation.py.
set -euo pipefail

SKRIPT=$(readlink -f "$0")
REPO=$(dirname "$SKRIPT")
ARGUMENTE=("$@")

# Stände der Fremd-Repos wie auf dem Rechner, auf dem die Referenzkarten entstanden.
ROS_APT_SOURCE_VERSION=1.3.0
LIVOX_SDK2_REF=6a94015
LIVOX_DRIVER_REF=6b9356c
FASTLIO_REF=18418bc
ZWEIG_2404=Ubuntu-24.04

WS_LIVOX=$HOME/ws_livox
WS_FASTLIO=$HOME/fastlio2_ws
SDK_QUELLE=$HOME/Livox-SDK2
SDK_PREFIX=$SDK_QUELLE/install          # ohne sudo; /usr/local gilt auch, wenn schon da
FASTLIO_YAML=$WS_FASTLIO/install/fast_lio/share/fast_lio/config/whs_dense.yaml
COLMAP_VENV=$HOME/.venvs/colmap
SPLAT_VENV=$HOME/.venvs/splat
SPLAT_CUDA=$SPLAT_VENV/cuda
SPLAT_ARCHS="8.6;8.9;12.0"              # RTX 3060 Ti, RTX 4090 Laptop, RTX 50xx
CUDA_REDIST=12.8.1
STARTER=$HOME/.local/share/applications/super360studio.desktop
STARTER_ICON=$HOME/.local/share/icons/hicolor/512x512/apps/super360studio.png

APP_APT=(git python3-pip python3-pyqt5 python3-pyqt5.qtopengl python3-pyqt5.qtsvg
         python3-vtk9 libgomp1 libusb-1.0-0)
# ros-base bringt rosbag2 mit sqlite3-Speicher; rviz2 für die Wiedergabe,
# mavros-msgs für GPSRAW/State. Der Rest sind die Bauabhängigkeiten von
# livox_ros_driver2 und FAST_LIO_ROS2.
ROS_APT=(ros-humble-ros-base ros-humble-rviz2 ros-humble-mavros-msgs
         ros-humble-pcl-ros ros-humble-pcl-conversions ros-humble-rclcpp-components
         ros-humble-std-srvs ros-humble-visualization-msgs ros-humble-common-interfaces
         ros-humble-rosidl-default-generators ros-humble-ament-cmake-auto
         python3-colcon-common-extensions build-essential cmake git pkg-config
         libpcl-dev libeigen3-dev libapr1-dev libpython3-dev)
COLMAP_APT=(python3.10-venv libimage-exiftool-perl)
SPLAT_APT=(python3.10-venv python3-dev build-essential)
CLOUDCOMPARE_APT=(cloudcompare)

JA=0
UPDATE=1
declare -A WAHL=([ros]=0 [colmap]=0 [splat]=0 [cloudcompare]=0 [starter]=0)
TEILE=(ros colmap splat cloudcompare starter)
declare -A NAME=([ros]="ROS 2 + FAST-LIO" [colmap]="Mäander/COLMAP" [splat]="Gaussian Splat"
                 [cloudcompare]="CloudCompare" [starter]="Desktop-Starter")
declare -A WOFUER=([ros]="Karte berechnen aus einem Rosbag, RViz-Wiedergabe"
                   [colmap]="neue COLMAP-Rekonstruktion eines Mäanderfluges"
                   [splat]="Einfärben per Gaussian Splat (NVIDIA-GPU)"
                   [cloudcompare]="Wolke in CloudCompare öffnen"
                   [starter]="Eintrag im Anwendungsmenü")

spalte() { printf '%s%*s' "$1" $(( $2 - ${#1} )) ""; }   # printf zählt Bytes, nicht Zeichen
titel() { printf '\n== %s\n' "$*"; }
hinweis() { printf '  Hinweis: %s\n' "$*"; }
fehler() { printf 'FEHLER: %s\n' "$*" >&2; }

frage() {   # frage "Text" J|N -> 0 bei ja
    local antwort
    if [[ $JA == 1 ]]; then
        printf '%s ja (--ja)\n' "$1"
        return 0
    fi
    if [[ ! -t 0 ]]; then
        printf '%s nein (kein Terminal; mit --ja ja)\n' "$1"
        return 1
    fi
    if [[ $2 == J ]]; then
        read -r -p "$1 [J/n] " antwort || antwort=n
        [[ -z $antwort || $antwort =~ ^[JjYy] ]]
    else
        read -r -p "$1 [j/N] " antwort || antwort=n
        [[ $antwort =~ ^[JjYy] ]]
    fi
}

hilfe() { sed -n '2,/^set -euo/{/^set -euo/d;s/^# \{0,1\}//;p}' "$SKRIPT"; }

for arg in "$@"; do
    case $arg in
        --ros|--colmap|--splat|--cloudcompare|--starter) WAHL[${arg#--}]=1 ;;
        --alles) for t in "${TEILE[@]}"; do WAHL[$t]=1; done ;;
        --ja) JA=1 ;;
        --kein-update) UPDATE=0 ;;
        -h|--hilfe|--help) hilfe; exit 0 ;;
        *) fehler "unbekannter Schalter $arg"; hilfe; exit 2 ;;
    esac
done
GEWAEHLT=0
for t in "${TEILE[@]}"; do (( WAHL[$t] )) && GEWAEHLT=1; done

if [[ $EUID == 0 ]]; then
    fehler "Nicht mit sudo oder als root aufrufen. Das Skript fragt selbst nach sudo, nur für apt."
    exit 1
fi

lade() {   # lade URL ZIEL — ohne curl/wget, das Python des Systems reicht
    python3 - "$1" "$2" <<'PY'
import sys, urllib.request
urllib.request.urlretrieve(sys.argv[1], sys.argv[2])
PY
}

ist_git() { git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1; }
lokale_aenderungen() { git -C "$REPO" status --porcelain --untracked-files=no; }

neu_starten() {
    SUPER360_INSTALL_NEUSTART=1 exec "$REPO/installieren.sh" "${ARGUMENTE[@]}"
}

# ------------------------------------------------------------------ System
wechsle_branch() {
    if ! command -v git >/dev/null || ! ist_git; then
        hinweis "Kein git-Klon. Den Branch $ZWEIG_2404 von GitHub holen und dort ./installieren.sh aufrufen."
        return 1
    fi
    local aend
    aend=$(lokale_aenderungen)
    if [[ -n $aend ]]; then
        hinweis "Nicht gewechselt: lokale Änderungen an versionierten Dateien:"
        printf '%s\n' "$aend" | sed 's/^/    /'
        echo "  Erst sichern oder zurücknehmen (z. B. git stash), dann neu aufrufen."
        return 1
    fi
    local remote ziel="" z wechsel
    remote=$(git -C "$REPO" config "branch.$(git -C "$REPO" symbolic-ref --quiet --short HEAD).remote" \
             2>/dev/null) || remote=origin
    timeout 120 git -C "$REPO" fetch --quiet "$remote" || hinweis "git fetch ging nicht (offline?)."
    # Der Branch hieß eine Zeit lang klein geschrieben.
    for z in "$ZWEIG_2404" "${ZWEIG_2404,}"; do
        if git -C "$REPO" show-ref --verify --quiet "refs/heads/$z"; then
            ziel=$z wechsel=(switch "$z")
        elif git -C "$REPO" show-ref --verify --quiet "refs/remotes/$remote/$z"; then
            ziel=$z wechsel=(switch -c "$z" --track "$remote/$z")
        else
            continue
        fi
        break
    done
    if [[ -z $ziel ]]; then
        hinweis "Den Branch $ZWEIG_2404 gibt es auf $remote nicht."
        return 1
    fi
    if ! git -C "$REPO" "${wechsel[@]}"; then
        hinweis "git switch $ziel ging nicht (s. oben)."
        return 1
    fi
    if [[ -x $REPO/installieren.sh ]]; then
        echo "Gewechselt auf $ziel, starte dessen installieren.sh …"
        neu_starten
    fi
    echo "Gewechselt auf $ziel. Weiter nach dessen README, „Vor dem ersten Start“."
    exit 0
}

pruefe_system() {
    local id="" version="" name=""
    if [[ -r /etc/os-release ]]; then
        # shellcheck disable=SC1091
        id=$(. /etc/os-release && echo "${ID:-}")
        version=$(. /etc/os-release && echo "${VERSION_ID:-}")
        name=$(. /etc/os-release && echo "${PRETTY_NAME:-}")
    fi
    [[ $id == ubuntu && $version == 22.04 ]] && return 0
    if [[ $id == ubuntu && $version == 24.04 ]]; then
        echo "Dieser Branch ist für Ubuntu 22.04 (ROS 2 Humble, Python 3.10), das System ist $name."
        echo "Für Ubuntu 24.04 (ROS 2 Jazzy, Python 3.12) gibt es den Branch $ZWEIG_2404."
        if frage "Auf $ZWEIG_2404 wechseln (git switch)?" J; then
            wechsle_branch || true
        fi
        echo "Nichts installiert."
        exit 1
    fi
    echo "Getestet nur auf Ubuntu 22.04, dieses System: ${name:-unbekannt}."
    frage "Trotzdem weitermachen?" N || exit 1
}

# ------------------------------------------------------------------ Update
aktualisiere() {
    [[ $UPDATE == 1 ]] || return 0
    # Gerade nach dem Holen neu gestartet: der Stand ist frisch.
    [[ -z ${SUPER360_INSTALL_NEUSTART:-} ]] || return 0
    titel "Update"
    if ! command -v git >/dev/null || ! ist_git; then
        echo "Kein git-Klon, kein Update."
        return 0
    fi
    local zweig oben neu lokal aend alt
    if ! zweig=$(git -C "$REPO" symbolic-ref --quiet --short HEAD); then
        echo "Kein Branch ausgecheckt, kein Update."
        return 0
    fi
    if ! oben=$(git -C "$REPO" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
        echo "Branch $zweig folgt keinem entfernten Branch, kein Update."
        return 0
    fi
    if ! timeout 120 git -C "$REPO" fetch --quiet; then
        echo "git fetch ging nicht (offline?), weiter mit dem bisherigen Stand."
        return 0
    fi
    neu=$(git -C "$REPO" rev-list --count 'HEAD..@{u}')
    if [[ $neu == 0 ]]; then
        echo "Stand ist aktuell ($zweig, $(git -C "$REPO" log -1 --format=%h))."
        return 0
    fi
    echo "Neu auf $oben ($neu Commit(s)):"
    git -C "$REPO" --no-pager log --no-color --no-decorate --date=short --format='  %h %ad %s' -n 20 'HEAD..@{u}'
    if (( neu > 20 )); then echo "  … und $((neu - 20)) weitere"; fi
    lokal=$(git -C "$REPO" rev-list --count '@{u}..HEAD')
    if [[ $lokal != 0 ]]; then
        echo "Nicht geholt: $lokal lokale(r) Commit(s), die es auf $oben nicht gibt;"
        echo "  git pull --ff-only geht so nicht. Selbst zusammenführen, dann neu aufrufen."
        return 0
    fi
    aend=$(lokale_aenderungen)
    if [[ -n $aend ]]; then
        echo "Nicht geholt: lokale Änderungen an versionierten Dateien:"
        printf '%s\n' "$aend" | sed 's/^/    /'
        echo "  Erst sichern oder zurücknehmen (z. B. git stash), dann neu aufrufen."
        return 0
    fi
    if ! frage "Jetzt holen (git pull --ff-only)?" J; then
        echo "Nicht geholt, weiter mit dem bisherigen Stand."
        return 0
    fi
    alt=$(git -C "$REPO" rev-parse HEAD)
    if ! git -C "$REPO" pull --ff-only --quiet; then
        echo "git pull --ff-only ging nicht (s. oben), weiter mit dem bisherigen Stand."
        return 0
    fi
    echo "Geholt, jetzt auf $(git -C "$REPO" log -1 --format='%h %s')."
    if ! git -C "$REPO" diff --quiet "$alt" HEAD -- installieren.sh; then
        echo "installieren.sh hat sich geändert, starte neu …"
        neu_starten
    fi
}

# ------------------------------------------------------------------ Erkennen
apt_fehlt() {   # gibt die nicht installierten Pakete aus
    local p
    for p in "$@"; do
        dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || echo "$p"
    done
}

pip_fehlt() {   # Anforderungen aus requirements.txt, die nicht erfüllt sind
    python3 - "$REPO/requirements.txt" <<'PY'
import re, sys
from importlib.metadata import PackageNotFoundError, version
try:
    from packaging.specifiers import SpecifierSet
except ImportError:
    try:
        from pip._vendor.packaging.specifiers import SpecifierSet
    except ImportError:
        SpecifierSet = None
for zeile in open(sys.argv[1], encoding="utf-8"):
    zeile = zeile.split("#", 1)[0].strip()
    m = re.match(r"([A-Za-z0-9_.\-]+)\s*(.*)", zeile)
    if not m:
        continue
    name, spez = m.group(1), m.group(2).replace(" ", "")
    try:
        v = version(name)
    except PackageNotFoundError:
        print(name)
        continue
    if spez and (SpecifierSet is None or v not in SpecifierSet(spez)):
        print(f"{name}{spez} (da: {v})")
PY
}

ros_quelle_da() { grep -rqs "packages.ros.org/ros2" /etc/apt/sources.list /etc/apt/sources.list.d/; }
sdk_da() {
    [[ -f /usr/local/lib/liblivox_lidar_sdk_shared.so || -f $SDK_PREFIX/lib/liblivox_lidar_sdk_shared.so ]]
}
# setup.bash allein heißt nicht, dass das Paket fertig gebaut ist.
livox_da() { [[ -f $WS_LIVOX/install/livox_ros_driver2/share/livox_ros_driver2/msg/CustomMsg.msg ]]; }
fastlio_da() { [[ -x $WS_FASTLIO/install/fast_lio/lib/fast_lio/fastlio_mapping ]]; }
yaml_aktuell() { cmp -s "$REPO/config/fastlio/whs_dense.yaml" "$FASTLIO_YAML"; }
colmap_da() {   # die eigene venv, sonst ein Interpreter, den die Pipeline selbst findet
    "$COLMAP_VENV/bin/python" -c "import pycolmap" >/dev/null 2>&1 && return 0
    (cd "$REPO" && python3 -c "from core import meander; raise SystemExit(not meander.find_colmap_python())") \
        >/dev/null 2>&1
}
merger_da() { [[ -d $HOME/PointCloudMerger/colorize_pipeline || -d $REPO/../PointCloudMerger/colorize_pipeline ]]; }
splat_py_da() { "$SPLAT_VENV/bin/python" -c "import torch, gsplat" >/dev/null 2>&1; }
gsplat_so() {
    local d
    d=$("$SPLAT_VENV/bin/python" -c "import gsplat, os; print(os.path.dirname(gsplat.__file__))" 2>/dev/null) || return 1
    ls "$d"/csrc*.so 2>/dev/null | head -1
}
gsplat_archs_fehlen() {   # Architekturen aus SPLAT_ARCHS, für die gsplat nicht gebaut ist
    local so elf a
    # Ohne csrc*.so ist gsplat das Wheel von PyPI, das erst beim ersten Aufruf baut.
    so=$(gsplat_so) || true
    if [[ -z $so ]]; then
        tr ';' ' ' <<<"$SPLAT_ARCHS"
        return 0
    fi
    [[ -x $SPLAT_CUDA/bin/cuobjdump ]] || return 0
    elf=$("$SPLAT_CUDA/bin/cuobjdump" --list-elf "$so" 2>/dev/null)
    for a in ${SPLAT_ARCHS//;/ }; do
        grep -q "sm_${a//./}\." <<<"$elf" || printf '%s ' "$a"
    done
}
cuda_da() {
    [[ -x $SPLAT_CUDA/bin/nvcc && -x $SPLAT_CUDA/bin/cuobjdump ]] \
        && "$SPLAT_CUDA/bin/nvcc" --version 2>/dev/null | grep -q "release 12.8"
}
cloudcompare_da() {   # wie die App: eigener Befehl, Programm im PATH oder Flatpak
    local p
    [[ -n ${SUPER360_CLOUDCOMPARE:-} ]] && return 0
    for p in CloudCompare cloudcompare.CloudCompare cloudcompare; do
        command -v "$p" >/dev/null && return 0
    done
    command -v flatpak >/dev/null || return 1
    [[ -d $HOME/.local/share/flatpak/app/org.cloudcompare.CloudCompare
       || -d /var/lib/flatpak/app/org.cloudcompare.CloudCompare ]]
}
starter_da() { [[ -f $STARTER && -f $STARTER_ICON ]] && grep -qxF "Exec=$REPO/run_gui.sh" "$STARTER"; }

status() {   # status TEIL -> eine Zeile „vorhanden“ oder was fehlt
    local t=$1 fehlt=()
    case $t in
        app)
            local a p
            a=$(apt_fehlt "${APP_APT[@]}" | wc -l)
            p=$(pip_fehlt | wc -l)
            (( a )) && fehlt+=("$a apt-Paket(e)")
            (( p )) && fehlt+=("$p Python-Paket(e)")
            ;;
        ros)
            [[ -f /opt/ros/humble/setup.bash ]] || fehlt+=("ROS 2 Humble")
            [[ -f /opt/ros/humble/setup.bash ]] && [[ -n $(apt_fehlt "${ROS_APT[@]}") ]] \
                && fehlt+=("$(apt_fehlt "${ROS_APT[@]}" | wc -l) apt-Paket(e)")
            livox_da || fehlt+=("livox_ros_driver2")
            if ! fastlio_da; then fehlt+=("FAST_LIO_ROS2")
            elif ! yaml_aktuell; then fehlt+=("whs_dense.yaml veraltet"); fi
            ;;
        colmap)
            colmap_da || fehlt+=("pycolmap-venv")
            merger_da || fehlt+=("PointCloudMerger (nur Hinweis)")
            ;;
        splat)
            if ! splat_py_da; then fehlt+=("torch + gsplat")
            else
                local archs
                archs=$(gsplat_archs_fehlen)
                [[ -n $archs ]] && fehlt+=("gsplat ohne ${archs% }")
            fi
            ;;
        cloudcompare) cloudcompare_da || fehlt+=("CloudCompare") ;;
        starter) starter_da || fehlt+=("Menüeintrag") ;;
    esac
    if (( ${#fehlt[@]} )); then
        local IFS=,
        echo "fehlt: ${fehlt[*]}" | sed 's/,/, /g'
    else
        echo "vorhanden"
    fi
}

teil_fertig() {   # ob ein wählbarer Teil nichts mehr braucht
    case $1 in
        ros) [[ -f /opt/ros/humble/setup.bash && -z $(apt_fehlt "${ROS_APT[@]}") ]] \
                 && livox_da && fastlio_da && yaml_aktuell ;;
        colmap) colmap_da ;;
        splat) splat_py_da && [[ -z $(gsplat_archs_fehlen) ]] ;;
        cloudcompare) cloudcompare_da ;;
        starter) starter_da ;;
    esac
}

waehle() {
    titel "Bestandteile"
    printf '     %s %s\n' "$(spalte "App (immer)" 18)" "$(status app)"
    local i=1 t antwort
    for t in "${TEILE[@]}"; do
        printf '  %d  %s %s\n' "$i" "$(spalte "${NAME[$t]}" 18)" "$(status "$t")"
        printf '     %s %s\n' "$(spalte "" 18)" "${WOFUER[$t]}"
        i=$((i + 1))
    done
    (( GEWAEHLT )) && return 0
    if [[ ! -t 0 || $JA == 1 ]]; then
        echo "Keine Auswahl (ohne Terminal oder mit --ja): nur die App."
        return 0
    fi
    echo
    read -r -p "Was soll dazukommen? Nummern (z. B. \"1 3\"), a = alles, Enter = nur die App: " antwort || antwort=""
    for i in $antwort; do
        case $i in
            a|A) for t in "${TEILE[@]}"; do WAHL[$t]=1; done ;;
            [1-5]) WAHL[${TEILE[$((i - 1))]}]=1 ;;
            *) hinweis "„$i“ übergangen" ;;
        esac
    done
}

# ------------------------------------------------------------------ apt (sudo)
installiere_apt() {
    local pakete=() quelle=0 t
    mapfile -t pakete < <(apt_fehlt "${APP_APT[@]}")
    if (( WAHL[ros] )); then
        ros_quelle_da || quelle=1
        mapfile -t -O "${#pakete[@]}" pakete < <(apt_fehlt "${ROS_APT[@]}")
    fi
    (( WAHL[colmap] )) && mapfile -t -O "${#pakete[@]}" pakete < <(apt_fehlt "${COLMAP_APT[@]}")
    (( WAHL[splat] )) && mapfile -t -O "${#pakete[@]}" pakete < <(apt_fehlt "${SPLAT_APT[@]}")
    (( WAHL[cloudcompare] )) && mapfile -t -O "${#pakete[@]}" pakete < <(apt_fehlt "${CLOUDCOMPARE_APT[@]}")
    if (( ${#pakete[@]} )); then
        mapfile -t pakete < <(printf '%s\n' "${pakete[@]}" | awk '!x[$0]++')
    fi
    titel "apt-Pakete"
    if (( ${#pakete[@]} == 0 && quelle == 0 )); then
        echo "Alle da."
        return 0
    fi
    echo "Dafür braucht es sudo, und nur dafür:"
    (( quelle )) && echo "  Paketquelle ROS 2: ros2-apt-source $ROS_APT_SOURCE_VERSION (github.com/ros-infrastructure/ros-apt-source)"
    if (( ${#pakete[@]} )); then
        echo "  ${#pakete[@]} Paket(e):"
        printf '%s\n' "${pakete[@]}" | paste -sd' ' | fold -s -w 76 | sed 's/ *$//; s/^/    /'
    fi
    if ! command -v sudo >/dev/null; then
        fehler "sudo fehlt. Die Pakete oben als root installieren, dann neu aufrufen."
        return 1
    fi
    if ! frage "Mit sudo installieren?" J; then
        echo "Nicht installiert; ohne diese Pakete geht es nicht weiter."
        return 1
    fi
    if (( quelle )); then
        local deb codename
        codename=$(. /etc/os-release && echo "${VERSION_CODENAME:-jammy}")
        deb=$(mktemp --suffix=.deb)
        lade "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.${codename}_all.deb" "$deb"
        chmod 644 "$deb"
        sudo apt-get install -y "$deb"
        rm -f "$deb"
    fi
    sudo apt-get update
    if (( ${#pakete[@]} )); then
        sudo apt-get install -y "${pakete[@]}"
    fi
}

# ------------------------------------------------------------------ Teile
installiere_app() {
    titel "Python-Pakete (requirements.txt)"
    local fehlt
    fehlt=$(pip_fehlt)
    if [[ -z $fehlt ]]; then
        echo "Alle da."
        return 0
    fi
    printf '%s\n' "$fehlt" | sed 's/^/  fehlt: /'
    python3 -m pip install --user -r "$REPO/requirements.txt"
}

quelle_holen() {   # quelle_holen URL ZIEL REF [--recursive] — klont nur, was noch fehlt
    local url=$1 ziel=$2 ref=$3
    if [[ -d $ziel/.git ]]; then
        echo "  $ziel ist schon da, bleibt auf seinem Stand ($(git -C "$ziel" log -1 --format=%h))."
        return 0
    fi
    git clone "$url" "$ziel"
    git -C "$ziel" checkout --quiet "$ref"
    if [[ ${4:-} == --recursive ]]; then
        git -C "$ziel" submodule update --init --recursive
    fi
}

ros_sourcen() {   # die setup.bash von ROS vertragen kein set -u
    set +u
    # shellcheck disable=SC1090
    for f in "$@"; do source "$f"; done
    set -u
}

installiere_ros() {
    titel "ROS 2 Humble + FAST-LIO"
    [[ -f /opt/ros/humble/setup.bash ]] || { fehler "/opt/ros/humble fehlt nach apt"; return 1; }
    local sdk_args=()
    if ! livox_da; then
        if ! sdk_da; then
            echo "-- Livox-SDK2 (nach $SDK_PREFIX)"
            quelle_holen https://github.com/Livox-SDK/Livox-SDK2.git "$SDK_QUELLE" "$LIVOX_SDK2_REF"
            cmake -S "$SDK_QUELLE" -B "$SDK_QUELLE/build" -DCMAKE_BUILD_TYPE=Release \
                -DCMAKE_INSTALL_PREFIX="$SDK_PREFIX"
            cmake --build "$SDK_QUELLE/build" -j"$(nproc)"
            cmake --install "$SDK_QUELLE/build"
        fi
        # livox_ros_driver2 sucht das SDK nur unter /usr/local; liegt es beim
        # Benutzer, zeigt CMAKE_PREFIX_PATH dorthin.
        if [[ ! -f /usr/local/lib/liblivox_lidar_sdk_shared.so ]]; then
            sdk_args=(-DCMAKE_PREFIX_PATH="$SDK_PREFIX" -DCMAKE_INSTALL_RPATH="$SDK_PREFIX/lib")
        fi
        echo "-- livox_ros_driver2 (liefert CustomMsg der Mid-360)"
        mkdir -p "$WS_LIVOX/src"
        quelle_holen https://github.com/Livox-SDK/livox_ros_driver2.git \
            "$WS_LIVOX/src/livox_ros_driver2" "$LIVOX_DRIVER_REF"
        # Was build.sh humble täte, ohne den Workspace zu löschen.
        (
            cd "$WS_LIVOX/src/livox_ros_driver2"
            cp -f package_ROS2.xml package.xml
            rm -rf launch && cp -r launch_ROS2 launch
            cd "$WS_LIVOX"
            ros_sourcen /opt/ros/humble/setup.bash
            colcon build --cmake-args -DROS_EDITION=ROS2 -DHUMBLE_ROS=humble "${sdk_args[@]}"
        )
    else
        echo "livox_ros_driver2 ist schon gebaut."
    fi
    if fastlio_da && yaml_aktuell; then
        echo "FAST_LIO_ROS2 mit aktueller whs_dense.yaml ist schon gebaut."
        return 0
    fi
    echo "-- FAST_LIO_ROS2 mit config/fastlio/whs_dense.yaml"
    mkdir -p "$WS_FASTLIO/src"
    quelle_holen https://github.com/Ericsii/FAST_LIO_ROS2.git \
        "$WS_FASTLIO/src/FAST_LIO_ROS2" "$FASTLIO_REF" --recursive
    cp "$REPO/config/fastlio/whs_dense.yaml" "$WS_FASTLIO/src/FAST_LIO_ROS2/config/"
    (
        cd "$WS_FASTLIO"
        ros_sourcen /opt/ros/humble/setup.bash "$WS_LIVOX/install/setup.bash"
        colcon build
    )
    yaml_aktuell || { fehler "whs_dense.yaml nach dem Bau nicht unter $FASTLIO_YAML"; return 1; }
}

installiere_colmap() {
    titel "Mäander/COLMAP"
    if colmap_da; then
        echo "pycolmap in $COLMAP_VENV ist schon da."
    else
        [[ -x $COLMAP_VENV/bin/python ]] || python3 -m venv "$COLMAP_VENV"
        # Dieselben Versionen wie unter Ubuntu 24.04; pycolmap rechnet auf der CPU.
        "$COLMAP_VENV/bin/pip" install pycolmap==4.0.4 numpy==1.26.4 pillow==12.2.0
        colmap_da
    fi
    if ! merger_da; then
        hinweis "Für die Mäander-Einfärbung fehlt das Nachbarrepo PointCloudMerger:"
        echo "    git clone git@github.com:LenaKremer98/PointCloudMerger.git ~/PointCloudMerger"
    fi
}

lade_cuda() {   # CUDA 12.8 (nvcc, Header, cuobjdump) aus NVIDIAs Archiven, ohne sudo
    echo "-- CUDA $CUDA_REDIST nach $SPLAT_CUDA (rund 90 MB)"
    python3 - "$SPLAT_CUDA" "$CUDA_REDIST" <<'PY'
import hashlib, json, os, shutil, sys, tarfile, tempfile, urllib.request

ziel, version = sys.argv[1], sys.argv[2]
basis = "https://developer.download.nvidia.com/compute/cuda/redist/"
with urllib.request.urlopen(f"{basis}redistrib_{version}.json") as r:
    liste = json.load(r)
os.makedirs(ziel, exist_ok=True)
with tempfile.TemporaryDirectory(dir=ziel) as tmp:
    for teil in ("cuda_nvcc", "cuda_cudart", "cuda_cccl", "cuda_nvtx",
                 "cuda_profiler_api", "cuda_cuobjdump"):
        e = liste[teil]["linux-x86_64"]
        datei = os.path.join(tmp, os.path.basename(e["relative_path"]))
        print(f"   {teil} {liste[teil]['version']}", flush=True)
        urllib.request.urlretrieve(basis + e["relative_path"], datei)
        h = hashlib.sha256()
        with open(datei, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        if h.hexdigest() != e["sha256"]:
            sys.exit(f"Prüfsumme falsch: {datei}")
        with tarfile.open(datei, "r:xz") as tar:
            tar.extractall(tmp)
        quelle = datei[:-len(".tar.xz")]
        shutil.copytree(quelle, ziel, symlinks=True, dirs_exist_ok=True)
lib64 = os.path.join(ziel, "lib64")
if not os.path.exists(lib64):
    os.symlink("lib", lib64)
PY
}

installiere_splat() {
    titel "Gaussian Splat"
    if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
        local cuda_treiber
        cuda_treiber=$(nvidia-smi | sed -n 's/.*CUDA Version: \([0-9.]*\).*/\1/p' | head -1)
        echo "GPU: $(nvidia-smi --query-gpu=name,compute_cap --format=csv,noheader | head -1), Treiber für CUDA ${cuda_treiber:-?}"
        if [[ -n $cuda_treiber ]] && ! printf '12.8\n%s\n' "$cuda_treiber" | sort -VC; then
            hinweis "Der Treiber kann nur CUDA $cuda_treiber, torch cu128 braucht 12.8 (Treiber ab 570)."
        fi
    else
        hinweis "Kein NVIDIA-Treiber (nvidia-smi). Gebaut wird trotzdem; rechnen geht erst mit Treiber."
    fi
    if teil_fertig splat; then
        echo "torch und gsplat in $SPLAT_VENV sind schon da."
        return 0
    fi
    local py=$SPLAT_VENV/bin/python
    [[ -x $py ]] || python3 -m venv "$SPLAT_VENV"
    "$py" -m pip install --upgrade pip setuptools wheel
    if ! "$py" -c "import torch" >/dev/null 2>&1; then
        echo "-- torch 2.8.0+cu128 (rund 3 GB)"
        "$py" -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
    fi
    "$py" -m pip install numpy==2.2.6 pillow==12.3.0 ninja jaxtyping rich packaging
    cuda_da || lade_cuda
    local fehlen
    fehlen=$(gsplat_archs_fehlen)
    if ! splat_py_da || [[ -n $fehlen ]]; then
        # Aus den Quellen für jede Architektur, sonst bricht das Training auf
        # einer anderen Karte mit "no kernel image is available" ab.
        local jobs site cpath
        jobs=$(awk '/MemAvailable/ {print int($2 / 1048576 / 4)}' /proc/meminfo)
        (( jobs < 1 )) && jobs=1
        (( jobs > $(nproc) )) && jobs=$(nproc)
        site=$("$py" -c "import site; print(site.getsitepackages()[0])")
        # Header von cuBLAS & Co. bringt torch als pip-Pakete mit.
        cpath=$(ls -d "$site"/nvidia/*/include 2>/dev/null | paste -sd:)
        echo "-- gsplat 1.5.3 für $SPLAT_ARCHS bauen ($jobs Jobs, rund 15 Minuten)"
        TORCH_CUDA_ARCH_LIST="$SPLAT_ARCHS" MAX_JOBS=$jobs CUDA_HOME="$SPLAT_CUDA" \
            PATH="$SPLAT_CUDA/bin:$PATH" CPATH="$cpath${CPATH:+:$CPATH}" \
            "$py" -m pip install --no-build-isolation --no-deps --force-reinstall \
            --no-binary gsplat gsplat==1.5.3
    fi
    fehlen=$(gsplat_archs_fehlen)
    if [[ -n $fehlen ]]; then
        fehler "gsplat ist ohne $fehlen gebaut."
        return 1
    fi
    echo "gsplat gebaut für: $("$SPLAT_CUDA/bin/cuobjdump" --list-elf "$(gsplat_so)" \
        | grep -o 'sm_[0-9]*' | sort -u | paste -sd' ')"
}

installiere_cloudcompare() {
    titel "CloudCompare"
    cloudcompare_da || { fehler "CloudCompare nach apt nicht im PATH"; return 1; }
    echo "CloudCompare: $(command -v CloudCompare || command -v cloudcompare || echo Flatpak)"
}

installiere_starter() {
    titel "Desktop-Starter"
    mkdir -p "$(dirname "$STARTER")" "$(dirname "$STARTER_ICON")"
    cp "$REPO/assets/super360studio.png" "$STARTER_ICON"
    cat > "$STARTER" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Super360 Studio
Comment=Rosbag → FAST-LIO2-Punktwolke, 360°-Video, Einfärbung & GPS-Check
Comment[en]=Rosbag → FAST-LIO2 point cloud, 360° video, colorization & GPS check
Exec=$REPO/run_gui.sh
Path=$REPO
Icon=super360studio
Terminal=false
Categories=Graphics;3DGraphics;Viewer;
Keywords=rosbag;lidar;pointcloud;360;fastlio;panorama;super360;
StartupNotify=true
StartupWMClass=Super360 Studio
EOF
    update-desktop-database "$(dirname "$STARTER")" >/dev/null 2>&1 || true
    gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
    echo "Eingetragen: $STARTER"
}

# ------------------------------------------------------------------ Ablauf
echo "Super360 Studio einrichten — $REPO"
pruefe_system
aktualisiere
waehle

titel "Plan"
echo "  App: $(status app)"
for t in "${TEILE[@]}"; do
    (( WAHL[$t] )) || continue
    if teil_fertig "$t"; then
        echo "  ${NAME[$t]}: schon da, übersprungen"
        WAHL[$t]=0
    else
        echo "  ${NAME[$t]}: $(status "$t")"
    fi
done

set +e
( set -e; installiere_apt )
rc=$?
set -e
if (( rc )); then
    fehler "apt ging nicht durch (s. oben). Nichts weiter installiert."
    exit 1
fi

ergebnis=0
declare -A ERGEBNIS=()
for t in app "${TEILE[@]}"; do
    [[ $t == app ]] || (( WAHL[$t] )) || continue
    set +e
    ( set -e; "installiere_$t" )
    rc=$?
    set -e
    if (( rc )); then
        ERGEBNIS[$t]="FEHLGESCHLAGEN (s. oben)"
        ergebnis=1
    else
        ERGEBNIS[$t]="ok"
    fi
done

titel "Prüfung (scripts/pruefe_installation.py)"
python3 "$REPO/scripts/pruefe_installation.py" || ergebnis=1

titel "Ergebnis"
for t in app "${TEILE[@]}"; do
    [[ -n ${ERGEBNIS[$t]:-} ]] || continue
    printf '  %s %s\n' "$(spalte "$([[ $t == app ]] && echo App || echo "${NAME[$t]}")" 18)" "${ERGEBNIS[$t]}"
done
if (( ergebnis )); then
    echo "Nicht alles ging durch, s. oben. Ein neuer Aufruf macht dort weiter."
else
    echo "Fertig. Start: $REPO/run_gui.sh"
fi
exit $ergebnis
