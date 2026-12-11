"""Diario de trades del dia: anota entradas y salidas, calcula el resultado de
cada trade y lo refleja en una planilla de Google Sheets.

El usuario dicta los trades en el chat ("compre 5 GGAL a 4510", "cerre el 2 a
4532") y la sesion de Claude corre este script. La verdad vive aca, en
diario/trades/<fecha>.json (gitignoreado: son operaciones personales); la
planilla es un espejo que se reescribe entera en cada cambio, asi nunca queda a
medias. Si no hay planilla configurada o no hay red, el trade queda anotado
igual y se avisa.

Resultado = (salida - entrada) x cantidad x multiplicador, con signo invertido si
el trade es vendido. No descuenta comisiones ni derechos de mercado.

Uso:
    python diario/diario.py abrir GGAL compra 5 4510 [--hora 11:32] [--nota "rebote en el piso"]
    python diario/diario.py cerrar 1 4532 [--cantidad 2] [--hora 12:05] [--nota ...]
    python diario/diario.py nota 1 "sali antes por el dato de empleo"
    python diario/diario.py borrar 1
    python diario/diario.py ver
    python diario/diario.py adv        (volumen por canasta del programa NOR y dispersión del mes)
    (todos aceptan --fecha AAAA-MM-DD; por defecto, hoy)

Planilla: DIARIO_SHEET_URL en el .env de la raiz, con la URL de la aplicacion
web de diario/planilla.gs (ver las instrucciones al principio de ese archivo).
"""
import argparse
import json
import os
import pathlib
import sys
import time
import urllib.request
from datetime import date, datetime

DIR = pathlib.Path(__file__).resolve().parent
REPO = DIR.parent
TRADES = DIR / "trades"

# Unidades del subyacente por contrato en Matba Rofex. Un instrumento que no esta aca vale 1 y se avisa.
MULTIPLICADOR = {"GGAL": 100, "RFX20": 1, "DLR": 1000,
                 # Caucion: cotiza en tasa (TNA %). 8.219 es el "Tamaño" que muestra eTrader (3.000.000 / 365), y con
                 # el el resultado coincide con el del broker (13-oct-2026: 16 contratos, 21,25 -> 21,30 = $ 6.575,20).
                 "CAUC": 8219,
                 # Petroleo WTI: 10 barriles por contrato (contractMultiplier del ref-data de A3, 23-oct-2026).
                 # Cotiza en dolares: su resultado sale en USD, no en pesos.
                 "WTI": 10,
                 # YPF: 100 acciones por contrato (contractMultiplier de rx_DUAL_YPFD_DIC26 en el ref-data de A3, 6-nov-2026).
                 # Se anota como YPFD, el activo con que pnl.py busca el futuro.
                 "YPFD": 100}
# Contratos que cotizan en dolares: su resultado va aparte (en US$) y no se suma al del dia en pesos
# (23-oct-2026, a pedido: "en dolares dejalo aparte").
EN_DOLARES = {"WTI"}


# Programa NOR (2-dic-2026): cada canasta pide un volumen mensual y la "dispersion" es el % de ruedas
# del mes en que se cumplio el ADV (volumen diario = mensual / ruedas del mes); hay que llegar al 70%.
# Se cuentan los dos lados (cada ejecucion): asi la canasta Tasa de noviembre da 60, igual que el reporte.
CANASTA = {"RFX20": "Renta Variable", "GGAL": "Renta Variable", "YPFD": "Renta Variable",
           "PAMP": "Renta Variable", "CAUC": "Tasa", "DLR": "Dólar"}
# Volumen total mensual pedido, del reporte de noviembre-2026. Si cambia, se edita aca.
VOLUMEN_MENSUAL = {"Renta Variable": 1692, "Tasa": 54, "Dólar": 180}
DISPERSION_MINIMA = 0.70
# Dias habiles sin rueda. El 7-dic-2026 (puente turistico) falta confirmar que no haya mercado.
FERIADOS = {"2026-11-10", "2026-11-23", "2026-12-07", "2026-12-08", "2026-12-25"}


