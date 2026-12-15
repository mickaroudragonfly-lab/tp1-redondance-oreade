# TP2 — Les trois bascules et leur coût (mission 3)

## Méthode de mesure

- Sur adm, `/home/oreade/watch-vip.sh` interroge la VIP toutes les 0,5 s (cadence fixe), avec un timeout de 0,45 s.
- Chaque ligne affiche l'heure, le code HTTP et le nœud qui répond (en-tête `X-Served-By`).
- L'indisponibilité est comptée avec `grep -c ' 000\| 50[0-9]'`. Chaque ligne en échec vaut environ 0,5 s.
- La précision est donc d'environ ± 0,5 s.

## Tableau de synthèse (3.4)

| Scénario | RTO mesuré | Mécanisme de détection | Visible du client ? |
|---|---|---|---|
| 3.1 standby | **3,0 s** (6 échecs, 12:53:24.3 → 12:53:26.9), n1 → n2 | Aucune détection : c'est un ordre de l'administrateur. Pacemaker arrête le groupe sur n1 dans l'ordre inverse (nginx puis VIP), puis le démarre sur n2 (VIP puis nginx). | Oui, une coupure courte (~3 s), sans erreur 5xx. Les connexions en cours sont coupées. |
| 3.1 move | **3,0 s** (6 échecs, 12:54:32.3 → 12:54:34.9), n2 → n1 | Aucune détection : ordre administratif. `move-with-constraint` crée une contrainte `cli-prefer` de score INFINITY sur n1, ce qui provoque la même séquence arrêt/démarrage. | Oui, ~3 s. |
| 3.2 1ᵉʳ kill | **7,5 s** (15 échecs, 12:55:17.8 → 12:55:24.9), reste sur n1 | L'opération `monitor` de `oreade_nginx` (toutes les 15 s) voit le service `not running`. Failcount n1 = 1, inférieur au `migration-threshold=2`, donc **redémarrage sur place**. | Oui. La durée dépend du moment du kill dans le cycle de 15 s du monitor : entre ~1 s et ~16 s. |
| 3.2 2ᵉ kill | **7,5 s** (15 échecs, 12:56:08.0 → 12:56:15.2), n1 → n2 | Même monitor (échec à 12:56:11). Failcount n1 = 2, ce qui atteint `migration-threshold=2` : n1 est interdit pour le groupe, qui **bascule sur n2**. | Oui, même fenêtre (0 à 15 s de détection, plus l'arrêt et le démarrage). |
| 3.3 poweroff | **7,5 s** (15 échecs, 12:57:09.3 → 12:57:16.0), n2 → n1 | **Corosync** : jeton non reçu (`token timed out (3000ms)`), puis `consensus` de 3600 ms. La nouvelle composition à 12:57:15 donne `Node n2 state is now lost`. Pacemaker démarre ensuite le groupe sur n1. | Oui, ~7 s. |

Journal de la 3.3 : voir `tp2-journal-poweroff.txt`.

## Points à retenir

**Le RTO matériel est fixé par corosync, pas par Pacemaker.**

- Il vaut à peu près token (3 s) + consensus (3,6 s), plus le démarrage du groupe, soit environ 7 s.
- C'est plus lent que le VRRP du TP1 (3 s), où le seul délai était le `master_down` d'environ 3,6 s avec `advert_int 1`.
- En échange, on a une vraie appartenance au cluster et un quorum.

**Le RTO applicatif dépend de l'intervalle du monitor (15 s).**

- Un monitor plus court détecte plus vite, mais charge davantage le système.
- Au TP1, le `vrrp_script` à 2 s avec `fall 2` donnait 6 s. Ici, on a mesuré 7,5 s, mais le pire cas atteint ~16 s.

**Le premier kill ne fait pas basculer.** Pacemaker **redémarre sur place**, ce que keepalived ne savait pas faire : il basculait à chaque échec. C'est `migration-threshold` qui décide quand abandonner le nœud.

**Pas de retour automatique.**

- Après le redémarrage du nœud éteint (n2), le groupe **reste sur n1**. Voir `tp2-retour.log` : 236 sondes, **0 échec**, toujours servies par n1.
- La raison est `resource-stickiness=100`. C'est l'inverse de la préemption VRRP du TP1, qui provoquait une seconde coupure au retour du MASTER.

## Écart avec l'énoncé

À la 3.3, l'énoncé éteint `oreade-n1`, mais il précise : « sur le nœud qui porte actuellement la VIP ».

- Après la 3.2, le groupe était sur **n2**. C'est donc `oreade-n2` qui a été éteint, puis redémarré.
- Le principe est identique, et le critère « le service ne revient pas tout seul » est vérifié dans ce sens.

## Fichiers de log

| Scénario | Fichier |
|---|---|
| 3.1 standby | `tp2-standby.log` |
| 3.1 move | `tp2-move.log` |
| 3.2 1ᵉʳ kill | `tp2-kill1.log` |
| 3.2 2ᵉ kill | `tp2-kill2.log` |
| 3.3 poweroff | `tp2-poweroff.log` |
| Retour du nœud (stickiness) | `tp2-retour.log` |
