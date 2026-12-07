# Internationalisation

Hyprixe utilise la langue de la session sur Debian et NixOS. L’anglais
(`en`) est la langue source et sert de repli. Le français (`fr`),
l’espagnol (`es`) et l’allemand (`de`) utilisent des catalogues GNU gettext.

## Langue de la session

`LC_ALL`, puis `LC_MESSAGES`, puis `LANG` déterminent la locale des messages.
Pour une locale ordinaire, `LANGUAGE` permet d’indiquer une liste de langues
par ordre de préférence, par exemple `fr_CA:fr:en`. Les locales explicites
`C`, `C.UTF-8` et `POSIX` sélectionnent la langue source. Hyprixe cherche d’abord la
variante régionale exacte, puis la langue de base. Ainsi `fr_CA.UTF-8`
et `fr_FR.UTF-8` utilisent `fr` si elles n’ont pas leur propre catalogue.
Un message sans traduction utilise le texte anglais après épuisement de la
liste de préférences.

Les nouveaux processus lisent leur environnement au lancement. Pour appliquer
une nouvelle langue à tout le bureau, reconnectez-vous à la session. UWSM
transmet les variables de langue définies aux services de la session, dont
Waybar et le worker de projection. Hyprixe ne change aucun réglage régional
du système. La page de connexion SDDM suit la locale de son greeter Qt,
disponible avant le choix de l’utilisateur. Le formatage natif des dates
continue de suivre les réglages régionaux de l’application.

## Audit des textes

| Surface | Origine et intégration |
| --- | --- |
| Gestionnaire réseau et éditeur IP | Les libellés, aides, états et erreurs du panneau GTK utilisent gettext. Les compteurs utilisent les pluriels du catalogue. |
| Projection et confirmations Rofi | Le worker traduit les modes, listes, questions et notifications. Le patch Rofi reçoit les libellés du décompte et conserve le délai monotone existant. |
| Lanceur, fenêtres, calculatrice, presse-papiers | Une petite surcouche Rasi localise les libellés au lancement. Les dispositions, raccourcis et thèmes restent ceux de Hyprixe. |
| Waybar et luminosité | Un adaptateur traduit les formats Hyprixe depuis le JSON. Les infobulles de température et le panneau de luminosité utilisent gettext. |
| Verrouillage, menu de session et captures | Les adaptateurs préparent le texte de Hyprlock et Wlogout dans le répertoire d’exécution XDG. Les scripts traduisent les messages et notifications, y compris les décomptes de capture. |
| Thème et fond d’écran | Les commandes, états, avertissements et erreurs affichés par les outils Hyprixe utilisent le même catalogue. |
| Raccourcis Hyprland | Lua charge les descriptions localisées. Les accords de touches et préfixes utilisés par le diagnostic gardent leur forme stable. |
| Installation Debian et connexion SDDM | Les messages de déploiement sont dans le catalogue. Le thème SDDM utilise `qsTr` et des fichiers Qt `QM` dérivés des mêmes PO. |

Les noms de programmes, SSID, identifiants de profil, chemins et données
renvoyées par le système restent tels que fournis. Rofi, GTK, Waybar,
NetworkManager, Polkit et les autres composants externes gèrent leur propre
texte avec leurs traductions et leurs locales installées. Waybar peut aussi
charger directement un fichier personnel JSONC ou à inclusions, selon ses
propres règles.

## Catalogues et installation

`common/locale/hyprixe.pot` recense les messages avec leurs références aux
fichiers sources. Les fichiers `fr.po`, `es.po` et `de.po` contiennent les
traductions. Le programme utilise le texte source pour l’anglais, sans
catalogue anglais distinct.

Debian compile les PO et installe les MO et les adaptateurs sous
`${XDG_DATA_HOME:-$HOME/.local/share}/hyprixe/locale`. Home Manager installe
les mêmes ressources depuis le Nix Store et leur donne un emplacement XDG.
Les configurations générées au lancement vivent sous `XDG_RUNTIME_DIR`.
L’installation complète Debian reconstruit Rofi si le binaire installé ne
comprend pas les libellés localisés du décompte.

## Contribuer

1. Écrivez le message source en anglais. Utilisez `_()` en Python, `hx`
   en Bash et en Lua, et `qsTr()` en QML. Ajoutez les nouvelles clés de
   configuration statique dans l’adaptateur concerné.
2. Gardez les variables nommées dans le message entier, par exemple
   `{path}`. Conservez leurs formats, ainsi que les variables propres aux
   composants comme `$ATTEMPTS`. Utilisez `ngettext()` ou `hx_count` pour
   une quantité.
3. Actualisez le modèle et les PO, puis renseignez les traductions. Lisez
   les références des messages pour choisir la traduction adaptée au contexte.
4. Lancez les contrôles de complétude, de variables et de syntaxe. GNU
   `msgfmt` est également utilisé pour vérifier les formats lorsqu’il est disponible.

```bash
python3 -B scripts/i18n.py extract
python3 -B scripts/i18n.py update
python3 -B scripts/i18n.py compile
python3 -B scripts/i18n.py check
python3 -B -m unittest discover -s tests -p test_i18n.py
```

Pour ajouter l’italien, créez son PO et renseignez ses traductions.

```bash
python3 -B scripts/i18n.py add-language it --plural-forms 'nplurals=2; plural=(n != 1);'
```

Les profils découvrent les nouveaux catalogues automatiquement. La CI
exécute les contrôles du catalogue et les tests de repli. Sur NixOS,
`nix build .#checks.x86_64-linux.localization` vérifie également le paquet.

Dans une session Wayland de test, vous pouvez ouvrir le panneau GTK avec un
backend simulé, sans toucher au réseau de la machine.

```bash
LANGUAGE=de_DE LANG=de_DE.UTF-8 python3 -B tests/network_gui_smoke.py
```
