{ lib, pkgs }:

let
  env = lib.splitString "\n" (builtins.readFile ../../../common/config/hypr/lua/env.lua);
  value = variable:
    lib.head (lib.findFirst (match: match != null)
      (throw "Hyprixe: missing ${variable} in the Core Hyprland environment")
      (map (builtins.match ''hl\.env\("${variable}", "([^"]+)"\)'') env));
in
{
  name = value "XCURSOR_THEME";
  size = lib.toInt (value "XCURSOR_SIZE");
  package = pkgs.kdePackages.breeze;

  # Hyprland and libwayland-cursor combine same-name themes from multiple
  # search roots. Both sessions use one source for the theme and its fallback.
  mkIcons = cursor:
    let theme = "${cursor.package}/share/icons/${cursor.name}";
    in pkgs.linkFarm "hyprixe-cursor-icons" (
      [ { name = cursor.name; path = theme; } ]
      ++ lib.optional (cursor.name != "default") { name = "default"; path = theme; }
    );
}
