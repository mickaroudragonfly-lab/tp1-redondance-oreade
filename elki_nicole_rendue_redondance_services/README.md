# TP1 — Redondance des services sur plusieurs serveurs : rendu

| Livrable | Fichier |
|---|---|
| 1. Sorties curl + réponse sur l'adresse de publication | `tp1-mission1.txt` |
| 2. Configurations keepalived | `keepalived-n1.conf`, `keepalived-n2.conf` (ils ne diffèrent que par `router_id`, `state` et `priority`) |
| 3. `ip -4 addr` des deux nœuds + curl sur la VIP | `tp1-vip.txt` |
| 4. Mesures RTO et explications | `tp1-rto.md`, avec les journaux bruts `tp1-bascule-service.log`, `tp1-bascule-serveur.log` et `tp1-preemption.log` |
| 5. Tableau des limites (+ bonus répartition de charge) | `tp1-limites.md`, avec le journal `tp1-flap.log` |
| 6. Snapshot `fin-TP1` | pris sur `oreade-adm`, `oreade-n1` et `oreade-n2` |
| Guide pas à pas (étapes + pièges rencontrés) | `GUIDE-TP1.md` |

## Résultats clés

* Panne de service (arrêt de nginx) : **12 sondes en échec, soit 6,0 s**.
* Panne brutale (poweroff) : **6 sondes en échec, soit 3,0 s**.
* Les deux RTO respectent l'objectif de moins de 10 s.

## Environnement

* 3 VM Debian 12 (image cloud officielle + cloud-init) :
  * adm 192.168.56.10 ;
  * n1 192.168.56.11 ;
  * n2 192.168.56.12.
* VIP 192.168.56.100.
* Interfaces : enp0s3 en NAT (accès Internet), enp0s8 sur le réseau host-only.
* Comptes : `sysops` (sudo, clé SSH du lab, mot de passe console `sysops`) et `oreade`.
* `/home/oreade/watch-vip.sh` sur adm : une sonde toutes les 0,5 s à cadence fixe, qui affiche le code `000` en cas d'échec.

⚠ Le serveur DHCP du réseau host-only de VirtualBox a été **désactivé**, car il occupait 192.168.56.100, l'adresse de la VIP. Voir `tp1-vip.txt`. Pour le réactiver si un autre lab en a besoin :

```
VBoxManage dhcpserver modify --network="HostInterfaceNetworking-VirtualBox Host-Only Ethernet Adapter" --enable
```
