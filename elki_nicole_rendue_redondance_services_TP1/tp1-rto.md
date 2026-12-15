# TP1 — Mission 3 : bascules provoquées et mesure du RTO

Mesures prises depuis `adm` avec `/home/oreade/watch-vip.sh` : une sonde HTTP sur la VIP toutes les 0,5 s à cadence fixe, timeout 0,45 s. Une sonde en échec affiche le code `000`. Les journaux bruts sont joints : `tp1-bascule-service.log`, `tp1-bascule-serveur.log`, `tp1-preemption.log`.

## Synthèse

| Scénario | Sondes en échec (`grep -c ' 000'`) | RTO = échecs × 0,5 s | Fenêtre réelle (dernier 200 → premier 200) | Critère < 10 s |
|---|---|---|---|---|
| 3.1 Panne de service (`systemctl stop nginx` sur n1) | **12** | **6,0 s** | 42,145 → 48,989 = 6,8 s | ✅ |
| 3.2 Panne brutale (`VBoxManage controlvm oreade-n1 poweroff`) | **6** | **3,0 s** | 51,791 → 55,452 = 3,7 s | ✅ |
| 3.2 bis Retour de n1 (préemption) | 0 | ≈ 0 s visible | bascule n2 → n1 à 11:38:46,2 | — |

Pour comparaison, le redémarrage du noyau sur serveur unique avait coûté **6 minutes** d'arrêt. Le SLA de 99,5 % autorise environ 10 h 57 d'arrêt par trimestre. Une bascule coûte désormais 3 à 7 s.

## 3.1 Panne de service : le processus meurt, le serveur vit

```
sysops@adm:~$ grep -c ' 000' /tmp/tp1-bascule-service.log
12
sysops@adm:~$ curl -s http://192.168.56.100/ | grep -o 'Servi par.*'
Servi par : <strong>n2</strong></p>
```

Chronologie (horloges des VM) :

| Heure | Nœud | Événement |
|---|---|---|
| 11:33:42,27 | n1 | `systemctl stop nginx` |
| 11:33:42,66 | adm | première sonde `000` |
| 11:33:43,63 | n1 | `Script chk_oreade now returning 7` (curl : connexion refusée) → 1er échec |
| 11:33:45,61 | n1 | 2e échec consécutif (`fall 2`) → `VRRP_Script(chk_oreade) failed` → `Changing effective priority from 150 to 90` |
| 11:33:46,10 → 48,11 | n2 | `received lower priority (90) advert from 192.168.56.11 - discarding` (× 3) |
| 11:33:48,71 | n2 | `Entering MASTER STATE` : n2 prend la VIP et envoie un ARP gratuit |
| 11:33:48,72 | n1 | `Master received advert … higher priority 100, ours 90` → `Entering BACKUP STATE` |
| 11:33:48,99 | adm | première sonde `200 n2` |

**Le mécanisme.** n1 perd la VIP à cause du bloc `track_script { chk_oreade }` qui renvoie au `vrrp_script chk_oreade`. Toutes les 2 s (`interval 2`), keepalived exécute `/usr/local/bin/chk_oreade.sh`, qui fait un `curl -sf http://127.0.0.1/health`. Après 2 échecs consécutifs (`fall 2`), le script passe à l'état « failed ». Son `weight -60` s'applique alors à la priorité de n1, ce qui donne 150 − 60 = **90**. n1 continue d'annoncer, mais avec la priorité 90.

**Le chiffre de 90 < 100.** VRRP élit maître le nœud de plus forte priorité. La priorité effective de n1 (90) passe sous celle de n2 (100), donc n2 doit devenir maître. Ici, n2 ignore les annonces de priorité inférieure (*discarding*) et prend la VIP à l'expiration de son *master down timer* : 3 × `advert_int` + skew = 3 + (256 − 100)/256 ≈ **3,6 s**. Le RTO se décompose donc ainsi :

* détection locale : 1 à 2 cycles de script, soit entre `interval × (fall − 1)` et `interval × fall` (ici environ 3,3 s) ;
* élection : environ 3,1 s ;
* au total, environ 6,3 s, ce qui correspond aux 12 sondes en échec.

