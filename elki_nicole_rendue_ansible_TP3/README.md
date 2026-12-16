# TP3 — Ansible pour l'automatisation des tâches d'administration

Module : Architecture de systèmes répartis (BTC2), jour 3.

## Environnement

- Contrôleur : `adm` (ansible-core 2.14.18), dépôt `~oreade/oreade-infra`.
- Nœuds gérés : `n1` et `n2` (compte `ansible`, clé ed25519, sudo NOPASSWD), membres du cluster `oreade-ha` du TP2.

## Livrables

| # | Livrable demandé | Fichier |
|---|---|---|
| 1 | Arborescence du dépôt, hors `.git` | `tp3-oreade-infra.tgz` |
| 2 | `ansible-inventory --graph`, `ansible web -m ping` (+ `setup`, `crm_node -l`) | `tp3-inventaire.txt` |
| 3 | `--check --diff` initial, puis les récapitulatifs `changed=0` | `tp3-idempotence.txt` |
| 4 | Log du moniteur de VIP pendant le rolling update, avec les comptages | `tp3-rolling.log` |
| 5 | Questions 2.2, 3.3 et bonus | `tp3-reponses.md` |
| 6 | `git log --oneline` | `tp3-git-log.txt` |
| 7 | Snapshot `fin-TP3` | pris sur les 3 VM |

## Preuves complémentaires

| Fichier | Contenu |
|---|---|
| `tp3-rolling-playbook.txt` | Sortie complète de `ansible-playbook rolling-update.yml` (n1 puis n2) |
| `tp3-etat-final.txt` | `X-App-Version: 1.1`, la version dans `index.html` sur les 2 nœuds, `pcs status nodes`, `pcs constraint --full` |
| `tp3-bonus.txt` | Secret chiffré par ansible-vault, dérive simulée, détectée puis corrigée, et limite de l'audit |

## Critères de réussite

- [x] `ansible web -m ping` renvoie `pong` sur n1 et n2, sans mot de passe
- [x] Deux passages de `site.yml` : `changed=0` au second (et au troisième)
- [x] `systemctl is-enabled nginx` reste `disabled` sur les deux nœuds après le playbook
- [x] `curl -D- http://192.168.56.100/` renvoie `X-App-Version: 1.1`
- [x] Les deux nœuds servent la version 1.1 (`grep` dans `index.html`)
- [x] `tp3-rolling.log` : **0 ligne 5xx**, 12 lignes `000` (deux coupures de ~3 s, une par bascule)
- [x] `pcs status nodes` : aucun nœud en standby
- [x] Dépôt `oreade-infra` : 3 commits (v1.0, 1.1 rolling update, secret chiffré)

## Écarts avec l'énoncé

**Diffusion de la clé (1.1).** Je n'ai pas créé de mot de passe provisoire pour `ansible` ni utilisé `ssh-copy-id`. La clé publique de `oreade@adm` a été déposée directement dans `/home/ansible/.ssh/authorized_keys` (mode 600) par le compte d'administration du lab. Résultat : le compte `ansible` n'a **aucun mot de passe utilisable**, ce qui est plus strict que l'énoncé.

**Préparation des VM.**
- Le répertoire `/home/oreade` d'adm appartenait à root, une conséquence de ma préparation des VM au TP1. Ansible ne pouvait pas y créer `~/.ansible`. Corrigé avec `chown`.
- L'horloge des VM a été resynchronisée avant les `apt`, comme au TP2.

**Vault (bonus).** J'ai utilisé `ansible-vault encrypt` avec `--vault-password-file`, au lieu de `create` et `--ask-vault-pass` qui sont interactifs. Le fichier de mot de passe est hors du dépôt, en mode 600. Le dépôt et l'archive ne contiennent que le fichier chiffré.

**Contrainte `prefers n1=50`.** Elle vient du bonus du TP2 et a été conservée volontairement. Ce n'est pas un résidu de `move`.
