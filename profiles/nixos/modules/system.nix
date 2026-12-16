{ config, lib, pkgs, ... }:

{
  imports = [ ./sddm.nix ];

  options.programs.hyprixe = {
    enable = lib.mkEnableOption "the Hyprixe Hyprland session";
    power.nativeChargeThresholds = lib.mkEnableOption "Polkit-authorized battery charge threshold editing for batteries without another threshold manager";
  };

  config = lib.mkIf config.programs.hyprixe.enable {
    programs.hyprland = {
      enable = true;
      withUWSM = true;
    };
    # programs.hyprlock.enable would also start NixOS's Hypridle unit.
    security.pam.services.hyprlock = { };

    environment.systemPackages = lib.mkIf config.programs.hyprixe.power.nativeChargeThresholds [
      (pkgs.writeShellScriptBin "hyprixe-charge-thresholds" ''
        exec ${pkgs.python3}/bin/python3 -I ${../../../common/local/share/hyprixe/power/power_thresholds.py} "$@"
      '')
    ];
  };
}
