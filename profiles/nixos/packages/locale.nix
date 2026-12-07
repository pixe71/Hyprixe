{ pkgs }:

let
  package = pkgs.runCommand "hyprixe-locale" {
    nativeBuildInputs = [ pkgs.python3 pkgs.makeWrapper ];
    meta.mainProgram = "hyprixe-i18n";
    passthru.shell = "${package}/share/hyprixe/locale/i18n.sh";
  } ''
    root="$out/share/hyprixe/locale"
    mkdir -p "$root"
    install -m644 ${../../../common/locale}/{hyprixe_i18n,surfaces}.py "$root/"
    install -m644 ${../../../common/config/hypr/scripts/i18n.sh} "$root/i18n.sh"
    # Also work for session services without the Home Manager profile in PATH.
    substituteInPlace "$root/i18n.sh" --replace-fail 'hyprixe-i18n' "$out/bin/hyprixe-i18n"
    PYTHONPATH=${../../../common/locale} python3 -B - "$root" <<'PY'
    from pathlib import Path
    import sys
    from catalogs import compiled
    for relative, data in compiled():
        path = Path(sys.argv[1]) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    PY
    makeWrapper ${pkgs.lib.getExe pkgs.python3} "$out/bin/hyprixe-i18n" \
      --add-flags "-B ${../../../common/local/bin/hyprixe-i18n}" --set HYPRIXE_LOCALE_DIR "$root"
  '';
in
package
