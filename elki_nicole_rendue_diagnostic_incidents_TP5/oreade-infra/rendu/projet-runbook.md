# Runbook d'astreinte — OréadeTrack

**L'essentiel en 30 secondes**
- Le site répond sur la **VIP `192.168.56.100`** (`/health` renvoie `ok`).
- Deux nœuds web, **`n1`** (`192.168.56.11`) et **`n2`** (`192.168.56.12`), tournent en cluster Pacemaker `oreade-ha`. Le groupe `oreade_web` (VIP + nginx) n'est actif que sur **un seul** nœud à la fois.
- **`adm`** (`192.168.56.10`) héberge Zabbix (`http://192.168.56.10:8080`, alertes dans `/var/log/zabbix/alerts.log`) et le dépôt Ansible (`~/oreade-infra`).
- Accès : `ssh oreade@192.168.56.10`, puis `ssh ansible@n1` ou `n2`. Les commandes `pcs` demandent `sudo`.

**Règles de base (valables partout)**
1. **Notez l'heure** (`date`) avant chaque commande importante.
2. **Ne redémarrez rien** « pour voir » avant d'avoir compris la panne.
3. **Une seule action à la fois**, puis on vérifie.
4. **On ne modifie pas à la main un fichier géré par Ansible.** Au moindre doute sur une config, lancez `cd ~/oreade-infra && ansible-playbook site.yml --check --diff` : si `changed` > 0, il y a une dérive (cf. ORE-2043).

---

## Alerte : OreadeTrack : VIP indisponible pour les clients — sévérité Désastre

