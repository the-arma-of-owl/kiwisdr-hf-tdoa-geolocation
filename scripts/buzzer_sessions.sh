#!/bin/bash
# 17–20 UTC: RWM 4996 (:21 kalibrasyon) + Buzzer 4625 (:24, 90 s) — 6 alıcı, GDOP seçimi (beklenen 1σ 21.6 km; eski liste 25.4)
ST="pallas-kiwi.ddns.net:8073:FI_Pallas 91.234.129.51:8888:PL_Skopanie 212.52.246.172:8073:NL_Dokkum la6lunor.proxy.kiwisdr.com:8073:NO_Svelvik 185.238.204.191:8073:PL_Warszawa 21086.proxy.kiwisdr.com:8073:DK_Esbjerg"
cd "$(dirname "$0")/.."
for H in 17 18 19 20; do
  python3 -I -W ignore grgn/record.py --freq 4996 --name rwm4996 --at $H:21 --tlimit 30 $ST
  python3 -I -W ignore grgn/record.py --freq 4625 --name uvb76buzzer --at $H:24 --tlimit 90 $ST
done
