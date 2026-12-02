# Rapport de tests — LabForge_Entreprise

> LabForge – PME 2 sites, OSPF + NAT + DHCP relais + ACL

- **Date** : 02.12.2026 09:22
- **Serveur GNS3** : 2.2.61
- **Équipements** : 9 · **liens** : 9
- **Résultat** : **19/19 vérifications réussies** (✅ tout est vert) — durée 192s

## Topologie

```mermaid
graph LR
  ISP["ISP<br/>c7200"]
  EDGE["EDGE<br/>c7200 · OSPF · NAT"]
  CORE1["CORE1<br/>c7200 · OSPF · DHCP"]
  CORE2["CORE2<br/>c7200 · OSPF · ACL"]
  SW_A{{"SW-A"}}
  SW_B{{"SW-B"}}
  PCA(["PCA<br/>DHCP"])
  PCB(["PCB<br/>DHCP"])
  SRV_B(["SRV-B<br/>192.168.20.50/24"])
  ISP ---|"Fa0/0 – Fa0/0<br/>203.0.113.0/30"| EDGE
  EDGE ---|"Fa1/0 – Fa1/0<br/>10.0.1.0/30"| CORE1
  EDGE ---|"Fa1/1 – Fa1/0<br/>10.0.2.0/30"| CORE2
  CORE1 ---|"Fa1/1 – Fa1/1<br/>10.0.12.0/30"| CORE2
  CORE1 ---|"Fa0/0 – e0"| SW_A
  PCA ---|"e0 – e1"| SW_A
  CORE2 ---|"Fa0/0 – e0"| SW_B
  PCB ---|"e0 – e1"| SW_B
  SRV_B ---|"e0 – e2"| SW_B
```

## Résultats

| # | Étape | Type | Résultat | Durée | Détail |
|---|---|---|:---:|---:|---|
| 1 | Convergence initiale (PCB -> Internet) | convergence | ✅ | 1.9s | 8.8.8.8 joignable après 1.2s (1 essais) |
| 2 | EDGE a 2 voisins OSPF FULL | vérif. show | ✅ | 1.7s | « FULL/ » ×2 trouvé |
| 3 | Route par défaut apprise par OSPF sur CORE1 | vérif. show | ✅ | 1.6s | « O\*E2\s+0\.0\.0\.0/0 » trouvé |
| 4 | 2 baux DHCP (local + relais) sur CORE1 | vérif. show | ✅ | 0.1s | « 192\.168\.(10\|20)\.1\d\d » ×2 trouvé |
| 5 | PCA -> PCB (inter-sites via OSPF) | ping | ✅ | 6.0s | 5/5 réponses vers PCB (192.168.20.100), attendu : succès |
| 6 | PCB -> Internet (NAT/PAT) | ping | ✅ | 5.3s | 5/5 réponses vers 8.8.8.8, attendu : succès |
| 7 | Traduction PAT visible sur EDGE | vérif. show | ✅ | 0.1s | « icmp 203\.0\.113\.1: » trouvé |
| 8 | PCB -> SRV-B (même LAN) | ping | ✅ | 5.0s | 5/5 réponses vers SRV-B (192.168.20.50), attendu : succès |
| 9 | PCA -> SRV-B bloqué par l'ACL | ping | ✅ | 6.2s | 0/5 réponses vers SRV-B (192.168.20.50), attendu : échec |
| 10 | Compteur de l'ACL incrémenté | vérif. show | ✅ | 1.7s | « deny icmp .* \(\d+ match » trouvé |
| 11 | L'ISP ne route pas les adresses privées | ping | ✅ | 6.6s | 0/5 réponses vers 192.168.10.1, attendu : échec |
| 12 | Chemin nominal PCA -> Internet par le lien direct | traceroute | ✅ | 0.4s | chemin : 192.168.10.1 → 10.0.1.1 → 8.8.8.8 |
| 13 | Coupure du câble EDGE-CORE1 | panne | ⚙️ | 0.0s | lien EDGE:FastEthernet1/0 ↔ CORE1:FastEthernet1/0 coupé (câble suspendu) |
| 14 | Reconvergence après coupure de câble | convergence | ✅ | 42.8s | 8.8.8.8 joignable après 42.8s (17 essais) |
| 15 | Nouveau chemin via CORE2 | traceroute | ✅ | 0.6s | chemin : 192.168.10.1 → 10.0.12.2 → 10.0.2.1 → 8.8.8.8 |
| 16 | CORE1 n'a plus qu'un voisin | vérif. show | ✅ | 0.2s | « FULL/ » ×1 trouvé |
| 17 | Réparation du câble | réparation | ⚙️ | 0.0s | lien EDGE:FastEthernet1/0 ↔ CORE1:FastEthernet1/0 rétabli |
| 18 | Attente de la réadjacence | pause | ⚙️ | 50.0s | pause de 50s |
| 19 | EDGE retrouve ses 2 voisins | vérif. show | ✅ | 0.2s | « FULL/ » ×2 trouvé |
| 20 | Retour au chemin nominal | traceroute | ✅ | 0.4s | chemin : 192.168.10.1 → 10.0.1.1 → 8.8.8.8 |
| 21 | Shutdown de CORE1 Fa1/0 | shutdown | ⚙️ | 1.0s | CORE1:FastEthernet1/0 shutdown |
| 22 | Reconvergence après shutdown | convergence | ✅ | 8.9s | 8.8.8.8 joignable après 8.9s (4 essais) |
| 23 | Réactivation de CORE1 Fa1/0 | no shutdown | ⚙️ | 0.9s | CORE1:FastEthernet1/0 no shutdown |
| 24 | Attente de la réadjacence (2) | pause | ⚙️ | 50.0s | pause de 50s |
| 25 | Lab revenu à l'état nominal | vérif. show | ✅ | 0.3s | « FULL/ » ×2 trouvé |

