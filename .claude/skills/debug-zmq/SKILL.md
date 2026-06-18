---
name: debug-zmq
description: Diagnostique les problèmes de communication ZMQ entre le daemon srt-py et le dashboard. Invoquer quand le dashboard ne reçoit pas les données du daemon, ou quand les commandes n'atteignent pas le daemon.
---

Aide à diagnostiquer les problèmes ZMQ dans srt-py.

## Ports ZMQ du projet

| Port | Usage | Type |
|------|-------|------|
| 5555 | Daemon → Dashboard (status) | PUB/SUB |
| 5556 | Dashboard → Daemon (commandes) | PUSH/PULL |
| 5558 | GNU Radio → Daemon (I/Q avec tags) | ZMQ |
| 5559 | GNU Radio → Dashboard (I/Q sans tags) | ZMQ |
| 5561 | GNU Radio → Dashboard (spectre brut) | ZMQ |
| 5563 | GNU Radio → Dashboard (spectre calibré) | ZMQ |

## Diagnostic

1. **Vérifier les processus en cours**
   ```bash
   ps aux | grep -E "srt|python" | grep -v grep
   ```

2. **Vérifier les ports ouverts**
   ```bash
   ss -tlnp | grep -E "555[0-9]|556[0-9]"
   ```

3. **Tester la réception sur le port status (5555)**
   ```python
   import zmq, time
   ctx = zmq.Context()
   sock = ctx.socket(zmq.SUB)
   sock.connect("tcp://localhost:5555")
   sock.setsockopt(zmq.SUBSCRIBE, b"")
   sock.RCVTIMEO = 3000
   try:
       print(sock.recv_string())
   except zmq.Again:
       print("Rien reçu sur 5555 - daemon probablement pas démarré")
   ```

4. **Tester l'envoi d'une commande (port 5556)**
   ```python
   import zmq
   ctx = zmq.Context()
   sock = ctx.socket(zmq.PUSH)
   sock.connect("tcp://localhost:5556")
   sock.send_string("STOW")  # commande de test
   print("Commande envoyée")
   ```

5. **Vérifier les logs du daemon**
   Le daemon loggue sur stdout — s'assurer que la console de lancement est visible.

## Causes fréquentes

- **Port déjà occupé** : un précédent processus srt-py tourne encore (`pkill -f srt_runner` pour tuer)
- **Firewall local** : `sudo ufw status` pour vérifier
- **Dashboard démarré avant le daemon** : le dashboard se connecte au démarrage, redémarrer dans l'ordre daemon d'abord
- **GNU Radio non démarré** : les ports 5558-5563 sont alimentés uniquement si GNU Radio tourne
