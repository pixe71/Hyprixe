# Réseau

Cliquez sur l’icône réseau de Waybar, appuyez sur **SUPER + N** ou lancez
`hyprixe-network`. Une seule fenêtre s’ouvre par session graphique. Avec
layer-shell, elle se place sous la barre sur l’écran du pointeur. **Tab**,
les flèches et **Entrée** permettent de naviguer et **Échap** ferme le panneau.

- L’interrupteur **Wi-Fi** agit sur la radio de NetworkManager. Avec plusieurs
  adaptateurs, le sélecteur choisit l’interface utilisée pour la recherche et la
  connexion. Le bouton d’actualisation relance une recherche.
- La liste regroupe les points d’accès qui annoncent le même SSID et la même
  sécurité. Elle affiche leur meilleur signal et privilégie un point d’accès
  compatible lorsqu’un profil existe. Le réseau actif apparaît au-dessus.
- Sélectionnez un réseau pour le rejoindre. Pour un réseau masqué, renseignez
  aussi son SSID et sa sécurité. Le champ de mot de passe est masqué par défaut.
  Les profils existants sont réutilisés et NetworkManager fournit leurs secrets.
- **Enregistrés** permet de consulter, réactiver ou oublier un profil Wi-Fi.
  NetworkManager gère la reconnexion automatique selon chaque profil.
  Un nouveau profil coché **Enregistrer** est conservé après une connexion
  réussie. En cas d’échec d’authentification avec un profil personnel existant,
  **Réessayer** permet une tentative temporaire avec un autre mot de passe.
- **Détails** affiche l’état de chaque interface, les adresses IPv4 et IPv6,
  l’adresse MAC et, selon l’interface, le signal Wi-Fi ou l’état du câble.

## Modifier un profil IP

Dans **Détails**, cliquez sur **Modifier** à côté d’une interface Wi-Fi ou
Ethernet gérée par NetworkManager. Sélectionnez le profil si plusieurs sont
disponibles. L’éditeur affiche les paramètres enregistrés, tandis que
**Détails** affiche les adresses effectivement utilisées.

- **IPv4** propose DHCP et l’adressage manuel. En mode manuel, saisissez
  l’adresse, le préfixe CIDR ou le masque décimal, et la passerelle si
  nécessaire. Le panneau affiche la correspondance entre masque et préfixe.
- En mode automatique, vous pouvez saisir des DNS personnalisés sans
  quitter DHCP. **Ignorer les DNS automatiques** utilise uniquement les DNS
  indiqués pour cette famille d’adresses. Laissez cette case décochée pour
  ajouter les DNS personnalisés à ceux du réseau.
- **IPv6** propose les modes automatique, manuel et désactivé. En mode
  manuel, saisissez l’adresse, le préfixe, la passerelle et les DNS selon la
  configuration du réseau. Les adresses secondaires du profil sont
  conservées si vous restez en mode manuel.
- **Connexion automatique** règle le comportement du profil pour les
  prochaines connexions. **Annuler** quitte l’éditeur sans appliquer les
  valeurs saisies.

Sur un profil actif, **Appliquer** teste les changements IP sur son
interface. **Conserver** les enregistre pendant les 30 secondes affichées.
**Restaurer**, la fermeture de la fenêtre ou l’expiration annulent l’aperçu.
NetworkManager garde le checkpoint et déclenche la restauration même si le
panneau a quitté. Le compte à rebours reste valable sur un réseau local
isolé, sans vérification d’accès à Internet. Un changement de connexion
automatique seul, ou la modification d’un profil inactif, s’enregistre
directement.

L’opération peut demander une autorisation Polkit. Les profils externes à
NetworkManager et les profils temporaires restent hors de l’éditeur. Pour
tester un profil actif sur plusieurs interfaces, utilisez les outils
NetworkManager adaptés à cette configuration.

## Backend et installation

Le panneau utilise libnm et respecte les permissions NetworkManager et
Polkit. NetworkManager reçoit les mots de passe via D-Bus et gère leur
stockage. Les réseaux ouverts, WPA/WPA2 personnels, WPA3 personnels et OWE
peuvent être ajoutés depuis le panneau. Pour WEP ou 802.1X, utilisez un
profil déjà configuré dans NetworkManager. Un profil qui délègue ses
secrets à un trousseau utilise l’agent de secrets de la session.

Sur Debian, l’installation du profil fournit NetworkManager et la
bibliothèque `gir1.2-nm-1.0`. Sur NixOS, le profil Home Manager fournit
le client graphique et libnm. L’hôte choisit son gestionnaire réseau et
peut activer `networking.networkmanager.enable` selon sa configuration.
Si le service est absent ou si aucun adaptateur Wi-Fi n’est disponible,
le panneau affiche l’état correspondant. Les interfaces gérées par un
autre service restent sous le contrôle de ce service.

Le panneau recharge les couleurs Wallust dans la fenêtre ouverte. La
palette Frosted Glass sert de secours si le thème dynamique est désactivé
ou indisponible.

Depuis le dépôt, `python3 -B -m unittest discover -s tests -p test_network.py`
exécute les tests du modèle et du backend. Dans une session Wayland,
`python3 -B tests/network_gui_smoke.py` vérifie le panneau GTK avec des
réseaux simulés et sans modifier les connexions de la machine.
