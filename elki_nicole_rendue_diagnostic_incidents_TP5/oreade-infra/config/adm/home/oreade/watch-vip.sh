#!/bin/bash
# Moniteur de la VIP : une sonde HTTP toutes les 0,5 s, cadence fixe.
# Sortie : <horodatage> <code HTTP> <noeud X-Served-By>
# Une sonde en echec affiche le code 000  ->  grep -c ' 000' x 0,5 s = indisponibilite.
VIP="${1:-192.168.56.100}"
PERIOD_MS=500
while true; do
  t0=$(date +%s%3N)
  out=$(curl -s -o /dev/null --connect-timeout 0.4 -m 0.45 \
        -w '%{http_code} %header{x-served-by}' "http://$VIP/" 2>/dev/null)
  [ -z "$out" ] && out="000 "
  printf '%s %s\n' "$(date +%H:%M:%S.%3N)" "$out"
  el=$(( $(date +%s%3N) - t0 ))
  rest=$(( PERIOD_MS - el ))
  [ "$rest" -gt 0 ] && sleep "0.$(printf '%03d' "$rest")"
done
