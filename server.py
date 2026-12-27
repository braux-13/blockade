"""Varco: gioco di muri e palline per 2. Avvio: python server.py (nessuna libreria da installare)."""
import hmac, json, os, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORTA = int(os.environ.get("PORT", 8000))         # Render indica la porta
CODICE = os.environ.get("CODICE_ORGANIZZATORE", "")  # si imposta su Render
N, MURI = 9, 10
DIR = [(-1, 0), (1, 0), (0, -1), (0, 1)]
PASSWORD = ""            # vuota = gioco chiuso
blocco = threading.Condition()  # protegge la partita e sveglia chi aspetta
errori = []                # orari delle password sbagliate
errori_org = []            # orari dei codici organizzatore sbagliati
STANZE = 2
# ogni stanza ha i suoi due posti e la sua partita
stanze = [{"posti": [None, None], "gioco": {}} for _ in range(STANZE)]


def usa_stanza(n):
    """Da qui in poi "posti" e "gioco" sono quelli della stanza n."""
    global posti, gioco
    posti, gioco = stanze[n]["posti"], stanze[n]["gioco"]


def numero(dati):
    return 1 if dati.get("stanza") == 1 else 0


def nuova_partita():
    gioco.setdefault("inizia", 0)    # chi muove per primo
    gioco.setdefault("versione", 0)  # aumenta a ogni cambiamento
    gioco.update(pos=[[8, 4], [0, 4]], muri=[], rimasti=[MURI, MURI],
                 turno=gioco["inizia"], vince=None)


for n in range(STANZE):
    usa_stanza(n)
    nuova_partita()


def chiuso(a, b):
    """True se c'è un muro tra due caselle vicine."""
    if a[1] == b[1]:  # movimento verticale: conta un muro orizzontale
        r = min(a[0], b[0])
        cercati = [[r, a[1], "h"], [r, a[1] - 1, "h"]]
    else:
        c = min(a[1], b[1])
        cercati = [[a[0], c, "v"], [a[0] - 1, c, "v"]]
    return any(m in gioco["muri"] for m in cercati)


def passo(a, d):
    """Casella raggiunta da a in direzione d, oppure None."""
    b = [a[0] + d[0], a[1] + d[1]]
    if 0 <= b[0] < N and 0 <= b[1] < N and not chiuso(a, b):
        return b
    return None


def mosse(p):
    io, altro, esito = gioco["pos"][p], gioco["pos"][1 - p], []
    for d in DIR:
        b = passo(io, d)
        if b is None:
            continue
        if b != altro:
            esito.append(b)
            continue
        salto = passo(altro, d)
        if salto:
            esito.append(salto)
        else:  # salto bloccato: si va in diagonale
            for lato in DIR:
                s = passo(altro, lato)
                if s and s != io and s not in esito:
                    esito.append(s)
    return esito


def ha_strada(p):
    """Controlla che la pallina p possa ancora arrivare in fondo."""
    traguardo = 0 if p == 0 else N - 1
    coda = [gioco["pos"][p]]
    for a in coda:  # la coda cresce mentre la percorriamo
        if a[0] == traguardo:
            return True
        for d in DIR:
            b = passo(a, d)
            if b and b not in coda:
                coda.append(b)
    return False


def metti_muro(p, r, c, o):
    if gioco["rimasti"][p] == 0 or o not in ("h", "v") or not (0 <= r < 8 and 0 <= c < 8):
        return False
    dr, dc = (0, 1) if o == "h" else (1, 0)
    vietati = [[r, c, "h"], [r, c, "v"], [r - dr, c - dc, o], [r + dr, c + dc, o]]
    if any(m in gioco["muri"] for m in vietati):
        return False
    gioco["muri"].append([r, c, o])
    if not (ha_strada(0) and ha_strada(1)):
        gioco["muri"].pop()
        return False
    gioco["rimasti"][p] -= 1
    return True


