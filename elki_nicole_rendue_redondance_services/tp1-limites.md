# TP1 — Mission 3.3 : ce que la redondance keepalived/VRRP ne sait pas faire

Tableau de synthèse, qui sert de cahier des charges au TP2. Les preuves brutes sont détaillées en dessous.

| Limite constatée | Preuve obtenue (commande/observation) | Exigence pour le TP2 |
|---|---|---|
| **L'état applicatif n'est pas répliqué** | Sur n1, qui portait la VIP, `echo … > /var/www/oreade/uploads/export-flotte-2026-10.csv`. `curl http://192.168.56.100/uploads/` liste bien le fichier (`X-Served-By: n1`). Après `systemctl stop nginx` sur n1, la même requête est servie par n2 et **le fichier a disparu**. `ls` sur n2 donne `total 0`, alors que le fichier existe toujours sur n1. | Stockage partagé ou répliqué, géré comme une **ressource du cluster** (DRBD, NFS/Ceph, réplication de base), montée sur le nœud actif uniquement. RPO = 0 pour les exports clients. |
| **Rien ne garantit l'ordre « VIP après service »** | En 3.1, n1 a gardé la VIP **6 s avec nginx arrêté** (12 sondes `000`). Avec nginx arrêté sur les deux nœuds, n1 (90) devient MASTER devant n2 (40) : la VIP est montée sur un nœud sans service et `curl` renvoie `000`. `systemctl show keepalived -p After -p Requires` ne fait apparaître **aucune dépendance à nginx**. | Des **contraintes d'ordre et de colocalisation** déclaratives : démarrer le stockage, puis nginx, puis seulement la VIP, sur le même nœud, et arrêter dans l'ordre inverse (groupes de ressources Pacemaker, `order` et `colocation`). |
| **Aucune notion de quorum : un lien coupé → deux maîtres** | Annonces VRRP coupées entre n1 et n2 (règle nftables `ip protocol vrrp drop`), alors que adm voit toujours les deux nœuds. `ip -4 addr` montre **192.168.56.100 sur n1 ET sur n2**. `arping` depuis adm reçoit les réponses de **deux MAC** (`08:00:27:01:6d:be` et `08:00:27:32:5d:1e`) : c'est un split-brain, où les clients sont servis par l'un ou l'autre au gré de leur cache ARP. Le même symptôme est apparu au début du TP avec le DHCP VirtualBox qui occupait .100. | Un **quorum** avec un nombre impair de votants (3 nœuds ou 2 + arbitre qdevice) : une partition sans majorité **s'arrête** au lieu de servir. Ajouter du **fencing/STONITH** pour isoler un nœud douteux avant de reprendre ses ressources (Corosync + Pacemaker). |
| **La préemption fait basculer le service inutilement** | Au redémarrage de n1, alors que n2 servait correctement : n2 `Master received advert … higher priority 150` → `Entering BACKUP STATE`, et n1 `Entering MASTER STATE` à 11:38:46. C'est une seconde bascule sans aucune panne, visible dans `tp1-preemption.log` (`n2` → `n1`). | Une **stickiness** des ressources : elles restent là où elles tournent tant que tout est sain (`resource-stickiness`, ou `nopreempt` en attendant). Le retour au nœud préféré se fait de façon planifiée. |
| **Aucun compteur d'échec, aucune politique de retentative** | nginx arrêté sur n1 **reste arrêté** (`systemctl is-active nginx` → `inactive` plusieurs minutes après) : keepalived ne tente aucun redémarrage local. Test de flapping, 3 × (`stop nginx` ; 9 s ; `start nginx` ; 9 s) sur n1 : **6 bascules**, 41 sondes `000` (environ 20 s de coupure), et la VIP revient à chaque fois sur le nœud instable. | **Supervision des ressources** avec redémarrage local d'abord (`op monitor`, `on-fail=restart`), puis un **compteur d'échecs** (`migration-threshold=N`) qui bannit le nœud après N échecs, avec expiration (`failure-timeout`) et alerte. |

---

## Preuve 1 — perte du fichier d'upload

```
root@n1:~# ip -4 -br addr show enp0s8
enp0s8           UP             192.168.56.11/24 192.168.56.100/24
root@n1:~# echo "export-flotte-2026-10.csv" > /var/www/oreade/uploads/export-flotte-2026-10.csv
sysops@adm:~$ curl -s http://192.168.56.100/uploads/
X-Served-By: n1
<h1>Index of /uploads/</h1><hr><pre><a href="../">../</a>
<a href="export-flotte-2026-10.csv">export-flotte-2026-10.csv</a>        14-Dec-2026 10:40       26
root@n1:~# systemctl stop nginx    # bascule
sysops@adm:~$ curl -s http://192.168.56.100/uploads/
X-Served-By: n2
<h1>Index of /uploads/</h1><hr><pre><a href="../">../</a>          <- le fichier a disparu
root@n2:~# ls -l /var/www/oreade/uploads/
total 0
root@n1:~# ls -l /var/www/oreade/uploads/
-rw-r--r-- 1 root root 26 Dec 14 11:40 export-flotte-2026-10.csv
```

Le fichier n'est pas perdu sur le disque : il est **inaccessible**, resté sur n1. Pour le client, le résultat est le même. Pire encore, si le client redépose un fichier sur n2 et que n1 revient (préemption), les deux nœuds divergent.

## Preuve 2 — VIP montée sans service

