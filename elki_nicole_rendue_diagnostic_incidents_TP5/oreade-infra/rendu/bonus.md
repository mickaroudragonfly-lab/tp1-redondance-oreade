# Bonus — Supervision configurée par l'API Zabbix

Toute la configuration Zabbix du projet est **décrite dans du code**, sans clics dans le frontend : `tools/zabbix-provision.py`, en Python standard (aucune dépendance), via l'API JSON-RPC de Zabbix 7.0.

```
cd ~/oreade-infra
ZBX_PASS='<mot de passe Admin>' python3 tools/zabbix-provision.py
OK : hotes {'Zabbix server': '10084', 'n1': '10683', 'n2': '10684'} | declencheurs 4 | media 72
```

Le script crée ou met à jour :
- le groupe `Oreade` et les hôtes n1/n2 (interface agent 10050, modèle *Linux by Zabbix agent*) ;
- les items VIP (contrôle simple depuis adm), `cluster.nodes.online`, `cluster.vip.local` et `oreade.nginx.state` ;
- les 4 déclencheurs, avec un lien vers le runbook et la macro `{$BASCULE.FENETRE}` ;
- le média « Fichier alerts.log », la notification de l'utilisateur Admin et l'action d'astreinte (problème et résolution) ;
- le tableau de bord « Oreade - Exploitation ».

**Ce que ça apporte.**
- **Rejouable** : chaque objet est cherché avant d'être créé, donc deux passages de suite ne créent rien de plus. Vérifié en le lançant deux fois.
- **Versionné** : la supervision suit le même cycle que le code Ansible (revue, `git log`, retour arrière). Le changement du déclencheur split-brain (passage à deux mesures consécutives pour supprimer le faux positif de bascule) est un diff lisible plutôt qu'un clic oublié.
- **Reconstructible** : si la base Zabbix est perdue, une installation neuve (lot 1) suivie de ce script redonne la même supervision en quelques secondes.
- **Sans secret dans le dépôt** : le mot de passe est lu dans `ZBX_PASS`. Il n'est ni écrit dans le fichier ni passé en argument visible dans `ps`.

