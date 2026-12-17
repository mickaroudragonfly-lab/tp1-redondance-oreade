# Runbook d'astreinte — OréadeTrack

**Plan en 30 secondes.**
- Le site OréadeTrack répond sur la **VIP 192.168.56.100** (`/health` renvoie `ok`).
- Deux serveurs web, **n1** (192.168.56.11) et **n2** (192.168.56.12), forment le cluster Pacemaker `oreade-ha`. Le groupe `oreade_web` (VIP puis nginx) tourne sur **un seul** nœud à la fois.
- **adm** (192.168.56.10) héberge la supervision : Zabbix sur http://192.168.56.10:8080, alertes dans `/var/log/zabbix/alerts.log`. Il héberge aussi le code Ansible (`~/oreade-infra`).
- Connexion : `ssh oreade@192.168.56.10`, puis `ssh ansible@n1` ou `ssh ansible@n2`. Les commandes `pcs` se lancent en `sudo`.

**Règles valables pour toutes les fiches.**
1. **Notez l'heure** (`date`) avant chaque commande importante, dans un fichier ouvert à côté.
2. **Aucun redémarrage** de VM ni de service « pour voir » avant d'avoir une cause.
3. **Une seule action à la fois**, puis on revérifie.

---

## Alerte : OreadeTrack : VIP indisponible pour les clients — sévérité Désastre

