# Post-mortem : ORE-2042 (split-brain du cluster oreade-ha)

- **Date** : vendredi 18 décembre 2026
- **Rédaction** : équipe d'exploitation OréadeTrack (astreinte)
- **Statut** : résolu

*Note : ce post-mortem reste factuel et ne cherche pas de coupable. On s'intéresse à ce que la config a laissé passer, pas à qui a tapé la commande.*

## 1. Résumé

- Une règle nftables ajoutée sur `n2` a coupé le trafic Corosync entre les deux nœuds.
- Chaque serveur s'est cru tout seul. Comme il n'y a pas de fencing et que le mode 2 nœuds garde le quorum avec un seul membre actif, `n2` a monté une deuxième copie de la VIP et du site.
- Pendant 2 min 44 s, les deux serveurs ont répondu pour la même IP. Supprimer la règle a suffi : Pacemaker a repris la main et tout remis d'équerre sans redémarrer de VM.

## 2. Impact

| | |
|---|---|
| **Durée** | Split-brain de 10:27:24 à 10:30:08 (**2 min 44 s**), puis coupure franche d'environ **6 s** (10:30:08 → 10:30:14) le temps que Pacemaker arrête les deux copies et en relance une. |
| **Périmètre** | Tous les clients qui passent par la VIP `192.168.56.100`. |
| **Ce qu'ont vu les clients** | Le site a **continué de répondre**, mais tantôt depuis `n1`, tantôt depuis `n2` selon le cache ARP (le header `X-Served-By` alternait). Pas d'écriture pendant le lab, donc pas de casse. En prod, des fichiers envoyés dans `uploads/` auraient fini sur deux disques différents : impossible à réconcilier proprement. |
| **Données** | Aucune perte constatée (aucune écriture sur la fenêtre). |

## 3. Chronologie (heure de Paris)

| Heure | Ce qui s'est passé | Source |
|---|---|---|
| 10:27:16 | Création de deux règles `drop` sur l'UDP 5405 (de et vers `192.168.56.11`) sur `n2`, dans la table `inet maint`. **Déclencheur.** | `lab/injections.log` ; `nft -a list ruleset` sur `n2` (handles 3 et 4) |
| 10:27:17 | `n1` : `[KNET] link: host: 2 link: 0 is down` | `journalctl -u corosync` (`n1`) |
| 10:27:18 | `n2` : `[KNET] link: host: 1 link: 0 is down` | `journalctl -u corosync` (`n2`) |
| 10:27:23 | `n1` et `n2` : `A new membership was formed. Members left: …` Chacun se voit seul, mais reste `Quorate`. | `journalctl -u corosync` ; `corosync-quorumtool -s` (1 vote, flags `2Node`) |
| 10:27:23 | `n2` : `warning: Stonith/shutdown of node n1 was not expected`. Pas de fencing tenté (`stonith-enabled: false`). | `journalctl -u pacemaker` (`n2`) ; `pcs property config` |
| 10:27:24 | `n2` : `Actions: Start oreade_vip (n2)`, `Start oreade_nginx (n2)`. `IPaddr2` monte `192.168.56.100` et envoie des ARP gratuits. **Début du split-brain.** | `journalctl` (`n2`) |
| 10:27:41 | Zabbix PROBLEM : `Cluster oreade-ha degrade : un seul noeud Online` (Haut) | `/var/log/zabbix/alerts.log` |
| 10:27:44 | Zabbix PROBLEM : `Bascule de la VIP OreadeTrack dans la fenetre 12h` (Avertissement) | `alerts.log` |
| 10:28:14 | Zabbix PROBLEM : `Split-brain suspecte : VIP portee par 0 ou 2 noeuds` (Désastre) | `alerts.log` |
| 10:28:23 | Test client : `X-Served-By` alterne entre `n1` et `n2`, et `arping` renvoie 2 MAC (`08:00:27:01:6D:BE` et `08:00:27:32:5D:1E`). | `tp5-ORE-2042.md` §1 |
| 10:28:42 → 10:28:48 | Check des 3 points de vue : `n1` voit `Online: [ n1 ]`, `n2` voit `Online: [ n2 ]`, les deux font tourner le groupe. | `pcs status`, `corosync-cfgtool -s` |
| 10:29:03 → 10:29:16 | Le ping `n1`↔`n2` passe à 0 % de perte. `tcpdump udp 5405` : trafic uniquement de `n1` vers `n2`. Règles `drop` repérées dans `nft` sur `n2`, rien sur `n1`. | Sorties fiche §3 |
| 10:29:59 | Fiche d'incident déposée dans `rendu/` avant de toucher à quoi que ce soit. | Horodatage `install` ; commit `5c734b7` |
| 10:30:00 | Correction : `nft delete rule inet maint input handle 3`, `output handle 4`, puis `nft delete table inet maint`. | Fiche §7 |
| 10:30:03 | `A new membership (1.4e) was formed. Members joined: 1` | `journalctl -u corosync` (`n2`) |
| 10:30:04 | `oreade_vip might be active on 2 nodes (attempting recovery)`. Décision de tout regrouper sur `n1`. | `journalctl -u pacemaker` (`n2`) |
| 10:30:08 | Arrêt des deux copies (`n1` et `n2`). **Fin du split-brain, début de la coupure.** | `Result of stop operation … ok` |
| 10:30:10 / 10:30:14 | VIP puis nginx redémarrent sur `n1`. **Fin de la coupure.** | `Result of start operation … ok` (`n1`) |
| 10:30:12 / 10:30:14 | Zabbix RESOLVED : `Cluster degrade` (2 min 31 s), puis `Split-brain` (2 min 0 s). | `alerts.log` |
| 10:31:30 | Vérif finale : 1 seule MAC, `X-Served-By: n1` ×4, quorum à 2 votes, `nft` vide des deux côtés, aucun failcount. | Fiche §7 |