## Mesures

- **Convergence initiale (PCB -> Internet)** : 1.2 s
- **Reconvergence après coupure de câble** : 42.8 s
- **Reconvergence après shutdown** : 8.9 s

## Sorties des équipements

### 1. Convergence initiale (PCB -> Internet)

```
PCB> ping 8.8.8.8 -c 1
84 bytes from 8.8.8.8 icmp_seq=1 ttl=253 time=121.216 ms
```

### 2. EDGE a 2 voisins OSPF FULL

```
EDGE#show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
3.3.3.3           1   FULL/DR         00:00:31    10.0.2.2        FastEthernet1/1
2.2.2.2           1   FULL/DR         00:00:30    10.0.1.2        FastEthernet1/0
```

### 3. Route par défaut apprise par OSPF sur CORE1

```
CORE1#show ip route ospf
Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP
       D - EIGRP, EX - EIGRP external, O - OSPF, IA - OSPF inter area 
       N1 - OSPF NSSA external type 1, N2 - OSPF NSSA external type 2
       E1 - OSPF external type 1, E2 - OSPF external type 2
       i - IS-IS, su - IS-IS summary, L1 - IS-IS level-1, L2 - IS-IS level-2
       ia - IS-IS inter area, * - candidate default, U - per-user static route
       o - ODR, P - periodic downloaded static route, H - NHRP, l - LISP
       + - replicated route, % - next hop override

Gateway of last resort is 10.0.1.1 to network 0.0.0.0

O*E2  0.0.0.0/0 [110/1] via 10.0.1.1, 00:00:20, FastEthernet1/0
      10.0.0.0/8 is variably subnetted, 5 subnets, 2 masks
O        10.0.2.0/30 [110/2] via 10.0.12.2, 00:00:30, FastEthernet1/1
                     [110/2] via 10.0.1.1, 00:00:20, FastEthernet1/0
O     192.168.20.0/24 [110/2] via 10.0.12.2, 00:00:30, FastEthernet1/1
```

### 4. 2 baux DHCP (local + relais) sur CORE1

