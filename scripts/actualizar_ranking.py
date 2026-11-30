#!/usr/bin/env python3
"""Actualiza rankings.json con el ranking ATP actual de los jugadores de la web.

Usa la API gratuita de Live Tennis API (clave en la variable LIVETENNISAPI_KEY).
Si algo falla, termina con error SIN tocar rankings.json: la web conserva el último ranking bueno.
"""
import json, os, sys, time, unicodedata, re, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone

API = "https://api.livetennisapi.com/api/public/v1"
KEY = os.environ.get("LIVETENNISAPI_KEY", "").strip()
RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SALIDA = os.path.join(RAIZ, "rankings.json")
MINIMO = 13  # jugadores que deben resolverse para aceptar la actualización

# id de la ficha en index.html -> nombre completo
JUGADORES = {
    "zverev": "Alexander Zverev", "sinner": "Jannik Sinner", "alcaraz": "Carlos Alcaraz",
    "shelton": "Ben Shelton", "medvedev": "Daniil Medvedev", "cobolli": "Flavio Cobolli",
    "fils": "Arthur Fils", "tiafoe": "Frances Tiafoe", "fritz": "Taylor Fritz",
    "jodar": "Rafael Jódar", "deminaur": "Alex de Minaur", "djokovic": "Novak Djokovic",
    "paul": "Tommy Paul", "lehecka": "Jiří Lehečka", "mensik": "Jakub Menšík",
}


def tokens(texto):
    t = unicodedata.normalize("NFKD", str(texto or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.findall(r"[a-z0-9]+", t)


def get(ruta, params=None, intentos=3):
    url = API + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + KEY, "Accept": "application/json",
        "User-Agent": "tenis-atp-web/1.0"})
    for n in range(1, intentos + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode("utf-8", "replace")[:300]
            if e.code in (401, 403):
                sys.exit(f"ERROR {e.code}: la clave API no es válida o no tiene permiso. {cuerpo}")
            if e.code in (429, 500, 502, 503) and n < intentos:
                time.sleep(10 * n); continue
            sys.exit(f"ERROR {e.code} en {ruta}: {cuerpo}")
        except (urllib.error.URLError, TimeoutError) as e:
            if n < intentos:
                time.sleep(5 * n); continue
            sys.exit(f"ERROR de conexión: {e}")


def lista(cuerpo):
    if isinstance(cuerpo, dict):
        cuerpo = cuerpo.get("data", cuerpo.get("players", []))
    return [p for p in cuerpo if isinstance(p, dict)] if isinstance(cuerpo, list) else []


def ranking_de(p):
    for k in ("ranking", "rank", "atp_ranking", "atp_rank", "current_ranking"):
        v = p.get(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, int):
            return v
        if isinstance(v, dict):
            for kk in ("atp", "singles", "rank", "value"):
                if isinstance(v.get(kk), int) and not isinstance(v.get(kk), bool):
                    return v[kk]
    return None


def nombre_de(p):
    return p.get("name") or " ".join(filter(None, [p.get("first_name"), p.get("last_name")]))


def puntuar(buscado, candidato):
    b, c = tokens(buscado), tokens(candidato)
    if b == c:
        return 100
    if set(b) <= set(c):
        return 80
    if b and c and b[-1] in c and b[0][0] == c[0][0]:
        return 60
    return 0


def resolver(nombre):
    ultimo = tokens(nombre)[-1]
    candidatos = []
    for p in lista(get("/players", {"search": ultimo, "limit": 50})):
        if p.get("is_doubles_team"):
            continue
        tour = str(p.get("tour", "")).lower()
        if tour and "atp" not in tour:
            continue
        candidatos.append((puntuar(nombre, nombre_de(p)), p))
    candidatos.sort(key=lambda x: -x[0])
    if not candidatos or candidatos[0][0] < 60:
        return None, candidatos
    mejores = [p for s, p in candidatos if s == candidatos[0][0]]
    con_rank = [p for p in mejores if ranking_de(p) is not None]
    if len(mejores) > 1 and candidatos[0][0] < 100:
        return None, candidatos  # ambiguo: mejor no adivinar
    return (min(con_rank, key=ranking_de) if con_rank else None), candidatos


def main():
    if not KEY:
        sys.exit("ERROR: falta la clave. Guárdala como secreto LIVETENNISAPI_KEY en GitHub.")
    previo = {}
    if os.path.exists(SALIDA):
        try:
            previo = json.load(open(SALIDA, encoding="utf-8")).get("ranking", {})
        except ValueError:
            pass
    nuevo, fallos, depurado = {}, [], False
    for pid, nombre in JUGADORES.items():
        jugador, cands = resolver(nombre)
        r = ranking_de(jugador) if jugador else None
        if r and 1 <= r <= 3000:
            nuevo[pid] = r
            print(f"OK   {nombre}: nº {r}")
        else:
            fallos.append(nombre)
            print(f"FALLO {nombre}: no se pudo resolver. Candidatos: "
                  + "; ".join(f"{nombre_de(p)} (rank={ranking_de(p)}, tour={p.get('tour')})" for _, p in cands[:5]))
            if cands and not depurado:
                print("  Ejemplo de datos recibidos:", json.dumps(cands[0][1], ensure_ascii=False)[:600])
                depurado = True
        time.sleep(2.5)
    if len(nuevo) < MINIMO:
        sys.exit(f"ERROR: solo se resolvieron {len(nuevo)} de {len(JUGADORES)} jugadores. No se modifica rankings.json.")
    for pid in JUGADORES:  # para los que fallaron, se conserva el valor anterior
        if pid not in nuevo and pid in previo:
            nuevo[pid] = previo[pid]
    datos = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
             "source": "Live Tennis API", "ranking": dict(sorted(nuevo.items(), key=lambda kv: kv[1]))}
    with open(SALIDA, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2); f.write("\n")
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as f:
            f.write("### Ranking ATP actualizado\n\n| Puesto | Jugador |\n|---|---|\n")
            for pid, r in datos["ranking"].items():
                f.write(f"| {r}{' ⚠️ fuera del top 15' if r > 15 else ''} | {JUGADORES[pid]} |\n")
            if fallos:
                f.write("\nNo resueltos (se mantiene el valor anterior): " + ", ".join(fallos) + "\n")
    print("rankings.json actualizado.")


if __name__ == "__main__":
    main()
