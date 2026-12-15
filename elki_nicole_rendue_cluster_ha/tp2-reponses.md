# TP2 — Réponses aux questions à consigner

## Mission 1.3 — Que fait `two_node: 1` au calcul du quorum ?

Sans la directive, deux nœuds donnent un quorum de 2 (majorité stricte). Le survivant d'une panne perd donc le quorum et arrête les ressources.

`two_node: 1` abaisse le quorum à **1**. Un nœud seul reste quorate, ce qui permet la bascule. La directive active aussi `wait_for_all` : au démarrage initial, il faut avoir vu les deux nœuds.

**Nécessaire**, sinon aucune panne n'est tolérée.

**Dangereuse** : si le lien entre les nœuds est coupé, chacun se croit majoritaire et démarre les ressources (split-brain). Seul le fencing départage les nœuds, et il est désactivé ici.

L'explication complète, avec les sorties `corosync-quorumtool`, est dans `tp2-two-node.md`.

## Mission 2.4 — Quelle exigence du TP1 chaque élément satisfait-il ?

| Élément | Limite du TP1 (`tp1-limites.md`) | Comment il y répond |
|---|---|---|
| **Le groupe `oreade_web`** | « Rien ne garantit l'ordre VIP / service » : la VIP était restée 6 s sur un nœud sans nginx, et pouvait même être montée alors que nginx était arrêté partout. | Le groupe impose la **colocalisation**, donc la VIP et nginx sont toujours sur le même nœud. Il impose aussi l'**ordre** : démarrage VIP puis nginx, arrêt dans l'ordre inverse. `pcs constraint --full` est vide, car c'est le groupe qui porte ces règles. Si nginx échoue, c'est tout le groupe qui part, VIP comprise, et jamais la VIP seule. |
| **`resource-stickiness=100`** | « La préemption fait basculer le service inutilement » : un retour de n1 au TP1 provoquait une seconde coupure sans panne. | La ressource préfère rester là où elle tourne. Au redémarrage du nœud éteint (3.3), le groupe **ne revient pas**, avec 0 sonde en échec (`tp2-retour.log`). Le retour se fait par une action planifiée (`pcs resource move`). |
| **`migration-threshold=2`** (+ `failure-timeout=120s`) | « Aucun compteur d'échec, aucune politique de retentative » : nginx restait mort, et le flapping provoquait 6 bascules au TP1. | Au 1ᵉʳ échec, nginx **redémarre sur place** (failcount = 1). Au 2ᵉ, le nœud est **banni** pour le groupe, qui bascule (failcount = 2, `tp2-kill-failcount.txt`). Le compteur expire après 120 s, ou se remet à zéro avec `pcs resource cleanup`. Un nœud instable cesse donc de récupérer le service. |

Deux limites du TP1 ne sont **pas** encore traitées :

- **Le quorum réel.** `two_node` est actif sans fencing, avec `no-quorum-policy=ignore`, donc le split-brain reste possible. Ce sera le TP5 (qdevice).
- **L'état applicatif partagé.** Les uploads restent locaux à chaque nœud. Il n'y a encore aucune ressource de stockage dans le groupe.

## Mission 3.1 — Pourquoi `move-with-constraint` (et `ban`) doit toujours être suivi de `clear` ?

Ces deux commandes ne déplacent pas la ressource directement. Elles **écrivent une contrainte de localisation** dans le CIB, de score INFINITY, et c'est cette contrainte qui provoque le déplacement :

```
$ pcs resource move-with-constraint oreade_web n1
$ pcs constraint --full
Location Constraints:
  Resource: oreade_web
    Enabled on:
      Node: n1 (score:INFINITY) (role:Started) (id:cli-prefer-oreade_web)
```

`ban` crée l'inverse, `cli-ban-…` avec un score de -INFINITY sur le nœud. La contrainte **reste après le déplacement** : elle est permanente tant qu'on ne la retire pas.

Si on oublie `pcs resource clear` :

- **Après un `move` vers n1** : le groupe est cloué sur n1, avec un score INFINITY qui écrase la stickiness. À la prochaine panne de n1, il bascule bien sur n2, mais il **reviendra sur n1 dès son retour**, en provoquant une coupure non désirée. On retrouve la préemption du TP1.
- **Après un `ban` de n1** : n1 est exclu pour toujours. Le jour où n2 tombe, le groupe **n'a plus aucun nœud autorisé** et le service s'arrête complètement, alors que n1 est en parfait état.
- **Dans les deux cas**, la contrainte est invisible dans `pcs status`. On la découvre des mois plus tard pendant un incident. C'est pour cela que l'un des critères du TP est « aucune contrainte résiduelle laissée par un move ».

Depuis pcs 0.11, `pcs resource move` supprime automatiquement sa contrainte une fois la ressource déplacée. On l'a vérifié dans le bonus :

```
Location constraint to move resource 'oreade_web' has been created
Location constraint created to move resource 'oreade_web' has been removed
```

`move-with-constraint` et `ban` n'ont pas ce garde-fou. Après chacune de ces commandes : `pcs resource clear oreade_web`, puis `pcs constraint --full` pour vérifier que la liste est vide.

## Bonus — `prefers n1=50` face à `resource-stickiness=100`

**Prédiction** : 50 < 100, donc le groupe reste sur n2.

**Vérification avec `crm_simulate -LS`** : la `Transition Summary` est vide, donc aucun mouvement. Le CIB de production n'a pas été modifié (`tp2-bonus.txt`).

Les scores réels donnent un résultat plus fin que la prédiction. La stickiness d'un **groupe** est la **somme** des stickiness de ses membres : 2 ressources × 100 = **200** sur n2.

```
oreade_vip allocation score on n1: 50
oreade_vip allocation score on n2: 200
```

**Réponse** : non, le groupe ne revient pas sur n1. Pour qu'il revienne, le poids doit **dépasser 200**, c'est-à-dire valoir au moins 201. Un poids de 101, qui semble suffire au premier abord, ne suffit pas. Contre-test sur des **copies** du CIB (`pcs cluster cib` + `crm_simulate -x`) :

| Poids `prefers n1` | Score n1 / n2 | Transition |
|---|---|---|
| 50 | 50 / 200 | aucune |
| 150 | 150 / 200 | aucune |
| 200 | 200 / 200 | aucune (égalité : on reste en place) |
| **201** | 201 / 200 | **Move oreade_vip et oreade_nginx (n2 → n1)** |

Le poids de 50 répond exactement au besoin d'Oréade. n1 est **préféré** au placement initial, ou si l'on doit choisir entre deux nœuds sans historique. Mais il ne provoque **pas** de retour automatique.