```
root@n2:~# systemctl stop nginx        # nginx deja arrete sur n1
root@n1:~# systemctl is-active nginx ; ip -4 -br addr show enp0s8
inactive
enp0s8           UP             192.168.56.11/24 192.168.56.100/24
(VI_OREADE) Entering MASTER STATE
root@n2:~# ...
inactive
(VI_OREADE) Changing effective priority from 100 to 40
(VI_OREADE) Entering BACKUP STATE
sysops@adm:~$ curl -s -o /dev/null -w "%{http_code}\n" http://192.168.56.100/
000
root@n1:~# systemctl show keepalived -p After -p Requires -p BindsTo
Requires=sysinit.target system.slice
BindsTo=
After=system.slice sysinit.target network-online.target systemd-journald.socket basic.target
```

## Preuve 3 — split-brain

```
# lien VRRP coupé : n1 et n2 ne reçoivent plus les annonces l'un de l'autre
root@n2:~# nft add table inet partition
root@n2:~# nft add chain inet partition in '{ type filter hook input priority 0; }'
root@n2:~# nft add rule inet partition in ip saddr 192.168.56.11 ip protocol vrrp drop
root@n1:~# (même règle avec ip saddr 192.168.56.12)

root@n1:~# ip -4 -br addr show enp0s8
enp0s8           UP             192.168.56.11/24 192.168.56.100/24
root@n2:~# ip -4 -br addr show enp0s8
enp0s8           UP             192.168.56.12/24 192.168.56.100/24
sysops@adm:~$ arping -c4 -I enp0s8 192.168.56.100
60 bytes from 08:00:27:32:5d:1e (192.168.56.100): index=0 time=2.116 msec
60 bytes from 08:00:27:01:6d:be (192.168.56.100): index=1 time=2.238 msec
60 bytes from 08:00:27:32:5d:1e (192.168.56.100): index=2 time=3.237 msec
60 bytes from 08:00:27:01:6d:be (192.168.56.100): index=3 time=3.333 msec
...
# retour du lien (nft delete table inet partition) : n1 (150) redevient seul maître
```

Avec deux nœuds, aucune majorité n'est possible : chacun « vote pour lui-même » et ne peut pas distinguer « l'autre est mort » de « le lien est coupé ».

## Preuve 4 — préemption

Voir `tp1-rto.md` (§ Retour de n1) et `tp1-preemption.log` : n2 sain → n1 à 11:38:46, sans aucune panne.

## Preuve 5 — pas de compteur d'échec (flapping)

```
root@n1:~# for i in 1 2 3; do systemctl stop nginx; sleep 9; systemctl start nginx; sleep 9; done
sysops@adm:~$ awk '{print $2, $3}' /tmp/tp1-flap.log | uniq -c
      2 200 n1
     14 000
     14 200 n2
      7 200 n1
     14 000
     14 200 n2
      7 200 n1
     13 000
     14 200 n2
     16 200 n1
sondes en echec: 41
root@n1:~# journalctl -u keepalived -o cat | grep -E "STATE|priority from"
(VI_OREADE) Changing effective priority from 150 to 90
(VI_OREADE) Entering BACKUP STATE
(VI_OREADE) Changing effective priority from 90 to 150
(VI_OREADE) Entering MASTER STATE
... (3 cycles identiques)
```

keepalived ne fait que suivre l'état instantané du script. Il ne se souvient pas que n1 a échoué trois fois en une minute, ne redémarre jamais nginx, et rend la VIP au nœud instable à chaque fois.

---

## Mission bonus — répartition de charge contre bascule

Répartiteur nginx sur adm (`:8080`, upstream n1 + n2, `max_fails=2 fail_timeout=5s`, `proxy_next_upstream error timeout http_502 http_503`) :

```
sysops@adm:~$ for i in $(seq 1 6); do curl -s http://127.0.0.1:8080/ | grep -o 'Servi par.*'; done
Servi par : <strong>n1</strong></p>
Servi par : <strong>n2</strong></p>
Servi par : <strong>n1</strong></p>
Servi par : <strong>n2</strong></p>
Servi par : <strong>n1</strong></p>
Servi par : <strong>n2</strong></p>
root@n1:~# systemctl stop nginx
sysops@adm:~$ for i in $(seq 1 6); do curl -s -o /dev/null -w "%{http_code} %header{x-served-by} %{time_total}s\n" http://127.0.0.1:8080/; done
200 n2 0.014456s      <- aucune erreur côté client : la requête est rejouée sur n2
200 n2 0.013689s
...
# avec l'export déposé sur n1 seulement :
sysops@adm:~$ for i in 1 2 3 4; do curl -s http://127.0.0.1:8080/uploads/ | grep -c export-flotte; done
0
1
0
1
```

**Ce que la répartition apporte et que la bascule n'apporte pas :**

* **Les deux nœuds travaillent** (actif/actif) : la capacité est doublée et la montée en charge horizontale devient possible, alors que n2 était passif.
* **Une panne d'un backend est invisible** pour le client : 0 requête en échec grâce à `proxy_next_upstream`, contre 3 à 6 s de coupure avec la VIP.
* Retrait et retour d'un nœud sans bascule d'adresse, donc maintenance « à chaud » d'un serveur.

**Le revers :** sans état partagé, l'incohérence devient **permanente et aléatoire** (le fichier apparaît une requête sur deux). La répartition suppose un service sans état.

**Nouveau point unique de défaillance :** le **répartiteur lui-même**, c'est-à-dire adm et son nginx. Si adm tombe, plus rien n'est servi, même avec n1 et n2 en parfait état. La solution classique combine les deux approches : deux répartiteurs en actif/passif derrière une VIP keepalived, avec chacun les deux backends.
