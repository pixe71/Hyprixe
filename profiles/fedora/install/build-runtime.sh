#!/usr/bin/env bash
set -euo pipefail
output=$1
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
export HYPRIXE_I18N_SOURCE="$repo/common/local/bin/hyprixe-i18n"
# shellcheck source=/dev/null
source "$repo/common/config/hypr/scripts/i18n.sh"
build=$(mktemp -d -t hyprixe-fedora-build.XXXXXXXX)
trap 'rm -rf -- "$build"' EXIT

install_rpms() {
    sudo dnf --repo=fedora --repo=updates --setopt=gpgcheck=1 --setopt=fedora.gpgcheck=1 \
        --setopt=updates.gpgcheck=1 install "$@"
}
install_build_dependencies() {
    local -a required=(gcc gcc-c++ pkgconf-pkg-config)
    case "$1" in
        wallust) required+=(openssl-devel) ;;
        awww) required+=(wayland-devel wayland-protocols-devel lz4-devel git) ;;
        waybar) required+=(meson ninja-build git gtkmm3.0-devel jsoncpp-devel libsigc++20-devel
            fmt-devel spdlog-devel wayland-devel wayland-protocols-devel libdbusmenu-gtk3-devel
            libnl3-devel pulseaudio-libs-devel playerctl-devel libxkbcommon-devel
            systemd-devel gtk-layer-shell-devel libinput-devel) ;;
        rofi) required+=(meson ninja-build git flex bison glib2-devel cairo-devel pango-devel
            gdk-pixbuf2-devel libxkbcommon-devel wayland-devel wayland-protocols-devel) ;;
    esac
    install_rpms "${required[@]}"
}
install_rust() { install_rpms rust cargo; }
# shellcheck source=/dev/null
source "$repo/common/tools/build-desktop-runtime.sh"
build_desktop_runtime "$repo" "$build" "$output"
