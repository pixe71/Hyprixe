{ pkgs, homeManager, home, locale }:

let
  inherit (pkgs) lib;
  core = ../../../common/config;
  uwsm = pkgs.writeShellScriptBin "uwsm" ''
    case "$1" in
      app) printf '%s\n' "$@" > "$TMPDIR/uwsm-args" ;;
      check) exit 0 ;;
    esac
  '';
  hyprland = pkgs.writeShellScriptBin "hyprctl" ''
    case "$1" in
      clients) touch "$TMPDIR/clients"; printf '[]\n' ;;
      monitors) printf '[{"name":"test-output"}]\n' ;;
    esac
  '';
  systemd = pkgs.writeShellScriptBin "systemctl" ''
    [[ ${"$"}{GRAPHICAL_READY:-} == 1 ]]
  '';
  awww = pkgs.symlinkJoin {
    name = "awww-fixture";
    paths = [
      (pkgs.writeShellScriptBin "awww" ''printf 'test-output: image\n' '')
      (pkgs.writeShellScriptBin "awww-daemon" ''touch "$TMPDIR/wallpaper-daemon"'')
    ];
  };
  theme = {
    package = pkgs.writeShellScriptBin "hyprixe-theme" ''printf '%s\n' "$@" > "$TMPDIR/theme-args"'';
    current = "/missing/palette";
    currentWallpaper = "/missing/wallpaper";
    fallback = "/missing/static-palette";
    defaultWallpaper = "/missing/static-wallpaper";
  };
  shared = {
    inherit lib core hyprland systemd theme locale;
    pkgs = pkgs // { inherit awww; };
    config = home;
    uwsm = lib.getExe uwsm;
  };
  desktop = import ../modules/desktop.nix shared;
  applications = import ../modules/applications.nix (shared // {
    inherit (import ../packages { inherit pkgs; }) rofi;
  });
  files = desktop.configFiles // applications.configFiles // {
    inherit (home.xdg.configFile) "hypr/scripts/i18n.sh" "hypr/scripts/SessionStartup.sh";
  };
  selected = [
    "RofiLauncher" "WindowSwitcher" "Wallpaper" "WallpaperDaemon"
    "ClipManager" "ClipboardWatcher" "ScreenShot" "LockScreen" "SessionStartup" "i18n"
  ];
  # Build Home Manager's real home-files tree with just the files under test.
  deployment = homeManager.lib.homeManagerConfiguration {
    inherit pkgs;
    modules = [ {
      home = { inherit (home.home) username homeDirectory stateVersion; };
      xdg.enable = true;
      xdg.configFile = lib.mapAttrs (_: file: { inherit (file) source; }) (lib.getAttrs (
        (map (name: "hypr/scripts/${name}.sh") selected) ++ [ "hypr/profile.env" "hypr/rofi" ]
      ) files);
    } ];
  };
in
assert home.xdg.configFile."hypr/scripts/i18n.sh".source == locale.shell;
pkgs.runCommand "hyprixe-localized-scripts" {
  LOCALE_ARCHIVE = "${pkgs.glibcLocales}/lib/locale/locale-archive";
} ''
  export HOME="$TMPDIR/home"
  export XDG_CONFIG_HOME="$HOME/custom config"
  export XDG_DATA_HOME="$HOME/custom data"
  export XDG_STATE_HOME="$HOME/custom state"
  export XDG_RUNTIME_DIR="$TMPDIR/runtime"
  export LANG=fr_CA.UTF-8
  unset LANGUAGE LC_ALL LC_MESSAGES HYPRIXE_I18N_SOURCE HYPRIXE_LOCALE_DIR
  mkdir -p "$HOME" "$XDG_RUNTIME_DIR"
  ln -s ${deployment.activationPackage}/home-files/.config "$XDG_CONFIG_HOME"

  scripts="$XDG_CONFIG_HOME/hypr/scripts"
  test -L "$scripts/i18n.sh"
  test "$(readlink -f "$scripts/i18n.sh")" = "${locale.shell}"
  for script in RofiLauncher WindowSwitcher Wallpaper WallpaperDaemon ClipManager ClipboardWatcher ScreenShot LockScreen; do
    test -x "$scripts/$script.sh"
    store=$(dirname "$(readlink -f "$scripts/$script.sh")")
    test "$(readlink -f "$store/i18n.sh")" = "${locale.shell}"
  done
  if command -v hyprixe-i18n; then
    exit 1
  fi
  for directory in "$scripts" "$(dirname "$(readlink -f "$scripts/RofiLauncher.sh")")"; do
    rm -f -- "$TMPDIR/uwsm-args" "$TMPDIR/clients"
    "$directory/RofiLauncher.sh"
    grep -Fx -- "$XDG_CONFIG_HOME/hypr/rofi/fallback/config-launcher.rasi" "$TMPDIR/uwsm-args"
    grep -Fx -- "-theme-str" "$TMPDIR/uwsm-args"
    grep -Fx -- "$(${lib.getExe locale} rofi launcher)" "$TMPDIR/uwsm-args"
    "$directory/WindowSwitcher.sh"
    test -f "$TMPDIR/clients"
  done

  deferred='Wallpaper deferred until UWSM graphical-session.target is active.'
  message=$(${lib.getExe locale} text -- "$deferred")
  test "$message" != "$deferred"
  test "$("$scripts/Wallpaper.sh")" = "$message"
  GRAPHICAL_READY=1 "$scripts/Wallpaper.sh"
  grep -Fx restore "$TMPDIR/theme-args"
  "$scripts/WallpaperDaemon.sh"
  test -f "$TMPDIR/wallpaper-daemon"

  if env -u XDG_RUNTIME_DIR "$scripts/SessionStartup.sh" 2>"$TMPDIR/session-error"; then
    exit 1
  fi
  grep -F 'Run inside Hyprland' "$TMPDIR/session-error"
  ${lib.getExe' pkgs.util-linux "flock"} -o "$XDG_RUNTIME_DIR/hyprixe-clipboard.lock" \
    "$scripts/ClipboardWatcher.sh"

  status=0
  "$scripts/ScreenShot.sh" --invalid 2>"$TMPDIR/screenshot-error" || status=$?
  test "$status" = 2
  grep -F 'Utilisation' "$TMPDIR/screenshot-error"
  "$scripts/LockScreen.sh"
  grep -F '<i>Mot de passe…</i>' "$(tail -n1 "$TMPDIR/uwsm-args")"
  touch "$out"
''