```
CORE1#show ip dhcp binding
Bindings from all pools not associated with VRF:
IP address      Client-ID/ 		Lease expiration 	Type       State      Interface
		Hardware address/
		User name
192.168.10.100  0100.5079.6668.00       Dec 03 2026 08:18 AM    Automatic  Active     FastEthernet0/0
192.168.20.100  0100.5079.6668.01       Dec 03 2026 08:18 AM    Automatic  Active     Unknown
```

### 5. PCA -> PCB (inter-sites via OSPF)

```
PCA> ping 192.168.20.100 -c 5
84 bytes from 192.168.20.100 icmp_seq=1 ttl=62 time=38.982 ms
84 bytes from 192.168.20.100 icmp_seq=2 ttl=62 time=39.112 ms
84 bytes from 192.168.20.100 icmp_seq=3 ttl=62 time=30.599 ms
84 bytes from 192.168.20.100 icmp_seq=4 ttl=62 time=29.548 ms
84 bytes from 192.168.20.100 icmp_seq=5 ttl=62 time=37.189 ms
```

### 6. PCB -> Internet (NAT/PAT)

```
PCB> ping 8.8.8.8 -c 5
84 bytes from 8.8.8.8 icmp_seq=1 ttl=253 time=63.105 ms
84 bytes from 8.8.8.8 icmp_seq=2 ttl=253 time=36.101 ms
84 bytes from 8.8.8.8 icmp_seq=3 ttl=253 time=33.148 ms
84 bytes from 8.8.8.8 icmp_seq=4 ttl=253 time=29.503 ms
84 bytes from 8.8.8.8 icmp_seq=5 ttl=253 time=25.557 ms
```

### 7. Traduction PAT visible sur EDGE

```
EDGE#show ip nat translations
Pro Inside global         Inside local          Outside local         Outside global
icmp 203.0.113.1:1024     192.168.20.100:28372  8.8.8.8:28372         8.8.8.8:1024
icmp 203.0.113.1:1025     192.168.20.100:31188  8.8.8.8:31188         8.8.8.8:1025
icmp 203.0.113.1:1026     192.168.20.100:31444  8.8.8.8:31444         8.8.8.8:1026
icmp 203.0.113.1:1027     192.168.20.100:31700  8.8.8.8:31700         8.8.8.8:1027
icmp 203.0.113.1:1028     192.168.20.100:31956  8.8.8.8:31956         8.8.8.8:1028
icmp 203.0.113.1:1029     192.168.20.100:32212  8.8.8.8:32212         8.8.8.8:1029
```

### 8. PCB -> SRV-B (même LAN)

```
PCB> ping 192.168.20.50 -c 5
84 bytes from 192.168.20.50 icmp_seq=1 ttl=64 time=0.469 ms
84 bytes from 192.168.20.50 icmp_seq=2 ttl=64 time=0.698 ms
84 bytes from 192.168.20.50 icmp_seq=3 ttl=64 time=0.726 ms
84 bytes from 192.168.20.50 icmp_seq=4 ttl=64 time=0.699 ms
84 bytes from 192.168.20.50 icmp_seq=5 ttl=64 time=0.705 ms
```

### 9. PCA -> SRV-B bloqué par l'ACL

```
PCA> ping 192.168.20.50 -c 5
192.168.20.50 icmp_seq=1 timeout
*10.0.12.2 icmp_seq=2 ttl=254 time=40.535 ms (ICMP type:3, code:13, Communication administratively prohibited)
*10.0.12.2 icmp_seq=3 ttl=254 time=18.733 ms (ICMP type:3, code:13, Communication administratively prohibited)
*10.0.12.2 icmp_seq=4 ttl=254 time=36.489 ms (ICMP type:3, code:13, Communication administratively prohibited)
*10.0.12.2 icmp_seq=5 ttl=254 time=14.624 ms (ICMP type:3, code:13, Communication administratively prohibited)
```

### 10. Compteur de l'ACL incrémenté

```
CORE2#show access-lists PROTECT-SRV
Extended IP access list PROTECT-SRV
    10 deny icmp 192.168.10.0 0.0.0.255 host 192.168.20.50 echo (4 matches)
    20 permit ip any any (12 matches)
```

