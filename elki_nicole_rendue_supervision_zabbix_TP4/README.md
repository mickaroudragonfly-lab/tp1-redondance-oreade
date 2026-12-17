# Projet J4 : mettre OréadeTrack en exploitation (lots 1 à 4)

Module : Architecture de systèmes répartis (BTC2), jours 4 et 5.

## Environnement

- Supervision : Zabbix 7.0 sur `adm` (MariaDB, frontend nginx sur le port 8080, `zabbix-agent2`).
- Agents : déployés sur `n1` et `n2` par le rôle Ansible `monitoring` du dépôt `oreade-infra`.
- Service supervisé : le cluster Pacemaker `oreade-ha` des TP2 et TP3 (VIP 192.168.56.100).

Le dossier `oreade-infra/` est une copie du dépôt du contrôleur, sans `.git`. Il ne contient ni mot de passe en clair ni fichier de mot de passe vault.

## Livrables

| Lot | Livrable | Fichier |
|---|---|---|
| 1 | Installation du serveur : services, ports en écoute, frontend | `oreade-infra/rendu/tp4-install.txt` |
| 2 | Rôle Ansible `monitoring` (agent 2, UserParameters cluster) | `oreade-infra/roles/monitoring/` |
| 2 | Idempotence (`changed=0`) et `zabbix_get` sur n1 et n2 | `oreade-infra/rendu/tp4-agents.txt` |
| 3 | Éléments, 3 déclencheurs, notification, tableau de bord (provisionnés par l'API) | `oreade-infra/tools/zabbix-provision.py` |
| 3 | Alertes PROBLEM / RESOLVED reçues pendant deux pannes provoquées | `oreade-infra/rendu/tp4-alerts.log` |
| 3 | Réponses aux questions | `oreade-infra/rendu/tp4-reponses.md` |
| 4 | Mon contrôle : détection d'une bascule de la VIP, avec la preuve | `oreade-infra/rendu/projet-controle.md` |
| 4 | Runbook d'astreinte, une fiche par déclencheur | `oreade-infra/rendu/projet-runbook.md` |
| Bonus | Configuration Zabbix as code par l'API | `oreade-infra/rendu/bonus.md` |
| | Historique du dépôt | `git-log.txt` |

## Captures (`oreade-infra/rendu/captures/`)

| Fichier | Contenu |
|---|---|
| `01-latest-data.png` | Valeurs remontées : VIP joignable, temps de réponse, nœuds Online, porteur de la VIP, état nginx |
| `02-declencheurs.png` | Les 4 déclencheurs : VIP indisponible, cluster dégradé, split-brain, bascule (mon contrôle) |
| `03-dashboard-panne.png` | Tableau de bord « Oreade - Exploitation » pendant la panne (`pcs resource disable oreade_web`) |
| `04-problems-panne.png` | Problèmes ouverts pendant la panne |
| `05-problems-resolus.png` | Les mêmes problèmes passés en RESOLVED après `pcs resource enable oreade_web` |

## Résultats

- Panne à 21:00:47 : alerte « VIP indisponible » à 21:01:42, soit 55 s, ce qui correspond à deux sondes ratées de suite.
- Retour du service à 21:03:10 : RESOLVED à 21:03:13 (split-brain) et à 21:03:39 (VIP).
- Pendant une bascule normale, le déclencheur split-brain ne se lève plus : il exige deux mesures consécutives anormales. Avant cette correction, il donnait un faux positif d'une seconde.

## Hors de ce rendu

Les lots 5 et 6 (incidents ORE-2041, 2042 et 2043, puis le post-mortem) se font le jour 5, quand le formateur provoque lui-même les pannes. Ils seront ajoutés ensuite.