**Ce que ça veut dire** : depuis `adm`, deux requêtes HTTP sur la VIP ont échoué d'affilée (à 30 s d'écart).
**Impact client probable** : **site coupé** pour tout le monde.
**Premières vérifications** (dans l'ordre) :
1. Depuis `adm` : `curl -sv -m 3 http://192.168.56.100/health` → attendu : `HTTP/1.1 200` et `ok`. Timeout → passez à l'étape 2 ; erreur 5xx → passez à l'étape 4.
2. Qui porte la VIP ? `ip neigh show 192.168.56.100` puis `arping -c3 -I enp0s8 192.168.56.100` → **une seule** MAC. Si vous en voyez deux, allez directement sur la fiche Split-brain.
3. État du cluster (sur `n1`) : `sudo pcs status` → attendu : `Online: [ n1 n2 ]`, `oreade_vip` et `oreade_nginx` `Started` sur le **même** nœud, rien dans `Failed Resource Actions`. Checkez aussi `sudo pcs resource failcount show`.
4. État local (sur le nœud actif) : `curl -s -m 3 127.0.0.1/health` → `ok`, `systemctl status nginx` → `active (running)`, `sudo nginx -t` → `syntax is ok`. **Piège** : `active` ne garantit pas que nginx répond. Si le `curl` local bloque, faites `ps -o pid,stat -C nginx` et suivez la fiche « la VIP accepte les connexions mais ne repond pas » (cf. ORE-2041).
5. Système : `df -h /` (< 90 %), `journalctl -p err --since '-1h'`.

**Actions autorisées** sans escalade :
- Si le groupe est arrêté (`Stopped`, failcount au seuil) **et que vous avez noté la cause** : `sudo pcs resource cleanup oreade_web`.
- S'il a été mis en `disabled` et que la maintenance est finie : `sudo pcs resource enable oreade_web`.

**À ne surtout pas faire** :
- `systemctl start nginx` à la main (c'est Pacemaker qui le gère).
- Ajouter la VIP avec `ip addr add`.
- Redémarrer une VM ou lancer `pcs cluster stop --all`.

**Escalade** : responsable technique Oréade (niveau 2) **après 15 min** sans retour, ou **tout de suite** si la cause reste floue après l'étape 4.

---

## Alerte : OreadeTrack : la VIP accepte les connexions mais ne repond pas (HTTP) — sévérité Désastre

*Ajoutée suite à ORE-2041 (18/12).*

**Ce que ça veut dire** : le port 80 répond au TCP, mais `/health` ne renvoie pas `ok` (HTTP 200) en moins de 3 s, deux fois de suite. Le serveur est « allumé mais muet ».
**Impact client probable** : **site coupé** (ça mouline dans le vide).
**Premières vérifications** :
1. Depuis `adm` : `curl -sv -m 5 http://192.168.56.100/health`. Un `Connected` suivi d'un timeout confirme le souci. Une erreur 4xx/5xx pointe plutôt vers la conf nginx (`sudo nginx -T`).
2. `sudo pcs status`. Elle sera sûrement **verte** : c'est le piège, Pacemaker ne vérifie que l'existence du processus.
3. En local sur le nœud actif : `curl -s -m 3 127.0.0.1/health`. Si ça timeout aussi en local, le réseau n'est pas en cause.
4. État des processus : `ps -o pid,stat,wchan:20,cmd -C nginx`. Un `T` veut dire processus **gelé** (SIGSTOP). Un `D` veut dire bloqué en I/O disque (`df -h` et `journalctl -k`). Regardez aussi `ss -ltn '( sport = :80 )'` : une `Recv-Q` qui monte montre que les connexions s'empilent.
5. Système : `uptime`, `free -m`, `journalctl -p err --since '-1h'`.

**Actions autorisées** sans escalade :
- Processus en `T` : `sudo pkill -CONT -x nginx`, puis retestez l'étape 1.
- Processus bloqué sans raison claire (**après** avoir sauvegardé la sortie de l'étape 4) : `sudo pcs resource restart oreade_nginx`.

**À ne surtout pas faire** : `systemctl restart nginx`, un `kill -9` au hasard, ou un reboot VM.
**Escalade** : niveau 2 au bout de 15 min, ou tout de suite si les processus repassent en `T`.

---

## Alerte : OreadeTrack : erreurs intermittentes sur la page d'accueil — sévérité Moyen

*Ajoutée suite à ORE-2043 (18/12).*

**Ce que ça veut dire** : sur 2 minutes, `/` a renvoyé au moins deux codes différents de 200.
**Impact client probable** : **service dégradé** (erreurs aléatoires, recharger la page « répare »).
**Premières vérifications** :
1. Depuis `adm` : `for i in $(seq 10); do curl -s -o /dev/null -w '%{http_code} ' http://192.168.56.100/; done`. Une alternance régulière fait penser à un pool upstream cassé ; du hasard oriente vers la charge ou le disque.
2. Vérifier qu'un seul nœud répond : `arping -c4 -I enp0s8 192.168.56.100` (1 seule MAC) et même `X-Served-By` partout. Sinon → fiche Split-brain.
3. Sur le nœud actif : refaire le `curl` en local, regarder `tail /var/log/nginx/error.log` (`upstream`, `connect() failed`) et `sudo nginx -T | grep -nE 'upstream|proxy_'`.
4. **Dérive Ansible** (depuis `adm`) : `ansible-playbook site.yml --check --diff`.
5. Système : `df -h`, `free -m`, `journalctl -p err --since '-1h'`.

**Actions autorisées** sans escalade : si l'étape 4 montre une dérive, lancez `ansible-playbook site.yml --limit <nœud>`, puis relancez un `--check` pour confirmer `changed=0`.
**À ne surtout pas faire** : éditer le fichier à la main ou redémarrer nginx « pour voir ».
**Escalade** : niveau 2 si `--check` est propre mais que les erreurs continuent, ou après 30 min.

---

## Alerte : Cluster oreade-ha degrade : un seul noeud Online — sévérité Haut

**Ce que ça veut dire** : un nœud ne voit plus l'autre. Le site tourne encore, mais **sans redondance**.
**Impact client probable** : **aucun** pour l'instant, mais la prochaine panne coupe tout.
**Premières vérifications** :
1. Le site répond ? `curl -s http://192.168.56.100/health` → `ok`. Sinon, fiche « VIP indisponible ».
2. Comparer les deux nœuds : `sudo pcs status nodes` sur `n1` **et** sur `n2`. Un nœud en `standby` indique une maintenance. Un nœud vu `OFFLINE` qui répond au ping oriente vers Corosync. **Si les deux se voient seuls et font tourner le groupe, c'est un split-brain** : basculez tout de suite sur la fiche dédiée (pendant ORE-2042, cette alerte a sonné 30 s avant celle du split-brain).
3. Quorum : `sudo corosync-cfgtool -s` (lien `connected`), `sudo pcs quorum status` (`Quorate: Yes`, 2 votes).
4. Réseau : `ping -c3 192.168.56.12` depuis `n1` (et inversement), `sudo nft list ruleset` (pas de `drop` sur UDP 5405), `sudo timeout 10 tcpdump -ni enp0s8 udp port 5405` (trafic dans les deux sens).
5. VM éteinte ? Vérifier avec `VBoxManage list runningvms` sur l'hôte.

**Actions autorisées** sans escalade :
- `sudo pcs node unstandby <nœud>` si une maintenance est finie et oubliée.
- Rallumer une VM **éteinte** (ne pas faire de `reset` sur une VM allumée).

**À ne surtout pas faire** : `pcs cluster stop` sur le nœud actif, éditer `corosync.conf` à chaud, ou vider tout le pare-feu sans regarder.
**Escalade** : niveau 2 au bout de 30 min, ou tout de suite en cas de split-brain.

---

## Alerte : Split-brain suspecte : VIP portee par 0 ou 2 noeuds — sévérité Désastre

**Ce que ça veut dire** : la VIP doit être sur **1 seul** serveur. Elle est sur **0** (site coupé) ou **2** (les deux se croient maîtres).
**Impact client probable** : à 0, **service coupé**. À 2, **risque de données incohérentes**.
**Premières vérifications** :
1. Sur `n1` et `n2` : `ip -4 -br addr show enp0s8 | grep 192.168.56.100`. **0** nœud → fiche « VIP indisponible ». **2** nœuds → restez ici.
2. Vérifier les 3 points de vue :
   - `adm` : `arping -c4 -I enp0s8 192.168.56.100` → 2 MAC différentes.
   - `n1` et `n2` : `sudo pcs status` → chacun se voit seul `Online` avec le groupe démarré.
   - `sudo corosync-quorumtool -s` sur les deux.
3. Trouver la coupure : comparer `sudo nft -a list ruleset` sur `n1` **et** `n2` (souvent la règle n'est que d'un côté, comme sur `n2` dans ORE-2042). Vérifier `ip -br link` (`UP`) et le `ping`. Si le ping passe mais pas Corosync, lancez `sudo timeout 10 tcpdump -ni enp0s8 udp port 5405` des deux côtés : du trafic dans un seul sens indique quel nœud bloque.

**Actions autorisées** sans escalade, dans cet ordre :
1. Rétablir le réseau : virer **la** règle fautive (`sudo nft delete rule … handle N`), puis vérifier `corosync-cfgtool -s`.
2. Laisser Pacemaker voir les 2 nœuds (`pcs status`). Il va logguer `might be active on 2 nodes (attempting recovery)`, couper **les deux** copies, puis en relancer une seule. Prévoyez ~6 s de coupure normale à ce moment (constaté sur ORE-2042).
3. Vérifier qu'il ne reste **qu'une** MAC (`arping` depuis `adm`), puis lancer `sudo pcs resource cleanup oreade_web` s'il reste des erreurs affichées.

**À ne surtout pas faire** :
- Redémarrer une VM ou lancer `pcs cluster stop` sur les deux (vous perdez les traces et le split-brain reviendra si le réseau reste coupé).
- Retirer la VIP à la main **avant** d'avoir réparé le lien (Pacemaker la remontera direct).

**Escalade** : niveau 2 **tout de suite**, en parallèle du diagnostic (incident majeur → post-mortem obligatoire).

---

## Alerte : Bascule de la VIP OreadeTrack dans la fenetre {$BASCULE.FENETRE} — sévérité Avertissement

**Ce que ça veut dire** : le nœud qui porte la VIP a changé dans les dernières 12 h.
**Impact client probable** : **aucun** maintenant (micro-coupure au moment de la bascule).
**Premières vérifications** (en heures ouvrées s'il n'y a pas d'autre alerte) :
1. `curl -s http://192.168.56.100/health` → `ok`, et `sudo pcs status` → groupe `Started`, 2 nœuds `Online`.
2. Chercher pourquoi : `sudo pcs resource failcount show`, `sudo journalctl -u pacemaker --since '-12h' | grep -iE 'move|recover|fail|standby'`, et l'historique de `cluster.vip.local` dans Zabbix.
3. Maintenance prévue ? Regarder `git log` dans `~/oreade-infra` et demander à l'équipe.
4. Conformité du nœud quitté : `ansible-playbook site.yml --check --diff` depuis `adm` → `changed=0`.

**Actions autorisées** sans escalade :
- `sudo pcs resource cleanup oreade_web` une fois la cause notée.
- Acquitter et fermer l'alerte dans Zabbix avec la cause en commentaire.

**À ne surtout pas faire** : re-basculer vers `n1` juste pour le plaisir (ça recoupe le site quelques secondes), ou fermer l'alerte sans explication.
**Escalade** : niveau 2 dans la journée si la cause reste inconnue, ou tout de suite s'il y a une deuxième bascule dans les 12 h.