**Avec `weight -20`.** La priorité de n1 tomberait à 150 − 20 = **130**, qui reste supérieure à 100. n1 resterait MASTER et garderait la VIP alors que son nginx est mort. Le service serait coupé pour **une durée indéfinie** (jusqu'à une intervention humaine) alors que n2 est sain et inutilisé. Règle à retenir : |weight| doit être **strictement supérieur** à l'écart de priorité entre maître et secours (150 − 100 = 50). Avec −60, on a bien 60 > 50.

## 3.2 Panne brutale du serveur

```
sysops@adm:~$ grep -c ' 000' /tmp/tp1-bascule-serveur.log
6
sysops@adm:~$ curl -s http://192.168.56.100/ | grep -o 'Servi par.*'
Servi par : <strong>n2</strong></p>
```

| Heure | Événement |
|---|---|
| 11:34:51,30 | `VBoxManage controlvm "oreade-n1" poweroff` (heure de l'hôte) |
| 11:34:51,79 | dernière sonde `200 n1` |
| 11:34:52,71 | première sonde `000` |
| 11:34:54,90 | n2 : `(VI_OREADE) Entering MASTER STATE`, soit 3,6 s après la coupure |
| 11:34:55,45 | première sonde `200 n2` |

**Pourquoi 6 échecs ici contre 12 en 3.1.**

* **3.2, serveur mort.** n1 cesse d'émettre des annonces VRRP. n2 constate directement le silence : son *master down timer* (3 × `advert_int` + skew ≈ 3,6 s) expire et il prend la VIP. Il n'y a **qu'une étape**.
* **3.1, service mort.** n1 est vivant et **continue d'annoncer** toutes les secondes. Pour n2, tout va bien tant que n1 n'a pas lui-même détecté sa panne par le script local (`interval 2` × `fall 2`, environ 3 à 4 s) puis abaissé sa priorité. Ensuite, n2 attend encore son timer (environ 3,6 s). Il y a **deux étapes en série**.

Paradoxalement, la panne « douce » coûte plus cher que la panne brutale. Pour réduire le RTO en 3.1, on peut jouer sur `interval 1`, `fall 1` ou `advert_int`. La contrepartie est un risque accru de fausses bascules.

**Retour de n1 et préemption.** Après `VBoxManage startvm "oreade-n1" --type headless`, voici ce que montre `tp1-preemption.log` :

```
    160 200 n2
     88 200 n1          <- la VIP est revenue sur n1
11:38:45.702 200 n2
11:38:46.252 200 n1
```

* n1 à 11:38:46,20 : `Entering MASTER STATE` ;
* n2 à 11:38:46,16 : `Master received advert from 192.168.56.11 with higher priority 150, ours 100` puis `Entering BACKUP STATE`.

n2 fonctionnait parfaitement, pourtant le retour de n1 (priorité 150) provoque **un second basculement inutile**. Ici il est passé inaperçu pour la sonde (0 échec, le transfert dure quelques dizaines de ms). Mais chaque bascule coupe les connexions TCP en cours sur la VIP et peut tomber pendant le réchauffage de n1.

Le test de **flapping** (`tp1-limites.md`, ligne 5) montre le cas défavorable : 3 arrêts et redémarrages de nginx sur n1 ont provoqué **6 bascules et 41 sondes en échec (environ 20 s)**, parce que la VIP revient à chaque fois sur le nœud instable.

* **Nom du problème :** préemption VRRP, avec un risque de *flapping* ou « ping-pong » de la VIP.
* **Contre-mesure :** `nopreempt` dans `vrrp_instance`. Cette option exige `state BACKUP` sur les **deux** nœuds, la priorité restant différente. Le nœud qui détient la VIP la garde tant qu'il est sain, et le retour au nœud préféré se fait manuellement, à un moment choisi. Variante possible : `preempt_delay 300`, qui laisse au nœud revenu le temps de se stabiliser avant de reprendre la VIP.