## 4. Cause racine

**Ce qui a déclenché la panne** : des règles nftables posées à la main sur `n2`, hors Ansible, qui bloquaient l'UDP 5405 entre `n2` et `n1`.

**Les 5 pourquoi** :
1. **Pourquoi deux serveurs portaient-ils la VIP ?** Parce que `n2` a démarré le groupe `oreade_web` alors qu'il tournait déjà sur `n1`.
2. **Pourquoi `n2` l'a-t-il démarré ?** Parce qu'il voyait `n1` `OFFLINE` tout en se croyant toujours `Quorate` (à cause de `two_node: 1`, et `no-quorum-policy=ignore` n'aurait rien bloqué non plus).
3. **Pourquoi `n2` voyait-il `n1` hors ligne alors que le ping passait ?** Parce que Corosync n'a qu'un seul lien réseau (UDP 5405, partagé avec le trafic client) et qu'il était filtré. Impossible pour un nœud de faire la différence entre « l'autre serveur est mort » et « je ne l'entends plus ».
4. **Pourquoi rien n'a empêché la double activation ?** Parce que le fencing est coupé (`stonith-enabled=false`) et qu'il n'y a pas de qdevice. Le cluster n'a aucun moyen de s'assurer que l'autre nœud est bien arrêté avant de prendre le relais.
5. **Pourquoi on s'est retrouvés avec cette config et une règle ajoutée hors du processus de changement ?**
   - Les réglages du TP2 (pas de fencing, quorum ignoré) sont restés tels quels sans être revus.
   - Le pare-feu des nœuds n'est pas géré par Ansible : une modif locale passe totalement sous le radar de `--check`.

**En résumé** : le vrai problème, c'est un cluster à deux nœuds **sans fencing ni arbitre**, couplé au fait que les règles réseau ne sont **pas gérées par le code**. La règle `drop` a juste servi de révélateur ; un switch qui flanche ou une carte réseau qui lâche aurait fait exactement la même chose.

## 5. Détection

- **Outil** : Zabbix, hébergé sur `adm` (en dehors du cluster).
- **Séquence des alertes** :
  - `Cluster dégradé` à 10:27:41 (+24 s après la coupure du lien) ;
  - `Bascule` à 10:27:44 ;
  - `Split-brain` à 10:28:14 (**+50 s** après le démarrage de la deuxième VIP).
- **Avant les utilisateurs ?** Oui, personne n'a rien remonté (et vu que le site répondait encore, c'était peu visible).
- **Pourquoi l'alerte critique arrive en dernier ?** Elle attend deux mesures anormales consécutives à 30 s d'intervalle. On a fait ce choix jeudi pour éviter les fausses alertes lors d'une bascule normale, mais ça rajoute 30 s de latence.

