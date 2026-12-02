# Diario de trades por chat: especificación para armarlo de cero

> Este documento es para dárselo a un asistente de IA con acceso a una
> computadora (por ejemplo Claude Code) y pedirle: *"Armame esto"*. Describe qué
> hace el sistema y cómo está hecho, sin código.

## La idea

Operás futuros (por ejemplo en Matba Rofex: GGAL, índice RFX20, dólar,
caución) y, mientras operás, le contás los trades a la IA en el chat, en
lenguaje natural:

- "compré 5 Galicia a 4510"
- "vendí 10 rofex en 358000"
- "cerré la mitad a 4532"
- "vendí 20 más mismo precio"

La IA traduce cada mensaje a una llamada a un script local. El script:
- guarda el trade;
- calcula el resultado de cada trade y del día;
- actualiza una planilla de Google Sheets.

Al final de la rueda, la IA lee los trades del día y te da un feedback de cómo
operaste.

**Regla de oro:** es solo un registro. Nunca envía, modifica ni cancela
órdenes en ningún broker.

## Piezas

1. **Un script de línea de comandos** (Python, un solo archivo, sin
   dependencias raras). Es el que tiene la lógica.
2. **Un archivo JSON por día** (`trades/AAAA-MM-DD.json`) con los trades.
   - Es la fuente de verdad.
   - Va en `.gitignore`, porque son operaciones personales.
3. **Una planilla de Google Sheets** que sirve de espejo.
   - La alimenta un Apps Script publicado como aplicación web.
   - Recibe el día entero por POST y reescribe la hoja de esa fecha.
4. **Una "skill" o instrucción para la IA.** Le explica cómo traducir lo que
   dice el usuario a comandos, qué preguntar si falta un dato, y cómo hacer el
   feedback de fin de día.

## El modelo de datos

Cada **trade** tiene una entrada y, cuando se cierra, una salida:

```
n            número correlativo del día (1, 2, 3…)
instrumento  GGAL, RFX20, DLR, CAUC…
lado         compra | venta   (compra = comprado/long, venta = vendido/short)
cantidad     contratos
entrada      precio de entrada
hora_entrada HH:MM
salida       precio de salida (vacío si sigue abierto)
hora_salida  HH:MM
nota         texto libre: por qué entró o salió, de dónde salió el precio, etc.
```

**Resultado** = (salida − entrada) × cantidad × multiplicador. El signo se
invierte si el trade es vendido. No descuenta comisiones.

**Multiplicadores por contrato** (verificalos con tu broker):

| Contrato | Multiplicador | Moneda |
|---|---|---|
| GGAL | 100 | pesos |
| RFX20 | 1 | pesos |
| Dólar (DLR) | 1.000 | pesos |
| Caución (CAUC) | 8.219 (cotiza en tasa) | pesos |
| WTI | 10 | US$ |

Los contratos en dólares se suman aparte y nunca se mezclan con los pesos.

## Comandos del script

```
diario.py [--fecha AAAA-MM-DD] abrir INSTRUMENTO compra|venta CANTIDAD PRECIO [--hora HH:MM] [--nota "..."]
diario.py cerrar N PRECIO [--cantidad K] [--hora HH:MM] [--nota "..."]
diario.py nota N "texto"
diario.py borrar N
diario.py ver
```

- `--fecha` vale para todos los comandos. Por defecto es hoy.
- Si no se pasa `--hora`, usa la hora actual.
- Los precios aceptan `4510`, `4510.5`, `4510,5` y `4.510,50`.
- **Cierre parcial:** `cerrar N PRECIO --cantidad K` cierra K contratos y deja
  el resto abierto como un trade nuevo, con la misma entrada.
- **No hay comando para editar.** Para corregir un precio se borra el trade y
  se vuelve a abrir con la hora original.
- **`ver`** imprime:
  - cada trade (abierto o con su salida, diferencia, resultado y minutos que
    duró);
  - el resumen del día: resultado, trades cerrados, ganadores, perdedores,
    acierto ("7 de 8 (88%)"), ganancia y pérdida promedio, mejor y peor trade,
    cantidad de abiertos.
- **Después de cada cambio**, el script guarda el JSON y manda el día entero a
  la planilla. Si no hay red o la planilla falla:
  - el trade queda anotado igual;
  - se avisa;
  - se reintenta en el próximo cambio.

## La planilla (Google Sheets + Apps Script)

- **Una hoja por día**, con la fecha como nombre. La más nueva queda primera.
- **Una fila por orden ejecutada**, no por trade, porque el usuario piensa en
  órdenes ("compré 12", "vendí 2").
  - Columnas: Hora, Instrumento, Operación, Cantidad (con signo), Precio,
    Posición que queda, Resultado $, Nota.
  - Un cierre parcial parte el trade en dos. Al armar las filas, esas partes se
    vuelven a juntar en una sola orden.
