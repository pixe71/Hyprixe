# Bluetooth

Cliquez sur l’icône Bluetooth de Waybar, utilisez **SUPER + B** ou lancez
`hyprixe-bluetooth` dans la session graphique. Une seule fenêtre s’ouvre par session.
Sous Hyprland, le panneau s’ancre près de la barre sur l’écran du pointeur.
Utilisez **Tab** et **Entrée** pour naviguer, puis **Échap** pour annuler une
demande, revenir à la liste ou fermer le panneau.

![Panneau Bluetooth, détails d’un casque et confirmation d’appairage en français](../screenshots/bluetooth-panel.png)

## Utiliser le panneau

1. Sélectionnez votre adaptateur et activez le Bluetooth. Vous pouvez régler
   indépendamment sa visibilité et l’autorisation des demandes d’appairage entrantes.
2. Cliquez sur **Rechercher des appareils**. La recherche dure vingt secondes
   et peut être arrêtée. La liste se met à jour lorsque BlueZ détecte un changement.
3. Ouvrez les détails d’un appareil. Vous pouvez l’appairer, le connecter,
   le déconnecter, lui faire confiance ou supprimer son appairage. La suppression
   demande une confirmation. Appairer un appareil ne lui accorde pas
   automatiquement le statut de confiance.

Le panneau indique l’adresse MAC, le type d’appareil, son état, ses services,
la batterie et la puissance du signal lorsque BlueZ fournit ces données.
Les UUID des services inconnus sont affichés tels quels. L’adaptateur peut
cesser d’être visible à l’issue du délai configuré par BlueZ.

## Appairage et autorisations

Comparez la clé numérique sur les deux appareils avant de confirmer. Selon
l’appareil, Hyprixe peut demander un PIN ou une clé numérique, afficher un code à
saisir sur l’appareil, ou demander une autorisation d’appairage ou de service.
Les demandes gérées par Hyprixe expirent après 45 secondes au plus. BlueZ peut
les annuler avant ce délai.

Hyprixe enregistre son agent le temps d’un appairage ou d’une connexion. BlueZ
peut utiliser temporairement le premier agent enregistré en l’absence d’agent
par défaut. L’agent Hyprixe refuse les demandes qui ne correspondent pas à
l’opération lancée par l’utilisateur. La découverte utilise une session dédiée.
Changer d’adaptateur, arrêter la recherche ou fermer le panneau libère
uniquement sa propre session.
La fermeture retire aussi l’agent. Le panneau se resynchronise quand BlueZ
redémarre ou quand un adaptateur disparaît.

Le panneau s’exécute sous le compte de la session. Sous Debian, BlueZ fait
partie des dépendances du profil. Sous NixOS, l’hôte choisit d’activer ou non
le service via `hardware.bluetooth.enable`. Si le service est absent, si un
adaptateur est bloqué ou si les droits sont insuffisants, le panneau indique
l’état renvoyé par le système.

## Audio

Les services annoncés par un casque, des écouteurs ou une enceinte permettent
d’identifier des profils tels qu’A2DP, HFP et HSP. Les profils réellement
disponibles et le profil actif dépendent du périphérique audio créé par
PipeWire et géré par WirePlumber. Une intégration pourrait retrouver ce
périphérique par son adresse Bluetooth, lire les paramètres PipeWire
`EnumProfile` et `Profile`, puis appliquer l’index choisi explicitement.
`wpctl set-profile` accepte déjà un identifiant de périphérique PipeWire
et un index. Le choix du profil actif se fait dans l’outil audio de la session.
[Gestion des profils dans WirePlumber](https://pipewire.pages.freedesktop.org/wireplumber/man/wpctl.html)

## Vérification

Les tests automatisés démarrent un bus D-Bus privé avec un service simulé.
Ils couvrent les transitions de BlueZ et les demandes Agent1 sans toucher aux
adaptateurs de la machine.

```bash
python3 -B -m unittest discover -s tests -p test_bluetooth.py
python3 -B scripts/i18n.py check
```

Le test graphique utilise des appareils simulés et capture le vrai panneau
GTK avec `grim`. Exécutez-le depuis une session Wayland de test avec
GTK 3, GtkLayerShell et `dbus-daemon`.

```bash
LANGUAGE=fr LANG=fr_FR.UTF-8 python3 -B tests/bluetooth_gui_smoke.py /tmp/hyprixe-bluetooth-fr
```

Le test natif peut être exécuté par un utilisateur ordinaire dans une VM
jetable qui exécute BlueZ avec deux contrôleurs `btvirt -l2`, sans adaptateur
physique présenté à la VM. Il modifie temporairement l’état des deux
contrôleurs, vérifie que les découvertes de deux clients restent indépendantes
et exerce les commandes de confiance et de suppression sur un appareil virtuel.

```bash
python3 -B tests/bluetooth_bluez_smoke.py --isolated-vhci
```