### 11. L'ISP ne route pas les adresses privées

```
ISP#ping 192.168.10.1 repeat 5 timeout 1
Type escape sequence to abort.
Sending 5, 100-byte ICMP Echos to 192.168.10.1, timeout is 1 seconds:
.....
Success rate is 0 percent (0/5)
```

### 12. Chemin nominal PCA -> Internet par le lien direct

```
PCA> trace 8.8.8.8 -P 1 -m 8
trace to 8.8.8.8, 8 hops max (ICMP), press Ctrl+C to stop
 1   192.168.10.1   35.215 ms  10.368 ms  11.666 ms
 2   10.0.1.1   47.082 ms  24.496 ms  23.530 ms
 3   8.8.8.8   95.728 ms  33.612 ms  33.534 ms
```

### 14. Reconvergence après coupure de câble

```
PCA> ping 8.8.8.8 -c 1
8.8.8.8 icmp_seq=1 timeout
PCA> ping 8.8.8.8 -c 1
8.8.8.8 icmp_seq=1 timeout
PCA> ping 8.8.8.8 -c 1
84 bytes from 8.8.8.8 icmp_seq=1 ttl=252 time=107.599 ms
```

### 15. Nouveau chemin via CORE2

```
PCA> trace 8.8.8.8 -P 1 -m 8
trace to 8.8.8.8, 8 hops max (ICMP), press Ctrl+C to stop
 1   192.168.10.1   76.102 ms  12.516 ms  11.170 ms
 2   10.0.12.2   35.159 ms  23.298 ms  23.786 ms
 3   10.0.2.1   48.570 ms  48.560 ms  35.113 ms
 4   8.8.8.8   46.892 ms  45.485 ms  48.136 ms
```

### 16. CORE1 n'a plus qu'un voisin

```
CORE1#show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
3.3.3.3           1   FULL/DR         00:00:35    10.0.12.2       FastEthernet1/1
```

### 19. EDGE retrouve ses 2 voisins

```
EDGE#show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
3.3.3.3           1   FULL/DR         00:00:37    10.0.2.2        FastEthernet1/1
2.2.2.2           1   FULL/DR         00:00:38    10.0.1.2        FastEthernet1/0
```

### 20. Retour au chemin nominal

```
PCA> trace 8.8.8.8 -P 1 -m 8
trace to 8.8.8.8, 8 hops max (ICMP), press Ctrl+C to stop
 1   192.168.10.1   15.384 ms  11.481 ms  11.236 ms
 2   10.0.1.1   36.397 ms  22.108 ms  22.701 ms
 3   8.8.8.8   58.344 ms  34.100 ms  46.441 ms
```

### 21. Shutdown de CORE1 Fa1/0

```
CORE1#configure terminal
Enter configuration commands, one per line.  End with CNTL/Z.
CORE1(config)#interface FastEthernet1/0
CORE1(config-if)#shutdown
CORE1(config-if)#end
```

### 22. Reconvergence après shutdown

```
PCA> ping 8.8.8.8 -c 1
8.8.8.8 icmp_seq=1 timeout
PCA> ping 8.8.8.8 -c 1
8.8.8.8 icmp_seq=1 timeout
PCA> ping 8.8.8.8 -c 1
84 bytes from 8.8.8.8 icmp_seq=1 ttl=252 time=34.307 ms
```

### 23. Réactivation de CORE1 Fa1/0

```
CORE1#configure terminal
Enter configuration commands, one per line.  End with CNTL/Z.
CORE1(config)#interface FastEthernet1/0
CORE1(config-if)#no shutdown
CORE1(config-if)#end
```

### 25. Lab revenu à l'état nominal

```
EDGE#show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
3.3.3.3           1   FULL/DR         00:00:33    10.0.2.2        FastEthernet1/1
2.2.2.2           1   FULL/BDR        00:00:30    10.0.1.2        FastEthernet1/0
```