- **Formato:** el resultado va en verde si es positivo y en rojo si es
  negativo; las filas abiertas van en gris. Debajo va el resumen del día.
- **Cómo recibe los datos:**
  - El Apps Script tiene un `doPost` que recibe
    `{fecha, encabezado, filas, resumen}`, borra la hoja de esa fecha y la
    reescribe entera. Así nunca queda a medias.
  - Se publica como aplicación web, con "Ejecutar como: yo" y acceso para
    "cualquier usuario".
  - La URL `/exec` va en un `.env` local (`DIARIO_SHEET_URL=...`), nunca en el
    repositorio: quien tenga esa URL puede escribir en la planilla.
- **Detalle práctico:** Apps Script a veces responde con una redirección que
  termina en HTML en vez de JSON. Como cada envío reescribe el día entero,
  reintentar es inofensivo: hasta 3 intentos.

## Instrucciones para la IA (la "skill")

### Cómo traducir lo que dice el usuario

- **Instrumentos:** "Galicia" → GGAL; "rofex" o "el índice" → RFX20;
  "dólar" → DLR.
- **Lado:** "compré", "long" o "me puse comprado" → compra. "Vendí", "short" o
  "me puse vendido" → venta.
- **"Vendí 20 más mismo precio":** repetir la última operación de ese
  instrumento.
- **Una orden en contra de una posición abierta la cierra.** Si estás vendido y
  comprás, cerrás los vendidos más viejos primero (FIFO), con cierres parciales
  si hace falta. Si la orden es más grande que la posición, el excedente abre un
  trade nuevo del otro lado.
- **Si falta la cantidad o el precio, preguntar.** Nunca anotar con un número
  supuesto.
- **Si un precio parece un error de tipeo** (muy lejos del mercado o del resto
  de los trades), preguntar antes de anotar.
- Cualquier motivo que dé el usuario va a la nota. Es lo que más sirve para el
  feedback.
- **Respuestas cortas:** qué se anotó, el resultado si se cerró, la posición
  abierta con su precio promedio y cómo va el día.

### Capturas del broker

- El usuario puede mandar capturas de su plataforma: el blotter de órdenes o la
  pantalla de posiciones y resultados.
- Solo las filas "Compra" y "Venta" son ejecuciones. Las de BID, OFFER o
  "Quitar" son órdenes y no se anotan.
- **Si solo hay promedios** (por ejemplo "PPP compra / PPP venta / resultado
  cerrado"), se deducen los precios para que los totales den igual que el
  broker, y se aclara en la nota que son deducidos.

### Posiciones de un día para otro

El diario es por día. Una posición que se abrió ayer y se cierra hoy se cierra
con `--fecha` del día en que se abrió. Antes de anotar trades nuevos, conviene
revisar si quedó algo abierto de días anteriores.

### Feedback de fin de día (cuando lo pida)

1. Leer los trades del día con sus horarios.
2. Mirar qué hizo el mercado en esos horarios: velas de 5 minutos del activo y
   de referencias, por ejemplo el ADR, SPY y EWZ.
3. Por cada trade, ver:
   - si fue a favor o en contra de lo que pasaba afuera;
   - cuánto del movimiento capturó;
   - qué pasó en los 30 minutos después de la salida.
4. Del día entero, mirar:
   - el acierto;
   - la ganancia promedio contra la pérdida promedio;
   - si las pérdidas vienen de pocos trades grandes;
   - en qué horarios operó mejor y peor;
   - si hubo trades seguidos después de una pérdida.
5. Escribirlo directo, con números, y cerrar con una o dos cosas para probar
   mañana. Con pocos trades, decir que la muestra es chica.

## Opcional: volumen mínimo por canasta

Si el broker pide un volumen mínimo diario (por ejemplo, un programa de market
maker con canastas Renta Variable, Tasa y Dólar):

- `ver` puede sumar una línea con el volumen del día por canasta contra el
  mínimo. Se cuentan las dos puntas: entrada y salida.
- Un comando `adv` puede listar el mes con el porcentaje de días en que se
  cumplió el mínimo.
- Los mínimos y los feriados van como constantes fáciles de editar.

## Orden sugerido para armarlo

1. El script con `abrir`, `cerrar` (con cierre parcial), `borrar` y `ver`, y
   el JSON por día. Probarlo a mano.
2. La planilla con el Apps Script, más el envío desde el script con reintentos.
3. La skill o instrucciones para que la IA lo use desde el chat.
4. El feedback de fin de día.
5. Lo opcional: volumen mínimo y contratos en dólares.
