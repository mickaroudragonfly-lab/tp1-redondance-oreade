# TP2 — Cluster de haute disponibilité Pacemaker/Corosync

Module : Architecture de systèmes répartis (BTC2), jour 2.

## Environnement

- Lab VirtualBox, Debian 12 : `adm` 192.168.56.10, `n1` .11, `n2` .12.
- VIP 192.168.56.100, gérée par le cluster.
- Versions : Pacemaker 2.1.5, Corosync 3.1.7, pcs 0.11.5.
- Cluster `oreade-ha` (n1 + n2), groupe `oreade_web` = `oreade_vip` (IPaddr2) puis `oreade_nginx` (systemd:nginx).

## Livrables

| # | Livrable demandé | Fichier |
|---|---|---|
| 1 | `pcs status`, `corosync-cfgtool -s`, `crm_node -l`, extrait quorum | `tp2-cluster.txt` |
| 2 | Explication de `two_node: 1` | `tp2-two-node.md` |
| 3 | `pcs resource config oreade_web` + `pcs property config` (+ `pcs status`, test curl) | `tp2-ressources.txt` |
| 4 | Tableau des 5 bascules et RTO | `tp2-bascules.md` |
| 5 | Logs des 5 scénarios | `tp2-standby.log`, `tp2-move.log`, `tp2-kill1.log`, `tp2-kill2.log`, `tp2-poweroff.log` |
| 6 | Réponses aux questions (1.3, 2.4, 3.1) + bonus | `tp2-reponses.md` |
| 7 | Snapshot `fin-TP2` | pris sur les 3 VM |

## Preuves complémentaires

| Fichier | Contenu |
|---|---|
| `tp2-move-constraint.txt` | Contrainte `cli-prefer` créée par `move-with-constraint`, puis retirée par `clear` |
| `tp2-kill-failcount.txt` | Failcount 1 (redémarrage sur place), puis 2 (bascule), puis `cleanup` |
| `tp2-journal-poweroff.txt` | Extrait `journalctl` de la 3.3 (token perdu, n2 lost, quorum gardé), puis état après le redémarrage de n2 |
| `tp2-retour.log` | 2 min de sondes pendant le redémarrage du nœud : 0 échec, pas de retour |
| `tp2-bonus.txt` | `prefers n1=50`, `crm_simulate` et le contre-test des poids 150 / 200 / 201 |
| `tp2-etat-final.txt` | Vérification finale des critères de réussite |

## Résultats clés

| Scénario | RTO |
|---|---|
| 3.1 standby | 3,0 s |
| 3.1 move | 3,0 s |
| 3.2 1ᵉʳ kill (redémarrage sur place) | 7,5 s |
| 3.2 2ᵉ kill (bascule, failcount = 2) | 7,5 s |
| 3.3 poweroff | 7,5 s |

Le standby déplace le service en moins de 15 s, comme l'exige le critère. Après le redémarrage du nœud éteint, le service **ne revient pas** (stickiness).

## Critères de réussite

- [x] `Online: [ n1 n2 ]` et `partition with quorum`
- [x] Groupe `oreade_web`, 2 ressources `Started` sur un seul nœud
- [x] `systemctl is-enabled nginx` renvoie `disabled` sur n1 et n2
- [x] `curl http://192.168.56.100/health` renvoie `ok`
- [x] `pcs node standby` déplace le service en moins de 15 s (3 s)
- [x] Deux `pkill` déplacent le groupe, et `failcount show` le prouve (n1 : 2)
- [x] Après extinction brutale puis redémarrage du nœud actif, pas de retour automatique
- [x] Aucune contrainte résiduelle de `move`. La seule contrainte restante est `prefers n1=50`, ajoutée volontairement par le bonus.

## Écarts et points de configuration

**Résolution du nom local.** Sur Debian (cloud-init), `/etc/hosts` contenait `127.0.1.1 n1`, et le nom local se résolvait aussi en IPv6. Sans correction, corosync risquait de se lier à la boucle locale. J'ai fait trois choses :
- supprimé la ligne `127.0.1.1` ;
- ajouté `manage_etc_hosts: false` pour cloud-init ;
- créé le cluster avec des adresses explicites, `pcs cluster setup oreade-ha n1 addr=192.168.56.11 n2 addr=192.168.56.12`.

`corosync-cfgtool -s` confirme `addr = 192.168.56.11` sur `enp0s8`.

**Horloge des VM.** Les VM restaurées avaient une horloge en retard d'un jour, et apt refusait les dépôts (`Release file … is not valid yet`). J'ai resynchronisé l'heure avant l'installation.

**Nœud éteint à la 3.3.** Le groupe était sur n2 après la 3.2, c'est donc `oreade-n2` qui a été éteint, conformément à la consigne « le nœud qui porte la VIP ».

**Choix assumés du lab** : `stonith-enabled=false` et `no-quorum-policy=ignore`. Ils sont interdits en production, et le split-brain reste possible. Voir `tp2-two-node.md`.