def ruedas(anio, mes):
    from calendar import monthrange
    dias = [date(anio, mes, d) for d in range(1, monthrange(anio, mes)[1] + 1)]
    return [x for x in dias if x.weekday() < 5 and x.isoformat() not in FERIADOS]


def volumen_dia(d):
    """Contratos operados en el dia por canasta, contando entrada y salida de cada trade.
    11-dic-2026: la salida de un trade abierto otro dia cuenta en el dia en que se cerro
    ("fecha_salida", que pone `cerrar` con --fecha), no en el de la entrada: el ADV del
    broker mira lo que se opero cada rueda."""
    v = {c: 0 for c in VOLUMEN_MENSUAL}
    for t in d["trades"]:
        c = CANASTA.get(t["instrumento"])
        if c:
            sale_hoy = t.get("salida") is not None and t.get("fecha_salida", d["fecha"]) == d["fecha"]
            v[c] += t["cantidad"] * (2 if sale_hoy else 1)
    for ruta in TRADES.glob("*.json"):   # salidas de hoy de trades abiertos otros dias
        if ruta.stem == d["fecha"]:
            continue
        for t in json.loads(ruta.read_text(encoding="utf-8"))["trades"]:
            c = CANASTA.get(t["instrumento"])
            if c and t.get("salida") is not None and t.get("fecha_salida") == d["fecha"]:
                v[c] += t["cantidad"]
    return v


