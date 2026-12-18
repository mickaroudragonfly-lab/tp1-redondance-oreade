# TP4 — Réponses (lot 3)

## Ce qui a été construit

| Élément | Hôte Zabbix | Clé / expression | Intervalle |
|---|---|---|---|
| VIP vue du client | adm (Zabbix server) | `net.tcp.service[http,192.168.56.100,80]` (contrôle simple, depuis adm, hors cluster) | 30 s |
| Temps de réponse VIP | adm (Zabbix server) | `net.tcp.service.perf[http,192.168.56.100,80]` | 30 s |
| Nœuds en ligne | n1, n2 | `cluster.nodes.online` (UserParameter, `crm_mon -1` via sudo limité) | 30 s |
| Porteur de la VIP | n1, n2 | `cluster.vip.local` (UserParameter, `ip -4 addr`) | 30 s |
| État de nginx | n1, n2 | `oreade.nginx.state` (`systemctl is-active nginx`) | 60 s |

| Déclencheur | Expression | Sévérité |
|---|---|---|
| OreadeTrack : VIP indisponible pour les clients | `max(/Zabbix server/net.tcp.service[http,192.168.56.100,80],#2)=0` | Désastre |
| Cluster oreade-ha dégradé : un seul nœud Online | `last(/n1/cluster.nodes.online)<2 or last(/n2/cluster.nodes.online)<2` | Haut |
| Split-brain suspecté : VIP portée par 0 ou 2 nœuds | `last(/n1/cluster.vip.local)+last(/n2/cluster.vip.local)<>1 and last(/n1/cluster.vip.local,#2)+last(/n2/cluster.vip.local,#2)<>1` | Désastre |

- **Notification** : type de média script `notify-file.sh`, qui ajoute une ligne à `/var/log/zabbix/alerts.log`. L'action « Oreade : astreinte (alerts.log) » couvre le groupe Oreade et envoie aussi la résolution (RESOLVED).
- **Tableau de bord** « Oreade - Exploitation » : le service répond-il (VIP et temps de réponse) ? Est-il encore redondé (nœuds Online vus par n1 et par n2) ? Qui porte la VIP (graphe `cluster.vip.local`) ? Il affiche aussi les problèmes en cours et la disponibilité des agents.
- **Configuration par le code** : tout est créé par `tools/zabbix-provision.py` (API Zabbix, rejouable, mot de passe lu dans l'environnement et jamais écrit sur disque).

**Test de bout en bout** (`tp4-alerts.log`) :

| Heure | Événement | Délai |
|---|---|---|
| 17:24:05 | `pcs resource disable oreade_web` | — |
| 17:24:43 | PROBLEM « VIP indisponible » et « Split-brain suspecté » | 38 s après |
| 17:25:50 | `pcs resource enable oreade_web` | — |
| 17:26:09 | RESOLVED « VIP indisponible » | 19 s après |
| 17:26:13 | RESOLVED « Split-brain suspecté » | 23 s après |

## Q1 — Les deux situations que détecte le déclencheur split-brain

Le déclencheur additionne `cluster.vip.local` de n1 et de n2. En fonctionnement normal la somme vaut **exactement 1**. Il lève donc deux situations différentes :

1. **Somme = 0 : personne ne porte la VIP.** Le groupe `oreade_web` est arrêté ou en échec, ou l'adresse a été retirée. Les clients n'ont plus de service, alors que les deux nœuds peuvent sembler sains. C'est ce qui s'est passé au test du lot 3 (`pcs resource disable`) : `n1 cluster.vip.local=0` et `n2 = 0`.
2. **Somme = 2 : deux nœuds portent la VIP.** C'est le vrai split-brain : les deux nœuds ne se voient plus (Corosync coupé), chacun se croit seul et démarre la ressource. Sans fencing (`stonith-enabled=false`) et avec `no-quorum-policy=ignore`, rien ne l'empêche. Le réseau voit alors deux MAC pour la même IP, et les clients sont servis tantôt par l'un, tantôt par l'autre.

**Pourquoi le déclencheur porte sur deux hôtes.** Chaque nœud, pris seul, peut se croire normal : en split-brain, n1 et n2 répondent chacun « je porte la VIP » et se croient seuls (`cluster.nodes.online=1`). Seule une expression qui combine les deux hôtes voit l'incohérence.

**Choix de la double mesure (`#2`).** Pendant une bascule normale, la VIP est « en transit » 1 à 5 s : un nœud a déjà renvoyé 0 alors que l'autre renvoie encore 0. Avec `last()` seul, une bascule planifiée a levé un faux Désastre d'une seconde (événement 94, 17:07:13). Exiger la condition sur deux mesures consécutives supprime ce faux positif. On l'a vérifié par la bascule de 17:16 : le split-brain n'a pas été levé. Le prix est une détection plus lente, au plus environ 60 s.

**Limite.** Si l'agent d'un nœud ne répond plus (nœud éteint), `last()` garde sa dernière valeur. Un nœud éteint qui portait la VIP pourrait donc fausser la somme. Le déclencheur « VIP indisponible », mesuré depuis adm, et le déclencheur « cluster dégradé » couvrent ce cas.

## Q2 — `enabled` de l'agent Zabbix et `enabled` de nginx

```
n1: agent=enabled/active  nginx=disabled/active
n2: agent=enabled/active  nginx=disabled/inactive
```

- **`zabbix-agent2` est `enabled`** sur les deux nœuds : systemd le démarre à chaque boot, partout. L'agent doit répondre sur le nœud passif aussi, sinon on ne saurait pas que n2 est prêt à reprendre ni qu'il porte la VIP par erreur. Ce n'est pas une ressource de cluster. Le rôle Ansible `monitoring` impose `state: started` et `enabled: true`.
- **`nginx` est `disabled`** : systemd ne le démarre jamais au boot. C'est **Pacemaker** qui le démarre (ressource `systemd:nginx` du groupe `oreade_web`), sur un seul nœud, après la VIP. Le résultat est `active` sur le nœud actif et `inactive` sur l'autre. Si nginx était `enabled`, il démarrerait sur les deux nœuds hors du contrôle du cluster, et Pacemaker trouverait la ressource active à deux endroits. Le rôle `web` ne démarre donc jamais nginx.

En résumé : `enabled` veut dire « systemd le lance au démarrage ». On le veut pour l'agent, qui mesure partout, et on ne le veut pas pour nginx, que seul le cluster décide de lancer.

