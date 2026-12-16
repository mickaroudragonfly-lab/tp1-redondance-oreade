# TP3 — Réponses aux questions à consigner

## Mission 2.2 — Écarts révélés par `--check --diff` sur n2

La simulation compare l'état posé à la main au TP1 avec l'état décrit par le rôle. Sortie complète : `tp3-idempotence.txt`.

Lignes de différence trouvées sur **n2** :

**`/etc/nginx/sites-available/oreade`** : 2 lignes manquantes.

```diff
+# Fichier gere par Ansible - toute modification locale sera ecrasee
 server {
 ...
     add_header X-Served-By $hostname always;
+    add_header X-App-Version "1.0" always;
```

**`/var/www/oreade/index.html`** : 1 ligne manquante.

```diff
 <p>Servi par : <strong>n2</strong></p>
+<p>Deploye par Ansible</p>
```

**Paquets** : le paquet `arping` (installé à la main au TP1) entre en conflit avec `iputils-arping`, demandé par le rôle.

```
The following packages will be REMOVED:  arping
The following NEW packages will be installed:  iputils-arping
```

**Déjà conformes** : `worker_connections 768`, le lien `sites-enabled`, l'absence du site `default`, et nginx `disabled` (fait au TP2).

**Récapitulatif de la simulation** : n2 `changed=3`, n1 `changed=4`. La 4ᵉ modification sur n1 est le *handler* `Recharger nginx`, déclenché parce que nginx y tourne (nœud actif). Sur n2, nginx est arrêté par le cluster, donc le handler est sauté (`skipping`) : c'est le comportement voulu.

**Remarque.** Dans ce lab, n1 et n2 avaient été configurés avec le même script au TP1. Ils présentaient donc les **mêmes** écarts par rapport au code, et non une divergence entre eux. La valeur de `--check --diff` est justement là : on ne compare plus n1 à n2 en se demandant « lequel est le bon ». On compare chaque nœud à **une référence unique, versionnée**.

**Après application** :
- 2ᵉ et 3ᵉ passages : `changed=0` sur les deux hôtes ;
- `systemctl is-enabled nginx` renvoie `disabled` sur les deux nœuds. Ansible affiche `FAILED rc=1`, mais c'est normal : `is-enabled` renvoie le code 1 pour un service désactivé ;
- la VIP renvoie `X-App-Version: 1.0`.

## Mission 3.3 — `serial: 1`, `max_fail_percentage: 0` et `crm_resource --wait`

### Ce qu'apporte `serial: 1` que `max_fail_percentage: 0` n'apporte pas

`serial: 1` découpe le play en **lots d'un seul hôte**. Toutes les tâches, de la vérification du quorum jusqu'au contrôle de la VIP, se déroulent sur n1, puis seulement ensuite sur n2. Il y a donc **toujours un nœud en service** pendant que l'autre est en standby.

Sans `serial`, Ansible exécute chaque tâche sur tous les hôtes en parallèle. La tâche `pcs node standby` mettrait **n1 et n2 en standby en même temps**. Le groupe n'aurait plus aucun nœud où tourner : **coupure totale** pendant toute la mise à jour.

`max_fail_percentage` ne règle pas ce problème : il ne fait que décider quand arrêter en cas d'erreur.

### Ce qu'apporte `max_fail_percentage: 0` que `serial: 1` n'apporte pas

C'est la **règle d'arrêt**. Dès qu'un hôte échoue (assertion de quorum, `nginx -t`, contrôle de la VIP…), le play s'arrête et **aucun lot suivant n'est lancé**. Une version cassée déployée sur n1 n'est donc jamais propagée à n2, qui continue de servir l'ancienne version.

Avec `serial: 1`, Ansible arrête déjà le play quand **tous** les hôtes d'un lot échouent. Avec un seul hôte par lot, cette règle donne le même résultat. `max_fail_percentage: 0` rend donc l'intention **explicite**, et surtout reste vrai si l'on passe un jour à `serial: 2` avec 3 nœuds ou plus (troisième nœud prévu) : un seul échec doit tout arrêter.

**En résumé** : `serial` limite **combien** de nœuds sont touchés à la fois, `max_fail_percentage` décide **si l'on continue** après un échec.

### Sans `crm_resource --wait`

`pcs node standby` et `pcs node unstandby` rendent la main **immédiatement**, dès que la demande est écrite dans le CIB, et non quand les ressources ont fini de bouger.

