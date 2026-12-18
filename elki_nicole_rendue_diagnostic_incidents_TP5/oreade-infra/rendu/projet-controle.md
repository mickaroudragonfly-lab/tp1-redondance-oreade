# Projet — Contrôle conçu : « Saurez-vous qu'une bascule a eu lieu cette nuit ? »

## 1. La question et pourquoi elle compte

Une bascule réussie est **invisible** pour les trois déclencheurs du lot 3 :
- la VIP revient en 3 à 8 s, donc « VIP indisponible » (deux échecs à 30 s d'écart) ne se lève pas ;
- un seul nœud porte la VIP avant comme après, donc « split-brain » ne se lève pas non plus ;
- si le nœud tombé revient, « cluster dégradé » se résout tout seul.

Le matin, tout est vert. Pourtant, il s'est passé quelque chose : nginx a échoué deux fois (`migration-threshold=2`), ou un nœud a redémarré. Une bascule est un **symptôme d'une panne cachée** que la redondance a absorbée. Sans ce signal, on découvre le problème le jour où **les deux** nœuds ont le même défaut et où il n'y a plus de bascule possible. Le client a aussi pu subir quelques secondes de coupure. Pour un service réparti, savoir que la redondance **a servi** compte autant que savoir qu'elle **existe**.

## 2. Item et déclencheur

| | |
|---|---|
| **Items** | `cluster.vip.local` sur **n1** et sur **n2**. Agent Zabbix passif, intervalle 30 s, déjà collecté au lot 3 (UserParameter du rôle `monitoring`). |
| **Macro** | `{$BASCULE.FENETRE}` sur n1 et n2, **12h** en exploitation : la bascule reste signalée une nuit entière. On change la fenêtre sans toucher au déclencheur. |
| **Déclencheur** | `Bascule de la VIP OreadeTrack dans la fenetre {$BASCULE.FENETRE}` |
| **Expression** | `changecount(/n1/cluster.vip.local,{$BASCULE.FENETRE})>0 or changecount(/n2/cluster.vip.local,{$BASCULE.FENETRE})>0` |
| **Sévérité** | **Avertissement** |
| **Fermeture manuelle** | autorisée : l'astreinte acquitte et ferme après analyse, sans attendre 12 h |

**Pourquoi `changecount` sur les deux nœuds.** On compte les changements de valeur 0↔1 sur la période. Si n1 s'éteint brutalement, il ne remonte plus rien : c'est n2, passé de 0 à 1, qui porte la preuve. Le `or` couvre les deux sens de bascule.

**Pourquoi Avertissement.** Au moment de l'alerte, le service **fonctionne** : il est servi par l'autre nœud, sinon « VIP indisponible » (Désastre) aurait pris le relais. Il n'y a rien à réparer en urgence à 3 h du matin. Il faut en revanche **comprendre avant le prochain incident** : lire les failcounts et le journal Pacemaker dans la journée. Avertissement veut dire : tracé dans `alerts.log` et sur le tableau de bord, traité aux heures ouvrées. Haut ou Désastre réveilleraient quelqu'un pour un service rendu, ce qui est exactement la fatigue d'alerte dont parle le cours.

## 3. Preuve

Pour le test, la fenêtre a été réduite à **5 min** (`{$BASCULE.FENETRE}=5m`) afin de voir aussi la résolution. Elle a été remise ensuite à 12h.

```
17:16:26  pcs node standby n2            # la VIP quitte n2 pour n1
17:16:43 | PROBLEM: Bascule de la VIP OreadeTrack dans la fenetre 5m | Warning | n1 | Cluster : ce noeud porte la VIP=1 | event 112
17:16:49  pcs node unstandby n2          # n2 revient ; la VIP reste sur n1 (stickiness)
17:21:15 | RESOLVED: Bascule de la VIP OreadeTrack dans la fenetre 5m | duree 4m 32s | n1 | event 112
```

La bascule est détectée **17 s** après le déclenchement, et l'alerte se résout seule à la fin de la fenêtre. Au test de bout en bout du lot 3 (17:24:13, fenêtre 12h), le même déclencheur s'est levé 8 s après `pcs resource disable` (voir `tp4-alerts.log`).

## 4. Risque de faux positif et comment je le limite

| Faux positif | Parade |
|---|---|
| **Bascule planifiée** : rolling update du TP3 (`pcs node standby`), maintenance. L'alerte est juste mais attendue. | Ouvrir une **période de maintenance** Zabbix sur n1/n2 avant l'opération, ou fermer l'alerte à la main en notant « rolling update ». La sévérité Avertissement ne réveille personne. |
| **Arrêt volontaire** du groupe (`pcs resource disable`) : la valeur passe à 0 sans bascule. | Le déclencheur « VIP indisponible » (Désastre) s'affiche en même temps et oriente le diagnostic. Le runbook dit de vérifier qui porte la VIP **maintenant**. |
| **Agent muet** (nœud éteint) : pas de faux changement, `changecount` ne compte que des valeurs reçues. | Couvert par le `or` sur l'autre nœud. |
| **Alerte qui dure 12 h** et masque une seconde bascule. | Fermeture manuelle autorisée après analyse. Une nouvelle bascule ouvre alors un nouvel événement. |

Le risque inverse, un faux négatif, existe pour une bascule aller-retour plus courte que l'intervalle de 30 s. Il est accepté : Pacemaker ne rebascule pas tout seul grâce à la stickiness, donc un aller-retour si rapide est improbable.

