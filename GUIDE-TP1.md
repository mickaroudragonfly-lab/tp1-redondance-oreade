# TP1 (nginx + keepalived/VRRP) : étapes qui ont marché, et pièges rencontrés

## 0. Environnement (si les VM n'existent pas)
- VirtualBox 7.2 sous Windows. Le réseau host-only "VirtualBox Host-Only Ethernet Adapter" a l'hôte en 192.168.56.1.
- Partir de l'image cloud officielle Debian 12 : https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-generic-amd64.tar.xz
  - vérifier le SHA512 avec le fichier SHA512SUMS du même dossier ;
  - extraire avec `tar -xf` (on obtient disk.raw) ;
  - convertir : `VBoxManage convertfromraw disk.raw base.vdi --format VDI`.
- Pour chaque VM (oreade-adm .10, oreade-n1 .11, oreade-n2 .12) :
  - `clonemedium` de base.vdi, puis `modifymedium --resize 8192` ;
  - NIC1 en NAT (donne enp0s3, l'accès Internet pour apt), NIC2 en host-only (donne **enp0s8**, l'interface du TP) ;
  - carte réseau type 82540EM, 768 Mo de RAM.
- Configuration par cloud-init NoCloud : un ISO avec le label `cidata` (fichiers meta-data, user-data, network-config) monté en lecteur DVD.
  - Sous Windows, l'ISO se crée avec le COM `IMAPI2FS.MsftFileSystemImage` (FileSystemsToCreate=3, VolumeName='cidata'), plus un petit helper C# pour écrire l'IStream dans un fichier.
  - network-config v2 : enp0s3 en DHCP, enp0s8 en IP fixe.
  - user-data :
    - un utilisateur `sysops` avec sudo NOPASSWD et une clé SSH ed25519 générée pour le lab ;
    - un utilisateur `oreade` ;
    - `/etc/hosts` avec adm, n1, n2 et www.oreade.lab=192.168.56.100 ;
    - paquets curl, arping, tcpdump.
  - L'erreur cloud-init sur `locale fr_FR` est sans gravité.
- Script `/home/oreade/watch-vip.sh` sur adm (le README ne le fournissait pas) :
  - une sonde toutes les 0,5 s à cadence fixe : `curl --connect-timeout 0.4 -m 0.45 -w '%{http_code} %header{x-served-by}'` ;
  - format de sortie `HH:MM:SS.mmm CODE NOEUD`, avec le code `000` en cas d'échec, pour que `grep -c ' 000'` fonctionne.

## 1. PIÈGE PRINCIPAL : la VIP 192.168.56.100 est déjà prise
Le serveur DHCP host-only de VirtualBox utilise par défaut **192.168.56.100**. Symptôme : `curl` vers la VIP renvoie "Connection refused" depuis adm, alors que l'hôte obtient la page, et `arping` montre deux MAC.
- Diagnostic : `VBoxManage list dhcpservers` affiche `Dhcpd IP: 192.168.56.100`.
- Correction : `VBoxManage dhcpserver modify --network="HostInterfaceNetworking-VirtualBox Host-Only Ethernet Adapter" --disable`, puis éteindre et redémarrer les VM.

## 2. Pièges pour piloter les VM depuis PowerShell
- PowerShell 5.1 ajoute des CRLF **et un BOM** quand on envoie un script en stdin à ssh. Envoyer le script puis exécuter côté VM :
  `$script | ssh ... "tr -d '\r' | sed '1s/^\xEF\xBB\xBF//' > /tmp/job.sh; sudo bash /tmp/job.sh"`
- Pour écrire des fichiers en LF sans BOM : `[IO.File]::WriteAllText(path, text -replace "`r`n","`n", (New-Object Text.UTF8Encoding $false))`.
- Le caractère `|` entre guillemets dans une commande ssh passée directement est mal interprété : passer par la méthode stdin ci-dessus.

## 3. Missions (suivre l'énoncé à la lettre)
- **M1** : nginx sur n1 et n2 (site `oreade`, /health, /uploads), puis les 3 curl depuis adm.
- **M2** : `chk_oreade.sh` (chmod 755, propriétaire root), puis keepalived.conf.
  - n1 : MASTER, priorité 150 ; n2 : BACKUP, priorité 100 ; vrid 51, auth Oreade26, `weight -60`, `fall 2`, `rise 2`, `interval 2`.
  - Valider avec `keepalived -t -f /etc/keepalived/keepalived.conf` avant `systemctl enable --now keepalived`.
  - Vérifier que la VIP n'apparaît que sur n1 (`ip -4 addr`).
- **M3.1** : lancer le moniteur sur adm en arrière-plan :
  `nohup bash -c "timeout 25 /home/oreade/watch-vip.sh > /tmp/tp1-bascule-service.log" &`
  puis `systemctl stop nginx` sur n1. Résultat obtenu : **12 échecs, soit 6,0 s**.
- **M3.2** : `VBoxManage controlvm "oreade-n1" poweroff` pendant que le moniteur tourne. Résultat : **6 échecs, soit 3,0 s**.
  - Pour voir la préemption au redémarrage de n1, il faut un moniteur d'au moins 130 s, car le boot dure environ 80 s.
- **M3.3** : déposer un upload sur n1, faire basculer, et constater que le fichier a disparu côté n2.
- Preuves pour le tableau des limites :
  - **split-brain** : sur chaque nœud, `nft add table inet partition; nft add chain inet partition in '{ type filter hook input priority 0; }'; nft add rule inet partition in ip saddr <autre_noeud> ip protocol vrrp drop`. La VIP apparaît alors sur les deux nœuds et `arping` montre 2 MAC. Annuler ensuite avec `nft delete table inet partition` ;
  - **VIP sans service** : arrêter nginx sur les deux nœuds ; n1 passe à 90 et n2 à 40, donc la VIP reste sur n1 avec le service mort ;
  - **flapping** : 3 cycles stop/start de nginx sur n1 donnent 6 bascules et 41 échecs.
- **Bonus** : répartiteur nginx sur adm, port 8080 (fichier annexe `oreade-lb`).

## 4. Snapshots
- **Éviter `snapshot take --live`** : il s'est bloqué indéfiniment ("livesnapshotting", fichier .sav à 0 octet) et a fallu tuer les processus VBoxHeadless de la VM.
- À la place : arrêter proprement les VM (`acpipowerbutton`), lancer `VBoxManage snapshot <vm> take "fin-TP1"`, puis redémarrer.

## 5. Explications attendues (pour tp1-rto.md)
- **Panne de service** : il y a deux étapes en série.
  1. Détection locale par le script (interval 2 × fall 2, environ 3 à 4 s), après quoi la priorité de n1 tombe à 150−60 = 90.
  2. n2 rejette les annonces de priorité inférieure et prend la VIP à l'expiration de son master_down timer : 3×advert_int + (256−100)/256 ≈ 3,6 s.
- **Panne brutale** : une seule étape. Les annonces s'arrêtent, n2 prend la VIP au bout de ≈ 3,6 s.
- **weight −20** : 150−20 = 130 > 100, donc n1 garde la VIP avec un service mort. Il faut |weight| > 150−100 = 50.
- **Préemption** : n1 reprend la VIP à son retour, d'où une bascule inutile. Contre-mesure : `nopreempt` avec `state BACKUP` sur les deux nœuds, ou `preempt_delay`.
