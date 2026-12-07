# Règles de contribution à Hyprixe

Ces règles s’appliquent à toute nouvelle fonctionnalité de Hyprixe.

## Internationalisation obligatoire

- Internationaliser toute chaîne visible par l’utilisateur qui est ajoutée ou modifiée. Cela inclut les libellés, les aides, les infobulles, les descriptions des raccourcis, les notifications, les erreurs, les confirmations et les compteurs.
- Écrire les messages source en anglais (`en`). Le texte anglais sert aussi de repli lorsque la langue est indisponible ou qu’une traduction manque. Fournir les traductions en français (`fr`), en espagnol (`es`) et en allemand (`de`) dans la même contribution que la fonctionnalité.
- Réutiliser GNU gettext, les catalogues et les adaptateurs existants dans `common/locale/`. Employer les interfaces de traduction du composant concerné. Préserver les variables de formatage et utiliser les formes plurielles du catalogue pour les quantités. Conserver tels quels les commandes, les identifiants techniques, les SSID et les chemins.
- Mettre à jour `common/locale/hyprixe.pot` et les catalogues PO concernés lorsque les messages changent. Renseigner les traductions, compiler les catalogues et exécuter les contrôles de complétude, de syntaxe et de formatage avec les outils du projet.

```bash
python3 -B scripts/i18n.py extract
python3 -B scripts/i18n.py update
python3 -B scripts/i18n.py compile
python3 -B scripts/i18n.py check
python3 -B -m unittest discover -s tests -p test_i18n.py
```

Pour chaque interface graphique touchée, vérifier le rendu en anglais, français, espagnol et allemand. Contrôler que les libellés restent lisibles et que les textes longs ou dynamiques ne débordent pas, ne sont pas tronqués et ne masquent aucun contrôle.

[Guide d’internationalisation](docs/wiki/Internationalization.md)

## Architecture Core + Profiles

- Centraliser la logique et les ressources communes dans `common/`, y compris les traductions. Réserver `profiles/` à l’intégration propre à chaque distribution et réutiliser les composants communs dans les deux profils.
- Maintenir la compatibilité avec Debian et NixOS. Vérifier la fonctionnalité et son déploiement avec les contrôles pertinents de chaque profil.

[Architecture de Hyprixe](docs/wiki/Architecture.md)
