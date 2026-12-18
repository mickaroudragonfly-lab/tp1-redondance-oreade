# Post-mortem : ORE-2042, split-brain du cluster oreade-ha

- **Date** : vendredi 18 décembre 2026.
- **Rédaction** : équipe d'exploitation OréadeTrack (astreinte).
- **Statut** : résolu.

Ce post-mortem est **sans coupable**. Il décrit ce que le système a permis, pas qui a fait quoi.

## 1. Résumé

- Une règle de pare-feu ajoutée sur n2 a coupé le dialogue Corosync entre les deux serveurs.
- Chaque nœud s'est cru seul. Sans fencing, et avec un quorum à deux nœuds qui reste acquis à un nœud seul, n2 a démarré une seconde copie du site et de la VIP.
- Pendant 2 min 44 s, deux serveurs ont répondu pour la même adresse. Le retrait de la règle a suffi à ce que Pacemaker revienne de lui-même à une seule copie, sans redémarrer de VM.

## 2. Impact

| | |
|---|---|
| **Durée** | Split-brain de 10:27:24 à 10:30:08 (**2 min 44 s**), suivi d'une coupure franche d'environ **6 s** (10:30:08 → 10:30:14) pendant la remise en ordre |
| **Périmètre** | Tous les clients de la VIP 192.168.56.100 |
| **Visibilité client** | Le site a **toujours répondu**, mais depuis n1 ou n2 selon le cache ARP du client (mesuré : `X-Served-By` alterne). Aucune écriture n'a eu lieu pendant la fenêtre. En production, des dépôts dans `uploads/` auraient été répartis sur deux disques : **données incohérentes**, sans réconciliation possible |
| **Données** | Aucune perte constatée (pas d'écriture pendant l'incident) |

## 3. Chronologie (heure de Paris)

Chaque ligne indique sa source.

| Heure | Événement | Source |
|---|---|---|
| 10:27:16 | Deux règles `drop` sur l'UDP 5405 de et vers 192.168.56.11 sont créées sur n2 (table `inet maint`). **Cause déclenchante.** | `lab/injections.log` (`date` de l'injection) ; `nft -a list ruleset` sur n2 : handles 3 et 4 |
| 10:27:17 | n1 : `[KNET] link: host: 2 link: 0 is down` | `journalctl -u corosync` sur n1 |
| 10:27:18 | n2 : `[KNET] link: host: 1 link: 0 is down` | `journalctl -u corosync` sur n2 |
| 10:27:23 | n1 et n2 : `A new membership was formed. Members left: …`, chacun devient seul membre, toujours `Quorate` | `journalctl -u corosync` (n1, n2) ; `corosync-quorumtool -s` : 1 vote, flags `2Node` |
| 10:27:23 | n2 : `warning: Stonith/shutdown of node n1 was not expected`. Aucun fencing n'est tenté (`stonith-enabled: false`) | `journalctl -u pacemaker` sur n2 ; `pcs property config` |
| 10:27:24 | n2 : `Actions: Start oreade_vip (n2)`, `Start oreade_nginx (n2)`. IPaddr2 ajoute 192.168.56.100 et envoie des ARP gratuits. **Début du split-brain.** | `journalctl` sur n2 (pacemaker-schedulerd, IPaddr2) |
| 10:27:41 | Zabbix PROBLEM `Cluster oreade-ha degrade : un seul noeud Online` (Haut) | `/var/log/zabbix/alerts.log` |
| 10:27:44 | Zabbix PROBLEM `Bascule de la VIP OreadeTrack dans la fenetre 12h` (Avertissement) | `alerts.log` |
| 10:28:14 | Zabbix PROBLEM `Split-brain suspecte : VIP portee par 0 ou 2 noeuds` (Désastre) | `alerts.log` |
| 10:28:23 | Constat client : `X-Served-By` alterne n1/n2, et `arping` voit 2 MAC (`08:00:27:01:6D:BE`, `08:00:27:32:5D:1E`) | Sortie conservée dans `tp5-ORE-2042.md` §1 |
| 10:28:42 → 10:28:48 | Trois points de vue : n1 voit `Online: [ n1 ]`, n2 voit `Online: [ n2 ]`, chacun porte le groupe | `pcs status`, `corosync-cfgtool -s` (fiche §3) |
| 10:29:03 → 10:29:16 | Ping n1↔n2 à 0 % de perte. `tcpdump udp 5405` : paquets de n1 vers n2 seulement. Règles `drop` trouvées dans `nft` de n2, rien sur n1 | Sorties de la fiche §3 |
| 10:29:59 | Fiche d'incident déposée dans `rendu/`, avant toute correction | Horodatage de la commande `install`. Commit `5c734b7` |
| 10:30:00 | Correction : `nft delete rule inet maint input handle 3`, puis `output handle 4`, puis `nft delete table inet maint` | Sortie de commande (fiche §7) |
| 10:30:03 | `A new membership (1.4e) was formed. Members joined: 1` | `journalctl -u corosync` sur n2 |
| 10:30:04 | `oreade_vip might be active on 2 nodes (attempting recovery)`. Décision : regrouper sur n1 | `journalctl -u pacemaker` sur n2 |
| 10:30:08 | Arrêt des deux copies, sur n1 et sur n2. **Fin du split-brain, début de la coupure** | `Result of stop operation … ok` (n1, n2) |
| 10:30:10 / 10:30:14 | VIP puis nginx redémarrés sur n1. **Fin de la coupure** | `Result of start operation … ok` sur n1 |
| 10:30:12 / 10:30:14 | Zabbix RESOLVED `Cluster degrade` (durée 2 min 31 s), puis `Split-brain` (2 min 0 s) | `alerts.log` |
| 10:31:30 | Vérification : une seule MAC, `X-Served-By: n1` ×4, quorum à 2 votes, `nft` vide sur les deux nœuds, aucun failcount | Fiche §7 |