def adv_diario(anio, mes):
    n = len(ruedas(anio, mes))
    return {c: -(-m // n) for c, m in VOLUMEN_MENSUAL.items()}   # redondeado para arriba


def linea_adv(d):
    f = date.fromisoformat(d["fecha"])
    meta, v = adv_diario(f.year, f.month), volumen_dia(d)
    return "  ADV del día: " + " · ".join(f"{c} {v[c]}/{meta[c]} {'OK' if v[c] >= meta[c] else 'falta ' + str(meta[c] - v[c])}"
                                         for c in VOLUMEN_MENSUAL)


def informe_adv(fecha):
    f = date.fromisoformat(fecha)
    todas = ruedas(f.year, f.month)
    pasadas = [x for x in todas if x <= f]
    meta = adv_diario(f.year, f.month)
    necesarias = -(-int(DISPERSION_MINIMA * 100) * len(todas) // 100)
    print(f"ADV {f.year}-{f.month:02d}: {len(todas)} ruedas en el mes, {len(pasadas)} hasta el {fecha}. "
          f"Mínimo diario (ambos lados): " + ", ".join(f"{c} {meta[c]}" for c in meta))
    cumplidas = {c: 0 for c in meta}
    total = {c: 0 for c in meta}
    for x in pasadas:
        v = volumen_dia(cargar(x.isoformat()))
        marcas = []
        for c in meta:
            total[c] += v[c]
            ok = v[c] >= meta[c]
            cumplidas[c] += ok
            marcas.append(f"{c} {v[c]:>4} {'OK ' if ok else '-- '}")
        print(f"  {x.isoformat()}  " + "  ".join(marcas))
    restantes = len(todas) - len(pasadas)
    for c in meta:
        falta = max(0, necesarias - cumplidas[c])
        estado = ("ya cumplida" if falta == 0 else
                  f"faltan {falta} ruedas de {restantes} que quedan" + (" — YA NO LLEGA" if falta > restantes else ""))
        print(f"  {c}: dispersión {cumplidas[c]}/{len(pasadas)} ruedas"
              f" ({cumplidas[c] / len(pasadas):.0%} a la fecha); necesita {necesarias} de {len(todas)} ({estado})."
              f" Volumen del mes {total[c]}/{VOLUMEN_MENSUAL[c]}")


def etiqueta(inst):
    return f"{inst} (US$)" if inst in EN_DOLARES else inst
ENCABEZADO = ["N°", "Instrumento", "Posición", "Cantidad", "Hora entrada", "Precio entrada", "Hora salida",
              "Precio salida", "Diferencia", "Resultado $", "Duración (min)", "Estado", "Nota"]


def env(clave):
    if os.getenv(clave):
        return os.getenv(clave)
    archivo = REPO / ".env"
    if archivo.exists():
        for linea in archivo.read_text(encoding="utf-8-sig").splitlines():
            if linea.startswith(clave + "="):
                return linea.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def cargar(fecha):
    ruta = TRADES / f"{fecha}.json"
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {"fecha": fecha, "trades": []}


def guardar(d):
    TRADES.mkdir(exist_ok=True)
    (TRADES / f"{d['fecha']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def numero(texto):
    """Acepta 4510, 4510.5, 4510,5 y 4.510,50."""
    t = str(texto).strip()
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    return float(t)


def minutos(a, b):
    h = lambda x: int(x[:2]) * 60 + int(x[3:5])
    return h(b) - h(a)


def resultado(t):
    if t.get("salida") is None:
        return None, None
    dif = (t["salida"] - t["entrada"]) * (1 if t["lado"] == "compra" else -1)
    return dif, dif * t["cantidad"] * MULTIPLICADOR.get(t["instrumento"], 1)


def buscar(d, n):
    for t in d["trades"]:
        if t["n"] == n:
            return t
    sys.exit(f"No hay trade {n} el {d['fecha']}. Abiertos: {[t['n'] for t in d['trades'] if t.get('salida') is None]}")


def filas(d):
    salida = []
    for t in sorted(d["trades"], key=lambda x: (x["hora_entrada"], x["n"])):
        dif, res = resultado(t)
        # "comprado"/"vendido" y no "compra"/"venta": cada fila es un trade entero (entrada y salida), no una orden.
        salida.append([t["n"], etiqueta(t["instrumento"]), "comprado" if t["lado"] == "compra" else "vendido", t["cantidad"], t["hora_entrada"], t["entrada"],
                       t.get("hora_salida") or "", t.get("salida") if t.get("salida") is not None else "",
                       "" if dif is None else round(dif, 4), "" if res is None else round(res, 2),
                       minutos(t["hora_entrada"], t["hora_salida"]) if t.get("hora_salida") else "",
                       "abierto" if t.get("salida") is None else "cerrado", t.get("nota", "")])
    return salida


MOVIMIENTOS = ["Hora", "Instrumento", "Operación", "Cantidad", "Precio", "Posición", "Resultado $", "Nota"]


def movimientos(d):
    """Lo que va a la planilla: una fila por orden ejecutada, con la posicion que queda despues.

    Los trades (entrada + salida) son la cuenta interna; el usuario piensa en ordenes ("compre 12",
    "vendi 2") y una tabla de trades donde todo dice "comprado" le parecia que nunca vendia.
    Un cierre parcial parte el trade en dos con la misma entrada: aca se vuelven a juntar.
    """
    ordenes = {}
    def sumar(t, hora, lado, precio, res, entra):
        clave = (hora, t["instrumento"], lado, precio, entra)
        o = ordenes.setdefault(clave, {"cant": 0, "res": None, "notas": [], "n": t["n"]})
        o["cant"] += t["cantidad"]
        o["n"] = min(o["n"], t["n"])
        if res is not None:
            o["res"] = (o["res"] or 0) + res
        if t.get("nota") and t["nota"] not in o["notas"]:
            o["notas"].append(t["nota"])
    for t in d["trades"]:
        sumar(t, t["hora_entrada"], t["lado"], t["entrada"], None, True)
        if t.get("salida") is not None:
            sumar(t, t["hora_salida"], "venta" if t["lado"] == "compra" else "compra", t["salida"], resultado(t)[1], False)
    salida, posicion = [], {}
    # Misma hora: primero las entradas, despues las salidas, y entre iguales por numero de trade.
    for (hora, inst, lado, precio, entra), o in sorted(ordenes.items(), key=lambda x: (x[0][0], not x[0][4], x[1]["n"])):
        firmada = o["cant"] if lado == "compra" else -o["cant"]
        posicion[inst] = posicion.get(inst, 0) + firmada
        salida.append([hora, etiqueta(inst), lado, firmada, precio, posicion[inst],
                       "" if o["res"] is None else round(o["res"], 2), " · ".join(o["notas"])])
    return salida


def resumen(d):
    cerrados = [t for t in d["trades"] if t.get("salida") is not None]
    # La plata en pesos y en dolares no se suma: promedios, mejor y peor son solo de los trades en pesos.
    res = [resultado(t)[1] for t in cerrados if t["instrumento"] not in EN_DOLARES]
    usd = [resultado(t)[1] for t in cerrados if t["instrumento"] in EN_DOLARES]
    todos = res + usd
    gan, per = [r for r in res if r > 0], [r for r in res if r < 0]
    ganados = sum(1 for r in todos if r > 0)
    # El acierto va como texto ("7 de 8 (88%)"): con "88%" a secas la planilla lo tomaba como porcentaje y
    # le pegaba ese formato a las celdas vecinas del resumen (8 trades cerrados se veian "800%").
    plata = lambda x: "$ " + f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    filas_ = [["Resultado del día $", round(sum(res), 2)]]
    if usd or any(t["instrumento"] in EN_DOLARES for t in d["trades"]):
        filas_.append(["Resultado del día US$", round(sum(usd), 2)])
    return filas_ + [
        ["Trades cerrados", len(todos)],
        ["Ganadores", ganados],
        ["Perdedores", sum(1 for r in todos if r < 0)],
        ["Acierto", f"{ganados} de {len(todos)} ({ganados / len(todos):.0%})" if todos else "—"],
        ["Ganancia promedio", plata(sum(gan) / len(gan)) if gan else "—"],
        ["Pérdida promedio", plata(sum(per) / len(per)) if per else "—"],
        ["Mejor trade", plata(max(res)) if res else "—"],
        ["Peor trade", plata(min(res)) if res else "—"],
        ["Abiertos", sum(1 for t in d["trades"] if t.get("salida") is None)],
    ]


def sincronizar(d):
    url = env("DIARIO_SHEET_URL")
    if not url:
        return "planilla: sin configurar (falta DIARIO_SHEET_URL en .env); quedó anotado solo acá"
    cuerpo = json.dumps({"fecha": d["fecha"], "encabezado": MOVIMIENTOS, "filas": movimientos(d), "resumen": resumen(d)}).encode("utf-8")
    # 16-oct-2026: de vez en cuando Apps Script no redirige el POST al echo de googleusercontent sino de vuelta
    # a /exec, urllib lo repite como GET y la respuesta es la pagina HTML "no se encontro la funcion doGet".
    # El envio reescribe el dia entero, asi que reintentar es inofensivo: hasta 3 veces, y si no, se avisa.
    for intento in range(3):
        try:
            pedido = urllib.request.Request(url, data=cuerpo, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(pedido, timeout=40) as r:   # Apps Script contesta con una redireccion; urllib la sigue
                texto = r.read().decode("utf-8", "replace")
            if not texto.lstrip().startswith("{"):
                raise ValueError("Apps Script devolvió HTML en vez de JSON" + (" (cayó en doGet)" if "doGet" in texto else ""))
            r = json.loads(texto)
            return f"planilla: actualizada ({r.get('url', 'ok')})" if r.get("ok") else f"planilla: rechazó el envío ({r.get('error')})"
        except Exception as e:
            error = e
            time.sleep(2)
    return f"planilla: NO se pudo actualizar tras 3 intentos ({type(error).__name__}: {str(error)[:120]}); quedó anotado acá, se reintenta con el próximo cambio"


def mostrar(d):
    print(f"Diario {d['fecha']}")
    for f in filas(d):
        n, inst, lado, cant, he, pe, hs, ps, dif, res, dur, estado, nota = f
        moneda = "US$" if inst.endswith("(US$)") else "$"
        cola = f"-> {hs} a {ps}  dif {dif:+g}  resultado {moneda} {res:+,.2f}  ({dur} min)" if estado == "cerrado" else "ABIERTO"
        print(f"  #{n} {he} {lado} {cant} {inst} a {pe}  {cola}" + (f"  | {nota}" if nota else ""))
    for rot, val in resumen(d):
        print(f"  {rot}: {val}")
    print(linea_adv(d))


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--fecha", default=date.today().isoformat())
    sub = a.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("abrir")
    p.add_argument("instrumento"); p.add_argument("lado", choices=["compra", "venta"])
    p.add_argument("cantidad", type=int); p.add_argument("precio"); p.add_argument("--hora"); p.add_argument("--nota", default="")
    p = sub.add_parser("cerrar")
    p.add_argument("n", type=int); p.add_argument("precio"); p.add_argument("--cantidad", type=int)
    p.add_argument("--hora"); p.add_argument("--nota")
    p = sub.add_parser("nota"); p.add_argument("n", type=int); p.add_argument("texto")
    p = sub.add_parser("borrar"); p.add_argument("n", type=int)
    sub.add_parser("ver")
    sub.add_parser("adv")
    arg = a.parse_args()
    if arg.orden == "adv":
        return informe_adv(arg.fecha)

    d = cargar(arg.fecha)
    ahora = datetime.now().strftime("%H:%M")
    if arg.orden == "abrir":
        inst = arg.instrumento.upper()
        if inst not in MULTIPLICADOR:
            print(f"AVISO: no conozco el multiplicador de {inst}; uso 1. Agregalo en MULTIPLICADOR.")
        n = max([t["n"] for t in d["trades"]], default=0) + 1
        d["trades"].append({"n": n, "instrumento": inst, "lado": arg.lado, "cantidad": arg.cantidad,
                            "hora_entrada": arg.hora or ahora, "entrada": numero(arg.precio), "nota": arg.nota})
    elif arg.orden == "cerrar":
        t = buscar(d, arg.n)
        if t.get("salida") is not None:
            sys.exit(f"El trade {arg.n} ya está cerrado.")
        cant = arg.cantidad or t["cantidad"]
        if cant > t["cantidad"]:
            sys.exit(f"El trade {arg.n} tiene {t['cantidad']} contratos, no {cant}.")
        if cant < t["cantidad"]:   # cierre parcial: lo que sigue abierto pasa a un trade nuevo con la misma entrada
            resto = dict(t, n=max(x["n"] for x in d["trades"]) + 1, cantidad=t["cantidad"] - cant)
            d["trades"].append(resto)
            t["cantidad"] = cant
            print(f"Cierre parcial: quedan {resto['cantidad']} contratos abiertos como trade #{resto['n']}.")
        t.update(salida=numero(arg.precio), hora_salida=arg.hora or ahora)
        if arg.fecha != date.today().isoformat():   # cierre hoy de un trade de otro dia (ver volumen_dia)
            t["fecha_salida"] = date.today().isoformat()
        if arg.nota:
            t["nota"] = (t.get("nota", "") + " · " + arg.nota).strip(" ·")
    elif arg.orden == "nota":
        t = buscar(d, arg.n)
        t["nota"] = (t.get("nota", "") + " · " + arg.texto).strip(" ·")
    elif arg.orden == "borrar":
        d["trades"].remove(buscar(d, arg.n))

    if arg.orden != "ver":
        guardar(d)
    mostrar(d)
    if arg.orden != "ver" or env("DIARIO_SHEET_URL"):
        print(sincronizar(d))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
