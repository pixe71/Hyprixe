# shellcheck shell=bash
# Shared, pinned recipes. The caller defines install_build_dependencies and install_rust.

checkout_runtime() {
    local url=$1 commit=$2 destination=$3
    git init -q "$destination"
    git -C "$destination" remote add origin "$url"
    git -C "$destination" fetch --depth 1 origin "$commit"
    git -C "$destination" checkout -q --detach FETCH_HEAD
    [[ $(git -C "$destination" rev-parse HEAD) == "$commit" ]] || return 1
    git -C "$destination" submodule update --init --recursive --depth 1
}

build_desktop_runtime() {
    local repo=$1 build=$2 output=$3
    if ! python3 "$repo/common/tools/wallust.py" --check 2>/dev/null; then
        hx 'Building Wallust 3.5.1 (SHA-256 checked release, locked Cargo dependencies).'
        install_build_dependencies wallust
        install_rust
        python3 "$repo/common/tools/wallust.py" --staging "$output"
    fi
    if ! command -v awww >/dev/null || ! command -v awww-daemon >/dev/null; then
        hx 'Building awww v0.12.1 (pinned upstream commit).'
        install_build_dependencies awww
        install_rust
        checkout_runtime https://codeberg.org/LGFae/awww.git f66e12a76dbc4c669b2f1375f78bce49f5b19d66 "$build/awww"
        (cd "$build/awww" && cargo build --release --locked)
        install -m755 "$build/awww/target/release/awww" "$output/awww"
        install -m755 "$build/awww/target/release/awww-daemon" "$output/awww-daemon"
    fi
    if ! python3 "$repo/common/compat/waybar_compat.py"; then
        hx 'Preparing Waybar 0.12 with Lua workspace IPC, wlr/taskbar and safe backlight scrolling.'
        install_build_dependencies waybar
        checkout_runtime https://github.com/Alexays/Waybar.git 8490a1d9b9a5c8770dd63e9faca0a5e01acedcae "$build/waybar"
        python3 "$repo/common/compat/waybar_compat.py" --patch "$build/waybar"
        meson setup "$build/waybar/build" "$build/waybar" --buildtype=release --wrap-mode=nodownload \
            -Dman-pages=disabled -Dtests=disabled -Dlibnl=enabled -Dpulseaudio=enabled \
            -Dmpris=enabled -Ddbusmenu-gtk=enabled -Dexperimental=true
        meson compile -C "$build/waybar/build" -j 2
        install -m755 "$build/waybar/build/waybar" "$output/waybar"
    fi
    if ! python3 "$repo/common/compat/rofi_compat.py" --launcher --display-countdown; then
        hx 'Building Rofi 2.0.0 with native Wayland and Hyprixe launcher and display confirmation support.'
        install_build_dependencies rofi
        checkout_runtime https://github.com/davatorium/rofi.git 0b6aa8ba8b4879f00c3cc96f2e47a13c079fe814 "$build/rofi"
        python3 "$repo/common/compat/rofi_launcher.py" --patch "$build/rofi"
        meson setup "$build/rofi/build" "$build/rofi" --buildtype=release \
            -Dwayland=enabled -Dxcb=disabled -Dimdkit=false -Dcheck=disabled
        meson compile -C "$build/rofi/build" -j 2
        install -m755 "$build/rofi/build/rofi" "$output/rofi"
    fi
}
