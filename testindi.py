import socket, re, time

s = socket.socket()
s.connect(('simulator.f4klo.ampr.org', 7624))
s.send(b'<getProperties version="1.7"/>\n')
s.settimeout(1)
data = b''
t0 = time.time()
while time.time()-t0 < 8:
    try: data += s.recv(65536)
    except: pass
s.close()

text = data.decode('utf-8', errors='replace')
devices = {}
for m in re.finditer(r'defNumberVector device="([^"]+)" name="([^"]+)"', text):
    devices.setdefault(m.group(1), []).append(m.group(2))

for d, props in sorted(devices.items()):
    print(f'{d}: {props}')
