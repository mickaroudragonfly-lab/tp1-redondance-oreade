#!/usr/bin/env python3
"""Configuration de la supervision Oreade par l'API Zabbix 7.0 (rejouable).

Usage (sur adm) :  ZBX_PASS='<mot de passe Admin>' python3 tools/zabbix-provision.py
Le mot de passe n'est jamais ecrit dans un fichier : il est lu dans l'environnement.

Cree ou met a jour : groupe Oreade, hotes n1/n2 (agent passif), items du service et du cluster,
4 declencheurs, type de media « fichier » + action, tableau de bord « Oreade - Exploitation ».
"""
import json, os, sys, urllib.request

URL = os.environ.get("ZBX_URL", "http://127.0.0.1:8080/api_jsonrpc.php")
RUNBOOK = "rendu/projet-runbook.md"
VIP = "192.168.56.100"
NODES = {"n1": "192.168.56.11", "n2": "192.168.56.12"}
TOKEN = None


def api(method, params):
    headers = {"Content-Type": "application/json-rpc"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
    rep = json.load(urllib.request.urlopen(urllib.request.Request(URL, body, headers)))
    if "error" in rep:
        sys.exit(f"{method} : {rep['error']['data']}")
    return rep["result"]


def one(method, flt, **extra):
    res = api(method, {"filter": flt, **extra})
    return res[0] if res else None


TOKEN = api("user.login", {"username": "Admin", "password": os.environ["ZBX_PASS"]})

# --- Groupe et hotes ---------------------------------------------------------------------------
grp = one("hostgroup.get", {"name": ["Oreade"]})
gid = grp["groupid"] if grp else api("hostgroup.create", {"name": "Oreade"})["groupids"][0]
tpl = one("template.get", {"host": ["Linux by Zabbix agent"]})["templateid"]

hosts = {}
srv = one("host.get", {"host": ["Zabbix server"]}, selectInterfaces=["interfaceid"])
api("host.update", {"hostid": srv["hostid"], "name": "adm (Zabbix server)",
                    "groups": [{"groupid": gid}, {"groupid": one("hostgroup.get", {"name": ["Zabbix servers"]})["groupid"]}]})
hosts["Zabbix server"] = (srv["hostid"], srv["interfaces"][0]["interfaceid"])

for name, ip in NODES.items():
    h = one("host.get", {"host": [name]}, selectInterfaces=["interfaceid"])
    if not h:
        api("host.create", {"host": name, "groups": [{"groupid": gid}], "templates": [{"templateid": tpl}],
                            "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}]})
        h = one("host.get", {"host": [name]}, selectInterfaces=["interfaceid"])
    hosts[name] = (h["hostid"], h["interfaces"][0]["interfaceid"])

# Fenetre de detection d'une bascule (controle du lot 4.1), modifiable sans toucher au declencheur
for name in NODES:
    hid = hosts[name][0]
    m = one("usermacro.get", {"macro": "{$BASCULE.FENETRE}"}, hostids=hid)
    if not m:
        api("usermacro.create", {"hostid": hid, "macro": "{$BASCULE.FENETRE}", "value": "12h",
                                 "description": "Periode pendant laquelle une bascule de la VIP reste signalee"})

# --- Items -------------------------------------------------------------------------------------
ITEMS = [
    # hote, nom, cle, type (0 agent, 3 simple check), value_type (3 entier, 4 texte, 0 flottant), intervalle
    ("Zabbix server", "VIP OreadeTrack : service HTTP joignable", f"net.tcp.service[http,{VIP},80]", 3, 3, "30s"),
    ("Zabbix server", "VIP OreadeTrack : temps de reponse HTTP", f"net.tcp.service.perf[http,{VIP},80]", 3, 0, "30s"),
] + [
    (n, "Cluster : noeuds Online vus par ce noeud", "cluster.nodes.online", 0, 3, "30s") for n in NODES
] + [
    (n, "Cluster : ce noeud porte la VIP", "cluster.vip.local", 0, 3, "30s") for n in NODES
] + [
    (n, "nginx : etat systemd", "oreade.nginx.state", 0, 4, "60s") for n in NODES
]
itemids = {}
for host, name, key, typ, vt, delay in ITEMS:
    hid, ifid = hosts[host]
    it = one("item.get", {"key_": [key]}, hostids=hid)
    params = {"name": name, "delay": delay, "history": "31d"}
    if it:
        api("item.update", {"itemid": it["itemid"], **params})
        itemids[(host, key)] = it["itemid"]
    else:
        itemids[(host, key)] = api("item.create", {"hostid": hid, "interfaceid": ifid, "key_": key, "type": typ,
                                                   "value_type": vt, **params})["itemids"][0]

# --- Sondes HTTP ajoutees au Jour 5 (ORE-2041, ORE-2043) ---------------------------------------
# HTTP agent (type 19) : un echec (timeout, code != 200) rend l'item "non supporte" ; le premier
# pretraitement transforme cet echec en 0 pour que le declencheur puisse le voir.
HTTP_ITEMS = [
    ("VIP OreadeTrack : /health repond 200 en moins de 3 s", "oreade.vip.http200",
     f"http://{VIP}/health", "30s", 0, "return value.trim() == 'ok' ? 1 : 0;"),
    ("VIP OreadeTrack : page d'accueil / repond 200", "oreade.vip.home200",
     f"http://{VIP}/", "15s", 1, "return value.indexOf('200 OK') >= 0 ? 1 : 0;"),
]
srv_hid = hosts["Zabbix server"][0]
for name, key, url, delay, mode, js in HTTP_ITEMS:
    params = {"name": name, "url": url, "timeout": "3s", "status_codes": "200", "delay": delay,
              "history": "7d", "retrieve_mode": mode,
              "preprocessing": [{"type": 26, "params": "-1", "error_handler": 2, "error_handler_params": "0"},
                                {"type": 21, "params": js, "error_handler": 0, "error_handler_params": ""}]}
    it = one("item.get", {"key_": [key]}, hostids=srv_hid)
    if it:
        api("item.update", {"itemid": it["itemid"], **params})
    else:
        api("item.create", {"hostid": srv_hid, "key_": key, "type": 19, "value_type": 3, **params})

# --- Declencheurs ------------------------------------------------------------------------------
TRIGGERS = [
    ("OreadeTrack : la VIP accepte les connexions mais ne repond pas (HTTP)",
     "max(/Zabbix server/oreade.vip.http200,#2)=0", 5,
     "Ajoute apres ORE-2041 : net.tcp.service[http] restait a 1 alors que nginx etait gele."),
    ("OreadeTrack : erreurs intermittentes sur la page d'accueil",
     "count(/Zabbix server/oreade.vip.home200,2m,\"eq\",0)>=2", 3,
     "Ajoute apres ORE-2043 : /health restait a 200 alors que / renvoyait 502 une fois sur deux."),
    ("OreadeTrack : VIP indisponible pour les clients",
     f"max(/Zabbix server/net.tcp.service[http,{VIP},80],#2)=0", 5,
     "Deux controles HTTP consecutifs (30 s d'ecart) depuis adm echouent sur la VIP : le client voit le service coupe."),
    ("Cluster oreade-ha degrade : un seul noeud Online",
     "last(/n1/cluster.nodes.online)<2 or last(/n2/cluster.nodes.online)<2", 4,
     "Au moins un noeud ne voit plus son pair : le service tourne sans redondance."),
    ("Split-brain suspecte : VIP portee par 0 ou 2 noeuds",
     "last(/n1/cluster.vip.local)+last(/n2/cluster.vip.local)<>1"
     " and last(/n1/cluster.vip.local,#2)+last(/n2/cluster.vip.local,#2)<>1", 5,
     "La VIP doit etre portee par exactement un noeud. 0 = personne ne sert ; 2 = deux maitres (split-brain). "
     "Condition vraie sur deux mesures consecutives : une bascule normale (VIP en transit 1 a 5 s) ne declenche pas."),
    ("Bascule de la VIP OreadeTrack dans la fenetre {$BASCULE.FENETRE}",
     "changecount(/n1/cluster.vip.local,{$BASCULE.FENETRE})>0 or changecount(/n2/cluster.vip.local,{$BASCULE.FENETRE})>0", 2,
     "Le porteur de la VIP a change : bascule automatique ou manuelle. Le service a peut-etre ete coupe quelques secondes."),
]
triggerids = {}
for desc, expr, prio, comment in TRIGGERS:
    tr = api("trigger.get", {"search": {"description": desc.split(" :")[0].split(" dans")[0]}, "output": ["triggerid", "description"]})
    tr = [t for t in tr if t["description"] == desc]
    params = {"description": desc, "expression": expr, "priority": prio, "comments": comment,
              "url": RUNBOOK, "url_name": "Runbook d'astreinte", "manual_close": 1}
    if tr:
        api("trigger.update", {"triggerid": tr[0]["triggerid"], **params})
        triggerids[desc] = tr[0]["triggerid"]
    else:
        triggerids[desc] = api("trigger.create", params)["triggerids"][0]

# --- Notification dans un fichier --------------------------------------------------------------
MT_NAME = "Fichier alerts.log"
mt = one("mediatype.get", {"name": [MT_NAME]})
msg = [
    {"eventsource": 0, "recovery": 0, "subject": "PROBLEM: {EVENT.NAME}",
     "message": "{EVENT.DATE} {EVENT.TIME} | {EVENT.SEVERITY} | {HOST.NAME} | {ITEM.NAME}={ITEM.LASTVALUE} | event {EVENT.ID} | runbook {TRIGGER.URL}"},
    {"eventsource": 0, "recovery": 1, "subject": "RESOLVED: {EVENT.NAME}",
     "message": "{EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME} | duree {EVENT.DURATION} | {HOST.NAME} | event {EVENT.ID}"},
]
mtp = {"name": MT_NAME, "type": 1, "status": 0, "exec_path": "notify-file.sh", "message_templates": msg,
       "parameters": [{"sortorder": 0, "value": "{ALERT.SENDTO}"}, {"sortorder": 1, "value": "{ALERT.SUBJECT}"},
                      {"sortorder": 2, "value": "{ALERT.MESSAGE}"}]}
if mt:
    api("mediatype.update", {"mediatypeid": mt["mediatypeid"], **mtp})
    mtid = mt["mediatypeid"]
else:
    mtid = api("mediatype.create", mtp)["mediatypeids"][0]

admin = one("user.get", {"username": ["Admin"]})["userid"]
api("user.update", {"userid": admin, "medias": [{"mediatypeid": mtid, "sendto": "astreinte-oreade", "active": 0,
                                                  "severity": 63, "period": "1-7,00:00-24:00"}]})

ACT_NAME = "Oreade : astreinte (alerts.log)"
act = one("action.get", {"name": [ACT_NAME]})
actp = {"name": ACT_NAME, "esc_period": "15m",
        "filter": {"evaltype": 0, "conditions": [{"conditiontype": 0, "operator": 0, "value": gid}]},
        "operations": [{"operationtype": 0, "opmessage": {"default_msg": 1, "mediatypeid": mtid},
                        "opmessage_usr": [{"userid": admin}]}],
        "recovery_operations": [{"operationtype": 11, "opmessage": {"default_msg": 1}}]}
if act:
    api("action.update", {"actionid": act["actionid"], **{k: v for k, v in actp.items() if k != "name"}})
else:
    api("action.create", {"eventsource": 0, "status": 0, **actp})

# --- Tableau de bord ---------------------------------------------------------------------------
DB_NAME = "Oreade - Exploitation"
def item_widget(name, host, key, x, y):
    return {"type": "item", "name": name, "x": x, "y": y, "width": 18, "height": 3,
            "fields": [{"type": 4, "name": "itemid.0", "value": itemids[(host, key)]},
                       {"type": 0, "name": "show.0", "value": 2}, {"type": 0, "name": "show.1", "value": 4}]}

widgets = [
    item_widget("Le service repond-il ? (VIP vue de adm)", "Zabbix server", f"net.tcp.service[http,{VIP},80]", 0, 0),
    item_widget("Temps de reponse VIP (s)", "Zabbix server", f"net.tcp.service.perf[http,{VIP},80]", 18, 0),
    item_widget("Noeuds Online (vu par n1)", "n1", "cluster.nodes.online", 36, 0),
    item_widget("Noeuds Online (vu par n2)", "n2", "cluster.nodes.online", 54, 0),
    {"type": "problems", "name": "Problemes en cours (Oreade)", "x": 0, "y": 3, "width": 36, "height": 6,
     "fields": [{"type": 2, "name": "groupids.0", "value": gid}, {"type": 0, "name": "show_timeline", "value": 1}]},
    {"type": "svggraph", "name": "Qui porte la VIP ? (cluster.vip.local)", "x": 36, "y": 3, "width": 36, "height": 6,
     "fields": [{"type": 1, "name": "ds.0.hosts.0", "value": "n1"}, {"type": 1, "name": "ds.0.hosts.1", "value": "n2"},
                {"type": 1, "name": "ds.0.items.0", "value": "Cluster : ce noeud porte la VIP"},
                {"type": 1, "name": "ds.0.color", "value": "1A7C11"}, {"type": 0, "name": "ds.0.type", "value": 0}]},
    {"type": "hostavail", "name": "Agents (ZBX)", "x": 0, "y": 9, "width": 36, "height": 3,
     "fields": [{"type": 2, "name": "groupids.0", "value": gid}]},
]
dash = one("dashboard.get", {"name": DB_NAME})
dp = {"name": DB_NAME, "display_period": 30, "auto_start": 1, "pages": [{"widgets": widgets}]}
if dash:
    api("dashboard.update", {"dashboardid": dash["dashboardid"], **dp})
else:
    api("dashboard.create", dp)

print("OK : hotes", {k: v[0] for k, v in hosts.items()}, "| declencheurs", len(triggerids), "| media", mtid)
