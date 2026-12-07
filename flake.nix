{
  description = "Hyprixe NixOS profile";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    home-manager = {
      url = "github:nix-community/home-manager/release-26.05";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      home-manager,
    }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      desktopPackages = import ./profiles/nixos/packages { inherit pkgs; };
      tests = import ./profiles/nixos/tests {
        inherit nixpkgs home-manager system;
        hyprixe = self;
      };
    in
    {
      nixosModules.default = import ./profiles/nixos/modules/system.nix;
      homeManagerModules.default = import ./profiles/nixos/modules/home.nix;

      checks.${system} = tests.checks;
      packages.${system} = desktopPackages // {
        session-vm = tests.sessionVM;
        cursor-vm = tests.cursorVM;
      };
      devShells.${system}.default = pkgs.mkShell {
        FONTCONFIG_FILE = pkgs.makeFontsConf { fontDirectories = [ pkgs.jetbrains-mono ]; };
        packages = with pkgs; [
          (python3.withPackages (ps: [ ps.pillow ps.pygobject3 ]))
          bash
          coreutils
          diffutils
          findutils
          gawk
          gettext
          gitMinimal
          gnugrep
          gnused
          jq
          lua5_4
          procps
          shellcheck
          util-linux
          gobject-introspection
          gtk3
          hyprland
          kitty
          desktopPackages.rofi
          desktopPackages.wallust
          desktopPackages.waybar
        ];
      };
    };
}
