# Projet J5 : diagnostiquer trois incidents et rendre compte (lots 5 et 6)

Module : Architecture de systèmes répartis (BTC2), jour 5. Ce rendu fait suite à `elki_nicole_rendue_supervision_zabbix_TP4` (lots 1 à 4).

Le dossier `oreade-infra/` est l'état final du dépôt du contrôleur, sans `.git`. Il contient :
- `config/`, produit par `collecter-rendu.sh`, avec les mots de passe masqués ;
- `livraison/projet-elki-nicole.zip`, l'archive demandée.

Le script ne signale **aucun fichier manquant**.

## Les trois incidents

Les pannes ont été injectées par l'étudiant lui-même, sur consigne du formateur. Chaque fiche suit les 7 étapes et a été déposée dans `rendu/` **avant** la correction. L'heure de dépôt figure dans la fiche.

| Ticket | Cause trouvée | Couche | Correction | Détecté par Zabbix ? |
|---|---|---|---|---|
| [ORE-2041](oreade-infra/rendu/tp5-ORE-2041.md) « en panne mais tout est vert » | processus nginx gelés (SIGSTOP) sur n1 : systemd et Pacemaker disent `active`/`Started` | Service local | `pkill -CONT -x nginx` | **Non**, d'où l'ajout d'une sonde HTTP `/health` (code 200 en moins de 3 s), qui détecte la même panne en 42 s |
| [ORE-2042](oreade-infra/rendu/tp5-ORE-2042.md) split-brain | règles nftables sur n2 qui jettent l'UDP 5405 (Corosync) ; ni fencing ni arbitre | Transport réseau, puis quorum | suppression des 2 règles. Pacemaker revient seul à une seule VIP, **sans redémarrer de VM** | **Oui** : « cluster dégradé » à +24 s, « split-brain » à +50 s |
| [ORE-2043](oreade-infra/rendu/tp5-ORE-2043.md) « un coup sur deux » | dérive manuelle de `/etc/nginx/sites-available/oreade` sur n1 (répartition sur un serveur amont absent, donc 502 une fois sur deux) | Conformité | `ansible-playbook site.yml --limit n1`, puis **`--check` propre** (`changed=0` sur n1 et n2) | **Non**, d'où l'ajout d'une sonde sur `/` et du déclencheur « erreurs intermittentes », qui détecte la même panne en 46 s |

## Post-mortem

[tp5-postmortem-ORE-2042.md](oreade-infra/rendu/tp5-postmortem-ORE-2042.md) suit les 8 sections demandées :
- une chronologie de 20 lignes, chacune avec sa source (`journalctl`, `alerts.log`, sortie conservée) ;
- la cause déclenchante distinguée de la cause racine, avec cinq pourquoi sur cinq niveaux ;
- 7 actions correctives, dont 2 non techniques.

## Ce qui a changé dans le dépôt pendant le jour 5

- `rendu/projet-runbook.md` :
  - deux fiches ajoutées, une pour chaque nouveau déclencheur ;
  - les fiches « VIP indisponible », « Cluster dégradé » et « Split-brain » complétées avec ce que les incidents ont appris ;
  - une nouvelle règle générale : vérifier avec `--check --diff` avant toute édition à la main.
- `tools/zabbix-provision.py` : les deux sondes HTTP et leurs déclencheurs sont dans le code (6 déclencheurs au total), et le script se rejoue sans erreur.

## État final du lab

- `pcs status` : `Online: [ n1 n2 ]`, groupe démarré sur n1, aucun compteur d'échec.
- Une seule MAC pour la VIP, et `/health` répond `ok`.
- `ansible-playbook site.yml --check` : `changed=0` sur les deux nœuds.
- Le pare-feu (`nft`) est vide sur n1 et n2.

Voir `oreade-infra/config/`.

Historique du dépôt : `git-log.txt`.