## 6. Bien / mal fonctionné

**Ce qui a bien marché** :
- La supervision externe a fait son job : 3 alertes claires, toutes résolues automatiquement.
- La fiche « Split-brain » du runbook a été suivie à la lettre : cause trouvée en 2 min sans bricoler.
- Prendre l'heure avant chaque commande en direct a bien facilité la rédaction de ce post-mortem.
- Pacemaker a su régler le problème tout seul dès le retour du lien, sans redémarrer les VMs.

**Ce qui a moins bien marché** :
- Le cluster a laissé le split-brain arriver sans broncher (pas de fencing, pas d'arbitre).
- Un seul anneau Corosync, sur le même réseau que les clients : une règle suffit à isoler les nœuds.
- Le pare-feu est hors Ansible, donc invisible au `--check`.
- La remise en ordre coupe le site ~6 s (arrêt des deux copies avant relance). C'est bon à savoir pour l'astreinte.
- L'alerte Désastre est arrivée après les deux autres.

## 7. Actions correctives

| # | Action | Type | Qui | Quand |
|---|---|---|---|---|
| 1 | Activer le **fencing** (`stonith-enabled=true`, avec `fence_vbox` en lab ou SBD + watchdog) et tester qu'un nœud isolé est bien coupé. | Technique | Exploitation | J+5 (avant signature) |
| 2 | Ajouter un **qdevice** sur `adm` (`ffsplit`) et virer `no-quorum-policy=ignore`. Un nœud isolé doit perdre le quorum et couper ses services. | Technique | Exploitation | J+5 |
| 3 | Monter un **second anneau Corosync** sur un réseau dédié (`knet`, deux liens) pour éviter la coupure sèche. | Technique | Exploitation + Réseau | J+15 |
| 4 | Mettre le **pare-feu dans Ansible** (rôle `firewall` ouvrant UDP 5405, `pcsd` et HTTP) et planifier un `--check` chaque nuit qui alerte Zabbix si `changed` > 0. | Technique | Exploitation | J+10 |
| 5 | **Process de changement** : toute modif réseau ou pare-feu passe par un ticket, une relecture à deux, et se fait dans le dépôt Git, jamais en direct. | Non technique (organisation) | Resp. technique Oréade | J+7 |
| 6 | **Exercice d'astreinte** trimestriel : rejouer ce scénario avec la personne d'astreinte. | Non technique (formation) | Resp. technique | Tous les 3 mois (dès janvier) |
| 7 | Supervision : passer le déclencheur `Cluster dégradé` en Désastre si **les deux** nœuds se voient seuls (`last(/n1/cluster.nodes.online)=1 and last(/n2/cluster.nodes.online)=1`). Ça détecte le split-brain 30 s plus tôt. | Technique | Exploitation | J+2 |

## 8. Leçons

- **Le réseau n'est pas fiable** : un nœud ne sait jamais si son voisin est mort ou juste muet. Seuls le **fencing** ou un **arbitre** peuvent trancher.
- **Deux nœuds ne font pas une majorité.** Avec `two_node`, on a choisi la disponibilité au prix de la cohérence : en cas de coupure réseau, c'est le split-brain assuré.
- **Le lien de contrôle doit être aussi redondant que le service.** Un seul anneau Corosync, c'est juste déplacer le SPOF.
- **Tout ce qui n'est pas dans Ansible finit par dériver.**
- **Sans supervision externe**, personne n'aurait rien vu puisque les deux nœuds se pensaient parfaitement sains.

---
*Note* : incident injecté volontairement dans le lab à 10:27:16 sur consigne du formateur. La chronologie et les logs sont réels.