{ pkgs }:

pkgs.runCommand "hyprixe-locale" {
  nativeBuildInputs = [ pkgs.python3 pkgs.makeWrapper ];
  meta.mainProgram = "hyprixe-i18n";
} ''
  root="$out/share/hyprixe/locale"
  mkdir -p "$root"
  install -m644 ${../../../common/locale}/{hyprixe_i18n,surfaces}.py "$root/"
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
''
