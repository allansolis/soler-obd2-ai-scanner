import sys, math; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
from backend.obd.protocol_re import (
    ProtocolAnalyzer, CanFrame, SignalKind, parse_monitor_line)

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

print("1. Parser de lineas del monitor (ATMA)")
f=parse_monitor_line("7E8 03 41 0C 09 B0")
check("ID 11-bit", f.arb_id, 0x7E8)
check("datos", f.data.hex().upper(), "03410C09B0")
check("basura ignorada", parse_monitor_line("SEARCHING..."), None)
f29=parse_monitor_line("18DAF110 8 02 01 00 00 00 00 00 00")
check("ID 29-bit", f29.arb_id, 0x18DAF110)

print("\n2. Trafico CAN sintetico con verdad conocida (ID 0x200)")
# construyo 200 tramas donde SE lo que es cada byte:
#   byte0 = contador 0..15
#   bytes 2-3 = valor analogico big-endian que sube suave (rampa+seno)
#   byte5 bit3 = booleano que se activa en ciertos instantes (evento)
#   byte7 = checksum (suma de los otros, mod 256) -> cambia impredecible
an=ProtocolAnalyzer()
event_times=[]
t=0.0
for i in range(200):
    data=bytearray(8)
    data[0]=i % 16                                  # contador
    val=int(2000 + 1500*math.sin(i/15) + i*3)       # analogico suave
    data[2]=(val>>8)&0xFF; data[3]=val&0xFF
    evento = (i % 37 == 0)                           # evento cada 37 tramas
    if evento:
        data[5]|=(1<<3)
        event_times.append(t)
    data[1]=0x55                                     # constante
    data[7]=sum(data[:7]) & 0xFF                     # checksum
    an.add_frame(CanFrame(0x200, bytes(data), t))
    t+=0.05

check("acumulo 200 tramas", an.frame_count(0x200), 200)
sigs=an.analyze()
kinds={(s.start_bit//8): s.kind for s in sigs if s.arb_id==0x200}
print("     señales:", [(s.to_dict()["byte"], s.kind.value, round(s.confidence,2)) for s in sigs])

print("\n3. El motor identifica cada campo que yo plante")
check("contador en byte 0", kinds.get(0), SignalKind.COUNTER)
analog=[s for s in sigs if s.kind==SignalKind.ANALOG and s.start_bit//8==2]
check("analogico en bytes 2-3", len(analog)>=1, True)
check("endianness big detectado", analog[0].endianness if analog else "", "big")
check("checksum en byte 7", kinds.get(7), SignalKind.CHECKSUM)

print("\n4. Correlacion con evento: encuentra el bit del 'freno'")
corr=an.correlate_event(0x200, event_times, window=0.1)
print("     candidatos de evento:", [(c.to_dict()["byte"], c.to_dict()["bit"], round(c.confidence,2)) for c in corr])
found=[c for c in corr if c.start_bit==5*8+3]
check("bit byte5/bit3 ligado al evento", len(found)>=1, True)

print("\n5. Byte constante NO se reporta como señal")
check("byte 1 (0x55 fijo) no es señal",
      all(s.start_bit//8 != 1 for s in sigs), True)

print("\n6. Resumen estilo DBC")
summ=an.summary()
check("resumen cuenta el ID", summ["ids_observed"], 1)
check("resumen lista señales", summ["signals_found"]>=3, True)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