## 4. Cause racine

**Cause déclenchante** : l'ajout, sur n2, de règles nftables qui jettent l'UDP 5405 entre n2 et n1. Ces règles ont été ajoutées à la main, hors du code Ansible.

**Cinq pourquoi** :
1. **Pourquoi deux serveurs portaient-ils la VIP ?** Parce que n2 a démarré le groupe `oreade_web` alors qu'il tournait déjà sur n1.
2. **Pourquoi n2 l'a-t-il démarré ?** Parce qu'il voyait n1 `OFFLINE` tout en restant `Quorate`. Avec `two_node: 1`, un nœud seul garde le quorum, et `no-quorum-policy=ignore` n'aurait de toute façon rien arrêté.
3. **Pourquoi n2 voyait-il n1 hors ligne, alors que n1 tournait et répondait au ping ?** Parce que le seul lien Corosync (un anneau unique, sur l'UDP 5405 et sur le même réseau que les clients) était filtré. Rien ne permet à un nœud de distinguer « mon pair est mort » de « je ne l'entends plus ».
4. **Pourquoi personne n'a empêché la double activation ?** Parce que le fencing est désactivé (`stonith-enabled=false`) et qu'il n'y a pas d'arbitre externe (qdevice). Le cluster n'a aucun moyen de garantir que l'autre copie est arrêtée avant d'en démarrer une.
5. **Pourquoi le cluster est-il dans cette configuration, et pourquoi une règle de pare-feu a-t-elle pu apparaître sans contrôle ?**
   - Les réglages du TP2 (pas de fencing, quorum ignoré) ont été pris comme un choix de laboratoire, puis conservés sans revue avant la mise en exploitation.
   - Le pare-feu des nœuds n'est pas décrit dans le dépôt Ansible : une modification locale n'est ni revue, ni versionnée, ni détectée par `--check`.

**Cause racine** : une architecture à deux nœuds **sans fencing ni arbitre**, qui ne peut pas refuser de démarrer une seconde copie. À cela s'ajoute l'**absence de gestion par le code et de revue** pour les changements réseau des nœuds du cluster. La règle de pare-feu n'est que l'élément qui a révélé ce défaut. Une panne de commutateur ou de carte réseau aurait produit le même résultat.

## 5. Détection

- **Par quoi** : Zabbix, depuis adm, extérieur au cluster.
- **Ce qui est arrivé, dans l'ordre** :
  - « Cluster dégradé » à 10:27:41, soit +24 s après la coupure du lien ;
  - mon contrôle « Bascule » à 10:27:44 ;
  - « Split-brain » à 10:28:14, soit **+50 s** après le démarrage de la seconde VIP.
- **Avant les utilisateurs ?** Oui : aucun utilisateur n'a signalé l'incident. Il était d'ailleurs peu visible pour eux, puisque le site répondait.
- **Pourquoi l'alerte split-brain arrive en dernier** : elle exige deux mesures consécutives anormales, à 30 s d'intervalle. Ce choix du jeudi évite une fausse alerte pendant une bascule normale. Il coûte environ 30 s de retard.

## 6. Ce qui a bien ou mal fonctionné

**Bien** :
- La supervision extérieure au cluster a vu l'incident : trois alertes cohérentes, toutes résolues automatiquement.
- La fiche « Split-brain » du runbook a été suivie telle quelle : trois points de vue, `nft` et `tcpdump`, puis la correction dans l'ordre. La cause a été trouvée en environ 2 min, sans tâtonner.
- La chronologie tenue en direct (horodatage avant chaque commande) a permis d'écrire ce document à partir de preuves.
- Rétablissement sans redémarrer de VM ni arrêter le cluster. Pacemaker a résolu seul le double actif une fois le lien revenu.

**Mal** :
- Le cluster a **laissé** le split-brain se produire : sans fencing ni arbitre, rien ne l'en empêche.
- Un seul lien Corosync, partagé avec le trafic client : un seul filtrage suffit à couper l'appartenance.
- Le pare-feu des nœuds échappe à Ansible : `--check` ne pouvait pas voir la règle.
- La remise en ordre coupe le service environ 6 s, car Pacemaker arrête les deux copies avant d'en relancer une. C'est acceptable, mais il faut le savoir.
- L'alerte la plus grave (Désastre) est arrivée en dernier.

## 7. Actions correctives

| # | Action | Type | Propriétaire | Échéance |
|---|---|---|---|---|
| 1 | Activer le **fencing** (`stonith-enabled=true`, avec un agent adapté à l'hyperviseur, par exemple `fence_vbox` en lab ou SBD avec watchdog), puis tester qu'un nœud isolé est bien arrêté | Technique | Équipe exploitation | Avant la signature du contrat (J+5) |
| 2 | Ajouter un **arbitre de quorum** (`corosync-qdevice` sur adm, algorithme `ffsplit`) et retirer `no-quorum-policy=ignore`. Un nœud isolé doit perdre le quorum et arrêter ses ressources (bonus qdevice du TP5) | Technique | Équipe exploitation | J+5 |
| 3 | Ajouter un **second anneau Corosync** sur un réseau dédié (`knet`, deux liens), pour qu'un filtrage ou une panne de carte ne coupe pas l'appartenance | Technique | Équipe exploitation + réseau | J+15 |
| 4 | Décrire le **pare-feu des nœuds dans Ansible** (un rôle `firewall` qui autorise explicitement l'UDP 5405, `pcsd` et le HTTP). Ajouter un `ansible-playbook --check` planifié chaque nuit, avec une remontée dans Zabbix si `changed` > 0 | Technique | Équipe exploitation | J+10 |
| 5 | **Procédure de changement** : toute modification du réseau ou du pare-feu d'un nœud du cluster passe par un ticket, une revue à deux et une fenêtre annoncée, et se fait par le dépôt, jamais à la main | **Non technique (organisation)** | Responsable technique Oréade | J+7 |
| 6 | **Exercice d'astreinte** trimestriel : rejouer ce scénario avec la personne d'astreinte, en suivant le runbook | Non technique (formation) | Responsable technique | Trimestriel, premier en janvier |
| 7 | Supervision : passer le déclencheur « Cluster dégradé » en Désastre quand **les deux** nœuds se voient seuls (`last(/n1/cluster.nodes.online)=1 and last(/n2/cluster.nodes.online)=1`). C'est la signature du split-brain, et elle est disponible environ 30 s plus tôt | Technique | Équipe exploitation | J+2 |

## 8. Leçons pour l'architecture répartie

- **Le réseau n'est pas fiable** : c'est la première illusion de Deutsch. Un nœud ne peut pas distinguer un pair mort d'un pair qu'il n'entend plus. Dans un cluster, cette ambiguïté se tranche par le **fencing** ou par un **arbitre**, jamais par l'optimisme.
- **Deux nœuds ne font pas une majorité.** `two_node` garde le service disponible quand un nœud tombe, mais au prix de la cohérence en cas de partition. C'est le théorème CAP vu en pratique : sans arbitre, le cluster a choisi la disponibilité, et le split-brain en est le prix.
- **Le chemin de contrôle doit être aussi redondant que le service.** Une VIP redondée sur un seul anneau Corosync déplace le point unique de défaillance sans le supprimer.
- **Ce qui n'est pas dans le code échappe à la conformité.** La règle de pare-feu était invisible pour `--check`.
- **Une supervision extérieure au cluster** est ce qui a permis de voir l'incident. Le cluster, lui, se croyait sain de chaque côté.

---
*Note* : l'incident a été injecté volontairement dans le lab, à 10:27:16, sur consigne du formateur. La chronologie et les preuves sont réelles et ont été relevées en direct.