- **Après le standby**, la tâche « nginx ne tourne plus » s'exécuterait alors que Pacemaker arrête encore nginx, ou ne l'a pas encore arrêté. Le play échouerait au hasard. Pire, si l'on retirait ce contrôle, le rôle pourrait modifier la configuration et recharger nginx sur le nœud **encore actif**.
- **Après l'unstandby**, le lot suivant démarrerait aussitôt avec `pcs node standby n2`, alors que n1 n'a peut-être pas encore été réintégré par le cluster. Les deux nœuds seraient alors en standby, ou en transition, en même temps : **coupure totale**. C'est exactement ce que `serial: 1` cherchait à éviter.
- **Le contrôle de la VIP** pourrait réussir sur l'ancien nœud avant que la transition ait eu lieu, et donner une fausse assurance.

`crm_resource --wait` bloque jusqu'à ce que le cluster n'ait plus aucune action en attente. Il **synchronise Ansible sur l'état réel du cluster**, et non sur la simple acceptation d'une commande.

### Résultat mesuré (`tp3-rolling.log`)

| | Valeur |
|---|---|
| Sondes totales | 121 (~60 s) |
| `200` | 109 |
| `000` | 12 (~6 s au total), en **deux coupures de ~3 s** : 11:54:36.6 → 11:54:39.2 (standby de n1, bascule vers n2) et 11:55:02.4 → 11:55:04.9 (standby de n2, bascule vers n1) |
| `5xx` | **0** |
| Durée du playbook | 52 s |

**Après la mise à jour** :
- `X-App-Version: 1.1` ;
- `version 1.1` dans `index.html` sur les deux nœuds ;
- `pcs status nodes` affiche `Standby:` vide.

Il ne reste aucune contrainte de `move`. La seule contrainte présente est `prefers n1=50`, posée volontairement au bonus du TP2.

**Pourquoi il reste deux coupures de ~3 s.** Un standby arrête puis redémarre le groupe sur l'autre nœud (VIP + nginx). Les nœuds ne servent pas en même temps (actif/passif), donc chaque bascule coûte le temps d'un arrêt et d'un démarrage. Ces ~3 s correspondent au RTO du standby mesuré au TP2. Pour descendre à zéro, il faudrait un service actif/actif derrière un répartiteur (comme le bonus du TP1), ou un clone Pacemaker de nginx avec seulement la VIP qui bouge.

## Bonus — Secrets et dérive

### Le secret chiffré

`group_vars/cluster_vault.yml` commence par `$ANSIBLE_VAULT;1.1;AES256`. `git grep Oreade2026` sur **tout l'historique** ne trouve aucune occurrence en clair. Le déchiffrement fonctionne (`11 caracteres, dechiffre`) : j'affiche la longueur plutôt que la valeur, pour ne pas réécrire le secret dans les logs.

**Écart avec l'énoncé.** `ansible-vault create` et `--ask-vault-pass` sont interactifs. J'ai utilisé `ansible-vault encrypt` et `--vault-password-file ~/.vault_pass`. Ce fichier est généré aléatoirement, en mode `600`, et placé **hors du dépôt**. Le mot de passe de vault ne se versionne jamais.

### Pourquoi `--check --diff` est le bon outil d'audit de conformité

- **Il compare l'état réel à l'état de référence versionné**, ressource par ressource, et il montre la **ligne exacte** qui diffère. Exemple : `-worker_connections 64;` / `+worker_connections 768;` sur n2 après la dérive simulée.
- **Il ne modifie rien.** On peut le lancer en production, ou chaque nuit depuis une tâche planifiée : tout `changed > 0` signale une dérive.
- **Le même code sert à détecter et à corriger.** `ansible-playbook site.yml --limit n2` a remis 768, et le passage suivant redonne `changed=0` partout.

### Sa limite : ce qu'il ne détecte pas

**Il ne voit que ce que le code décrit.** Tout ce qui est **hors du périmètre du rôle** lui est invisible. Test fait : un fichier ajouté à la main dans `/etc/nginx/conf.d/rogue.conf` donne `changed=0`. Il en va de même pour :
- un paquet installé en plus ;
- une autre directive de `nginx.conf` (seule la ligne `worker_connections` est gérée par `lineinfile`) ;
- une tâche cron, un utilisateur ou une règle de pare-feu.

**Il ne vérifie pas l'état d'exécution réel.** Un nginx qui tourne avec une ancienne configuration non rechargée n'est pas signalé : le handler est volontairement sauté sur le nœud passif. Il en va de même pour un processus en mémoire.

**Certains modules ne savent pas simuler fidèlement.** `command` et `shell` sont sautés en mode check (le `nginx -t` affiche `skipping`). Une tâche qui dépend du résultat d'une autre peut aussi diverger.

**Il donne une photo à un instant donné.** Une dérive peut apparaître et disparaître entre deux audits.

On le complète avec la gestion « tout ou rien » des fichiers critiques (`template` du `nginx.conf` complet plutôt que `lineinfile`), avec des outils d'intégrité de fichiers (AIDE) et avec la supervision.
