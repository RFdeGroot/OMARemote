#!/bin/bash
# Install OMARemote for the current user by linking this checkout into ~/.local and building the
# native tab renderers (native/build).
#
#   ./install.sh                 check dependencies, build, link
#   ./install.sh --check         only check dependencies
#   ./install.sh --install-deps  install missing packages with pacman (asks first), then install
#   ./install.sh --uninstall     remove the links (saved connections stay)
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
bin="$HOME/.local/bin"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mode="${1:-install}"

# Ours: a link to this checkout's icon, or a dangling one of a checkout that has moved.
our_icon_link() { # <checkout> <link>
  local file=share/icons/hicolor/scalable/apps/omaremote.svg target real
  [[ -L $2 ]] || return 1
  real="$(cd -P "$1" && pwd)"
  target="$(readlink "$2")"
  [[ $target == "$1/$file" || $target == "$real/$file" || (! -e $2 && $target == */"$file") ]]
}

# The fallback icon, only where nothing is or our own link is: Omarchy links the icon drawn in the
# theme's colours there (omaremote-session omarchy-icons), and a user may have put their own.
link_icon() { # <checkout> <icons folder>
  local file=share/icons/hicolor/scalable/apps/omaremote.svg link="$2/omaremote.svg"
  if [[ -L $link ]]; then
    our_icon_link "$1" "$link" || return 0
  elif [[ -e $link ]]; then
    return 0
  fi
  ln -sfn "$(cd -P "$1" && pwd)/$file" "$link"
}

if [[ $mode == --uninstall ]]; then
  # The templates still as OMARemote wrote them go too; an edited one stays.
  python3 "$src/bin/omaremote-session" omarchy-icons --remove || true
  rm -f "$bin/omaremote" "$bin/omaremote-session" "$apps/omaremote.desktop"
  # The icon link too, when it is ours or Omarchy's to the icon it drew; the user's own stays.
  link="$icons/omaremote.svg"
  if our_icon_link "$src" "$link" ||
     [[ -L $link && $(readlink "$link") == "$HOME/.local/state/omarchy/current/icons/omaremote.svg" ]]; then
    rm -f "$link"
  fi
  echo "Removed. Saved connections stay in ~/.config/omaremote."
  exit 0
fi

# ---------------------------------------------------------------- dependencies

missing_packages=()  # Arch packages that would fix what is missing
problems=()          # one line per missing piece, grouped by what it is for

need_command() { # <what it is for> <command> <package>
  command -v "$2" >/dev/null 2>&1 && return 0
  problems+=("$1: $2 not found (package $3)")
  missing_packages+=("$3")
}

need_pkgconfig() { # <what it is for> <pkg-config module> <package>
  command -v pkg-config >/dev/null 2>&1 && pkg-config --exists "$2" && return 0
  problems+=("$1: $2 development files not found (package $3)")
  missing_packages+=("$3")
}

# The app itself.
need_command "app" qs quickshell
need_command "app" python3 python
# The desktop's file chooser (Settings › Sync, Browse) is reached over D-Bus through GObject.
if ! python3 -c "import gi" 2>/dev/null; then
  problems+=("app: python-gobject not found (package python-gobject)")
  missing_packages+=("python-gobject")
fi
need_command "app" secret-tool libsecret
need_command "app" hyprctl hyprland
need_command "app" stdbuf coreutils
if [[ ! -d /usr/share/omarchy/shell/Commons || ! -d /usr/share/omarchy/shell/Ui ]]; then
  problems+=("app: Omarchy's shell (/usr/share/omarchy/shell) not found: OMARemote needs Omarchy")
fi

# Building the tab renderers (RDP and VNC sessions are drawn inside the window).
need_command "build" cmake cmake
need_command "build" ninja ninja
need_command "build" g++ gcc
need_command "build" pkg-config pkgconf
need_pkgconfig "build" Qt6Quick qt6-declarative

# RDP: FreeRDP 3 (its own window, and the library behind RDP tabs).
need_command "RDP" sdl-freerdp3 freerdp
need_pkgconfig "RDP" freerdp3 freerdp
need_pkgconfig "RDP" freerdp-client3 freerdp
need_pkgconfig "RDP" winpr3 freerdp

# VNC: libvncclient (VNC tabs).
need_pkgconfig "VNC" libvncclient libvncserver

# SSH: ssh in a terminal OMARemote draws (xkbcommon for keys). Its terminal emulation,
# libghostty-vt, is downloaded and built with the Zig it needs (pinned, checked) by the build.
need_command "SSH" ssh openssh
need_pkgconfig "SSH" xkbcommon libxkbcommon
need_command "SSH" curl curl
need_command "SSH" xz xz

# Gliff: Omarchy desktops over ssh (H.264 through FFmpeg's libavcodec); its clipboard and the
# shortcut capture of its tabs speak Wayland protocols generated from wayland-protocols.
need_pkgconfig "Gliff" libavcodec ffmpeg
need_pkgconfig "Gliff" wayland-client wayland
need_pkgconfig "Gliff" wayland-protocols wayland-protocols
need_command "Gliff" wayland-scanner wayland
# Its pictures go from the decoder to the window as dmabufs (libva, libdrm), imported with EGL
# and converted by a shader built with Qt's shader tools.
need_pkgconfig "Gliff" libva libva
need_pkgconfig "Gliff" libdrm libdrm
need_pkgconfig "Gliff" egl libglvnd
need_pkgconfig "Gliff" Qt6ShaderTools qt6-shadertools

# Pasting into text fields: wl-paste, with a size and time limit (ui/Input.qml, PasteGuard).
need_command "paste" wl-paste wl-clipboard

# Nice to have: a desktop notification when a session started from the command line fails.
if ! command -v notify-send >/dev/null 2>&1; then
  echo "note: notify-send not found (package libnotify): no desktop notification when a session fails" >&2
fi

# One entry per package, in the order first needed.
unique=()
for p in "${missing_packages[@]+"${missing_packages[@]}"}"; do
  [[ " ${unique[*]+"${unique[*]}"} " == *" $p "* ]] || unique+=("$p")
done

if ((${#problems[@]} > 0)); then
  echo "OMARemote is missing some dependencies:" >&2
  printf '  - %s\n' "${problems[@]}" >&2
  if ((${#unique[@]} > 0)); then
    if [[ $mode == --install-deps ]]; then
      echo "Installing: ${unique[*]}" >&2
      sudo pacman -S --needed "${unique[@]}"
      exec "$0" install
    fi
    echo >&2
    echo "Install them with:" >&2
    echo "  sudo pacman -S --needed ${unique[*]}" >&2
    echo "or run: ./install.sh --install-deps" >&2
  fi
  exit 1
fi
echo "Dependencies: all present (app, build, RDP, VNC)."
[[ $mode == --check ]] && exit 0

# ---------------------------------------------------------------- build and link

cmake -S "$src/native" -B "$src/native/build" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo >/dev/null
ninja -C "$src/native/build"

# Links from before the rename to OMARemote.
rm -f "$bin/oma-remote" "$bin/oma-remote-session" "$apps/oma-remote.desktop"

mkdir -p "$bin" "$apps" "$icons"
ln -sfn "$src/bin/omaremote" "$bin/omaremote"
ln -sfn "$src/bin/omaremote-session" "$bin/omaremote-session"
ln -sfn "$src/share/applications/omaremote.desktop" "$apps/omaremote.desktop"
link_icon "$src" "$icons"
echo "Installed. Launch 'OMARemote' from the app launcher, or run: omaremote"