**Ce que ça veut dire** : depuis adm, deux tentatives de connexion HTTP sur l'adresse publique du site ont échoué de suite (30 s d'écart).
**Impact client probable** : **service coupé** pour tout le monde.
**Premières vérifications** (dans l'ordre ; résultat attendu si tout va bien) :
1. Côté client, depuis adm : `curl -sv -m 3 http://192.168.56.100/health` → `HTTP/1.1 200` et `ok`. En cas de timeout, passer au 2 ; en cas d'erreur 5xx, passer au 4.
2. Qui répond pour la VIP : `ip neigh show 192.168.56.100` puis `arping -c3 -I enp0s8 192.168.56.100` → **une seule** MAC. Deux MAC : appliquer la fiche Split-brain.
3. Ressource cluster, sur n1 : `sudo pcs status` → `Online: [ n1 n2 ]`, `oreade_vip` et `oreade_nginx` `Started` sur le **même** nœud, aucune ligne `Failed Resource Actions`. Puis `sudo pcs resource failcount show`.
4. Service local, sur le nœud qui porte la VIP : `curl -s 127.0.0.1/health` → `ok`, `systemctl status nginx` → `active (running)`, `sudo nginx -t` → `syntax is ok`.
5. Système : `df -h /` (moins de 90 %), `journalctl -p err --since '-1h'`.

**Actions autorisées** sans escalade :
- si le groupe est arrêté par une erreur (`Stopped`, failcount au seuil), et **après** avoir noté la cause vue en 3 et 4 : `sudo pcs resource cleanup oreade_web` ;
- si quelqu'un l'a désactivé (`disabled` dans `pcs status`) et que la maintenance est finie : `sudo pcs resource enable oreade_web`.
**À ne surtout pas faire** :
- démarrer nginx à la main (`systemctl start nginx`) : Pacemaker le pilote ;
- ajouter la VIP avec `ip addr add` ;
- redémarrer une VM ;
- `pcs cluster stop --all`.
**Escalade** : responsable technique Oréade (niveau 2) **au bout de 15 min** sans retour du service, ou **tout de suite** si la cause est inconnue au bout de l'étape 4.

---

## Alerte : Cluster oreade-ha degrade : un seul noeud Online — sévérité Haut

**Ce que ça veut dire** : un des deux serveurs ne voit plus son partenaire. Le site peut marcher, mais **sans roue de secours**.
**Impact client probable** : **aucun** pour l'instant. Le risque est la prochaine panne, qui sera une coupure.
**Premières vérifications** :
1. Le site répond-il ? `curl -s http://192.168.56.100/health` → `ok`. Si non, passer d'abord à la fiche « VIP indisponible ».
2. Vue de chaque nœud : `sudo pcs status nodes` sur n1 **et** sur n2 → `Online: n1 n2`. Un nœud en `standby` est une maintenance (voir qui l'a mise). Un nœud `OFFLINE` vu par l'autre, alors qu'il répond au ping, oriente vers le réseau Corosync.
3. Appartenance et quorum : `sudo corosync-cfgtool -s` → lien `connected` vers l'autre nœud. `sudo pcs quorum status` → `Quorate: Yes` et 2 votes.
4. Transport réseau : `ping -c3 192.168.56.12` depuis n1 (et l'inverse). `sudo nft list ruleset` → aucune règle `drop` sur l'UDP 5405. `sudo timeout 10 tcpdump -ni enp0s8 udp port 5405` → des paquets dans les deux sens.
5. Le nœud absent est-il simplement éteint ? `VBoxManage list runningvms` sur l'hôte, ou console.

**Actions autorisées** sans escalade :
- `sudo pcs node unstandby <nœud>` si une maintenance est terminée et oubliée ;
- rallumer une VM **éteinte**, sans `reset` d'une VM qui tourne.
**À ne surtout pas faire** :
- `pcs cluster stop` sur le nœud survivant ;
- modifier `corosync.conf` à chaud ;
- vider le pare-feu en bloc sans avoir identifié la règle fautive.
**Escalade** : niveau 2 **au bout de 30 min** si la redondance n'est pas revenue, ou **tout de suite** si les deux nœuds se disent chacun seul : c'est le début d'un split-brain.

---

## Alerte : Split-brain suspecte : VIP portee par 0 ou 2 noeuds — sévérité Désastre

**Ce que ça veut dire** : l'adresse du site devrait être sur **exactement un** serveur. Elle est sur **aucun** (site coupé) ou sur **les deux** (deux serveurs se croient chacun maître).
**Impact client probable** : à 0, **service coupé**. À 2, **données incohérentes** : les clients tombent tantôt sur n1, tantôt sur n2.
**Premières vérifications** :
1. Lequel des deux cas ? Sur n1 et sur n2 : `ip -4 -br addr show enp0s8 | grep 192.168.56.100`. **0** nœud : suivre la fiche « VIP indisponible ». **2** nœuds : continuer ici.
2. Le constater de trois points de vue :
   - depuis adm : `arping -c4 -I enp0s8 192.168.56.100` → deux MAC différentes ;
   - `sudo pcs status` sur n1 **et** sur n2 → chacun se voit seul `Online` et porte le groupe ;
   - `sudo corosync-quorumtool -s` sur les deux.
3. Cause réseau : `sudo nft list ruleset` sur n1 et n2 (règle qui bloque l'UDP 5405 ?). `ip -br link` (lien `UP`). `sudo timeout 10 tcpdump -ni enp0s8 udp port 5405`.

**Actions autorisées** sans escalade, **dans cet ordre** :
1. Rétablir le lien entre les nœuds : supprimer **la** règle fautive (`sudo nft delete rule … handle N`), puis vérifier `corosync-cfgtool -s`.
2. Attendre que Pacemaker voie de nouveau 2 nœuds (`pcs status`). Il arrête alors lui-même une des deux copies.
3. Vérifier qu'il ne reste **qu'une** MAC (`arping` depuis adm), puis `sudo pcs resource cleanup oreade_web` si des erreurs restent affichées.
**À ne surtout pas faire** :
- redémarrer un nœud ou `pcs cluster stop` sur les deux : on perd les traces, et le split-brain revient si le réseau reste coupé ;
- retirer la VIP à la main sur un nœud **avant** d'avoir réparé le lien : Pacemaker la remet aussitôt.
**Escalade** : niveau 2 **immédiatement**, en parallèle du diagnostic : c'est un incident majeur qui demande un post-mortem.

---

## Alerte : Bascule de la VIP OreadeTrack dans la fenetre {$BASCULE.FENETRE} — sévérité Avertissement

**Ce que ça veut dire** : dans la fenêtre indiquée (12 h), le serveur qui porte le site a changé. La redondance a joué et le site est servi par l'autre nœud.
**Impact client probable** : **aucun** maintenant. Coupure probable de quelques secondes au moment de la bascule.
**Premières vérifications** (aux heures ouvrées, sauf si une autre alerte est active) :
1. Le site répond-il, et qui le porte ? `curl -s http://192.168.56.100/health` → `ok`. `sudo pcs status` → le groupe est `Started` sur un nœud et les deux nœuds sont `Online`.
2. Pourquoi a-t-il bougé ? `sudo pcs resource failcount show` (des échecs de nginx ?). `sudo journalctl -u pacemaker --since '-12h' | grep -iE 'move|recover|fail|standby'`. Dans Zabbix, l'historique de `cluster.vip.local` donne l'heure exacte.
3. Était-ce prévu ? Rolling update, `pcs node standby` ou maintenance : demander à l'équipe et regarder `git log` dans `~/oreade-infra`.
4. Conformité du nœud quitté : `ansible-playbook site.yml --check --diff` depuis adm → `changed=0`.

**Actions autorisées** sans escalade :
- `sudo pcs resource cleanup oreade_web` une fois la cause notée ;
- fermer l'alerte dans Zabbix (Problems → Update → Close) avec un commentaire qui donne la cause.
**À ne surtout pas faire** :
- re-basculer « pour revenir sur n1 » sans raison : chaque bascule coupe le service quelques secondes ;
- fermer l'alerte sans avoir trouvé pourquoi.
**Escalade** : niveau 2 dans la journée si la cause reste inconnue, ou **tout de suite** si une seconde bascule a lieu dans les 12 h (panne qui revient).