def gestisci(percorso, dati):
    global PASSWORD
    adesso = time.time()
    usa_stanza(numero(dati))
    if percorso == "/api/organizzatore":  # apre o chiude il gioco
        errori_org[:] = [t for t in errori_org if adesso - t < 60]
        if len(errori_org) >= 5:
            return 429, {"errore": "Troppi tentativi: aspetta un minuto."}
        if not CODICE or not hmac.compare_digest(str(dati.get("codice", "")).encode(), CODICE.encode()):
            errori_org.append(adesso)
            return 403, {"errore": "Codice organizzatore sbagliato."}
        nuova = ""
        if dati.get("tipo") == "apri":
            nuova = str(dati.get("password", "")).strip()
            if len(nuova) < 4:
                return 400, {"errore": "La password deve avere almeno 4 caratteri."}
        PASSWORD = nuova
        for n in range(STANZE):  # chi era dentro deve rientrare
            usa_stanza(n)
            posti[:] = [None, None]
            nuova_partita()
        return 200, {"messaggio": "Gioco aperto: ora entra con la nuova password." if nuova else "Gioco chiuso."}
    if percorso == "/api/entra":
        if not PASSWORD:
            return 403, {"errore": "Il gioco è chiuso: l’organizzatore deve aprirlo."}
        errori[:] = [t for t in errori if adesso - t < 60]
        if len(errori) >= 10:
            return 429, {"errore": "Troppi tentativi: aspetta un minuto."}
        if not hmac.compare_digest(str(dati.get("password", "")).encode(), PASSWORD.encode()):
            errori.append(adesso)
            return 403, {"errore": "Password sbagliata."}
        for i in (0, 1):
            # un posto è libero se vuoto o abbandonato da più di 2 minuti
            if posti[i] is None or adesso - posti[i]["visto"] > 120:
                gettone = secrets.token_urlsafe(24)
                nome = str(dati.get("nome", "")).strip()[:16] or f"Giocatore {i + 1}"
                posti[i] = {"gettone": gettone, "nome": nome, "visto": adesso}
                nuova_partita()
                return 200, {"gettone": gettone}
        return 409, {"errore": "Questa stanza è piena: prova l’altra."}

    gettone = str(dati.get("gettone", "")).encode()
    p = next((i for i in (0, 1) if posti[i] and
              hmac.compare_digest(posti[i]["gettone"].encode(), gettone)), None)
    if p is None:
        return 401, {"errore": "Sessione scaduta: rientra."}
    posti[p]["visto"] = adesso

    if percorso == "/api/azione":
        tipo = dati.get("tipo")
        if tipo == "esci":
            posti[p] = None
            nuova_partita()
            return 200, {}
        if tipo == "nuova" and gioco["vince"] is not None:
            gioco["inizia"] = 1 - gioco["inizia"]
            nuova_partita()
        elif tipo in ("muovi", "muro"):
            if gioco["turno"] != p or gioco["vince"] is not None or not all(posti):
                return 400, {"errore": "Non è il tuo turno."}
            r, c = dati.get("r"), dati.get("c")
            if not (isinstance(r, int) and isinstance(c, int)):
                return 400, {"errore": "Mossa non valida."}
            if tipo == "muovi":
                if [r, c] not in mosse(p):
                    return 400, {"errore": "Mossa non valida."}
                gioco["pos"][p] = [r, c]
                if r == (0 if p == 0 else N - 1):
                    gioco["vince"] = p
            elif not metti_muro(p, r, c, dati.get("o")):
                return 400, {"errore": "Lì il muro non si può mettere."}
            gioco["turno"] = 1 - p

    return 200, dict(gioco, io=p, nomi=[x["nome"] if x else None for x in posti],
                     mosse=mosse(p) if gioco["turno"] == p else [])


class Richiesta(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"    # riusa la stessa connessione
    disable_nagle_algorithm = True   # spedisce subito le risposte

    def invia(self, codice, corpo, tipo="application/json"):
        try:
            self.send_response(codice)
            self.send_header("Content-Type", tipo + "; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)
        except OSError:  # la pagina è stata chiusa mentre aspettava
            self.close_connection = True

    def do_GET(self):  # si può scaricare solo la pagina, mai questo file
        if self.path.split("?")[0] == "/":
            self.invia(200, Path(__file__).with_name("index.html").read_bytes(), "text/html")
        else:
            self.invia(404, b"{}")

    def do_POST(self):
        try:
            lungo = int(self.headers.get("Content-Length", 0))
            if not 0 < lungo < 2000:
                raise ValueError
            dati = json.loads(self.rfile.read(lungo))
            if not isinstance(dati, dict):
                raise ValueError
        except ValueError:
            self.close_connection = True
            return self.invia(400, b"{}")
        with blocco:
            codice, risposta = gestisci(self.path, dati)
            if codice == 200 and self.path != "/api/stato":
                # l'organizzatore cambia tutte le stanze, gli altri solo la loro
                tutte = self.path == "/api/organizzatore"
                for x in (stanze if tutte else [stanze[numero(dati)]]):
                    x["gioco"]["versione"] += 1
                blocco.notify_all()
            elif codice == 200 and dati.get("versione") == gioco["versione"]:
                # niente di nuovo: la risposta parte appena qualcosa cambia
                partita, vista = gioco, gioco["versione"]
                blocco.wait_for(lambda: partita["versione"] != vista, timeout=20)
                codice, risposta = gestisci(self.path, dati)
            corpo = json.dumps(risposta).encode()
        self.invia(codice, corpo)

    def log_message(self, *args):
        pass  # niente righe di log a ogni aggiornamento


if __name__ == "__main__":
    online = "PORT" in os.environ  # vero su Render, falso sul tuo PC
    while not online and not PASSWORD:
        PASSWORD = input("Scegli la password per giocare: ").strip()
    nuova_partita()
    print(f"Varco è acceso sulla porta {PORTA}  (Ctrl+C per spegnere)", flush=True)
    ThreadingHTTPServer(("0.0.0.0" if online else "127.0.0.1", PORTA), Richiesta).serve_forever()
