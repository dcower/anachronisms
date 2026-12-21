t=285
h=[f"{t}:{t+2}:SELECT"]; t+=12
def tap(b,draw=False):
    global t
    h.append(f"{t}:{t+2}:{b}")
    if draw: h.append(f"{t}:{t+3}:B")
    t+=6
for _ in range(4): tap("LEFT")
for _ in range(4): tap("UP")
h.append(f"{t}:{t+2}:B"); t+=6
for d in ["RIGHT","DOWN","LEFT"]:
    for _ in range(7): tap(d,True)
for _ in range(6): tap("UP",True)
t+=30
h.append(f"{t}:{t+2}:A")
print(t, file=__import__('sys').stderr)
print(" ".join("--hold "+x for x in h))
