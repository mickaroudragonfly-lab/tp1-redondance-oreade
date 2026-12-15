# TP2 — La directive `two_node: 1`

## Ce que `pcs` a écrit

```
quorum {
    provider: corosync_votequorum
    two_node: 1
}
```

`corosync-quorumtool -s` confirme son effet :

```
Expected votes:   2
Total votes:      2
Quorum:           1
Flags:            2Node Quorate WaitForAll
```

## Ce qu'elle change au calcul du quorum

Sans la directive, votequorum applique la règle de la majorité stricte : quorum = ⌊votes attendus / 2⌋ + 1.

- Avec 2 nœuds d'un vote chacun, le quorum vaut 2 : il faut que **les deux** nœuds soient présents.
- Si un nœud tombe, le survivant n'a plus qu'un vote sur deux. Il n'a donc plus le quorum, et Pacemaker arrête les ressources.
- Un cluster à deux nœuds sans `two_node` ne tolère donc **aucune** panne. Il est moins disponible qu'un serveur seul.

`two_node: 1` force le quorum à **1**. Un nœud seul reste « quorate » : c'est ce qui permet de basculer quand l'autre disparaît. On le voit dans le journal de la mission 3.3 : après la perte de n2, n1 garde `partition with quorum` et reprend le groupe.

La directive active aussi automatiquement **`wait_for_all`** (flag `WaitForAll`). Au premier démarrage du cluster, le quorum n'est accordé qu'une fois que **tous** les nœuds se sont vus au moins une fois. Après, un nœud seul peut continuer. Cela évite qu'un nœud qui démarre seul, coupé de l'autre, prenne les ressources pendant que l'autre les a déjà.

## Pourquoi elle est nécessaire

Elle est nécessaire parce qu'avec deux nœuds, la majorité est impossible dès qu'un nœud manque. Sans elle, le cluster est inutile.

## Pourquoi elle est dangereuse

Elle renonce à l'arbitrage par la majorité. Si le **lien** entre n1 et n2 est coupé alors que les deux nœuds sont vivants :

- chacun voit l'autre disparaître ;
- chacun a 1 vote ≥ quorum 1, donc chacun se croit légitime ;
- les deux démarrent la VIP et nginx : c'est un **split-brain**, avec deux serveurs qui répondent à la même adresse. C'est exactement la situation du TP1.

Avec deux nœuds, la seule chose qui départage les nœuds est le **fencing** : le premier qui tue l'autre (STONITH) gagne. C'est pourquoi `two_node` n'est sûr **qu'avec du fencing**. Dans ce lab, on cumule trois réglages :

- `two_node: 1` ;
- `stonith-enabled=false` (pas de fencing) ;
- `no-quorum-policy=ignore`.

Plus rien n'empêche donc le split-brain. Le journal le montre d'ailleurs : `Blind faith: not fencing unseen nodes`.

Les contre-mesures réelles sont les suivantes :

- un vrai fencing (IPMI, PDU, `fence_vbox`…) ;
- ou un **troisième vote** externe (`corosync-qdevice` / qnetd sur adm), ce qui permet de retirer `two_node` et de retrouver une vraie majorité (prévu au TP5) ;
- un second lien corosync (knet sait gérer plusieurs liens) réduit aussi le risque de coupure du lien.
