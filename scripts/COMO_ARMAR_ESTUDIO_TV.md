# Estudio técnico de GGAL en TradingView, a pedido: especificación para armarlo de cero

> Este documento es para dárselo a un asistente de IA que trabaje en tu
> computadora (por ejemplo Claude Code en Windows) y pedirle: *"Armame esto"*.
>
> Describe dos cosas:
> 1. cómo conectar la IA a un gráfico de TradingView;
> 2. cómo armar un comando que, **solo cuando lo pedís**, haga el estudio
>    técnico del ADR de Galicia (NASDAQ:GGAL), dibuje soportes y resistencias en
>    el gráfico y escriba un informe.

## La idea

- Escribís en el chat `/estudio` (o "haceme el estudio de GGAL").
- La IA abre tu gráfico de TradingView, lee las velas y los indicadores
  directamente del gráfico (no de la web) y calcula los niveles con una regla
  fija.
- Borra solo las líneas que dibujó ella la vez anterior y dibuja las nuevas.
- Escribe un informe corto en un archivo `.md`.

No hay tareas programadas: corre solo cuando lo pedís. No manda órdenes ni da
recomendaciones de compra o venta; es análisis.

---

## Parte 1: conectar la IA a TradingView

### Cómo funciona

TradingView no tiene una API pública para manejar el gráfico. El truco es:

1. **Chrome con el puerto de depuración abierto** (CDP, Chrome DevTools
   Protocol, puerto 9222). Con eso un programa externo puede leer y manejar la
   página de TradingView como si fuera una persona, pero desde código.
2. **Un servidor MCP de TradingView**, que traduce ese acceso a herramientas que
   la IA entiende: leer velas, cambiar el símbolo, dibujar líneas, etc. Se usó el
   repositorio público `LewisWJackson/tradingview-mcp-jackson` en GitHub (un
   proyecto en Node.js).

### Pasos

1. **Clonar el MCP** e instalarlo (hace falta Node.js 20 o más nuevo:
   `node --version`):
   ```
   git clone https://github.com/LewisWJackson/tradingview-mcp-jackson
   cd tradingview-mcp-jackson
   npm install
   ```
   Si trae un `rules.example.json`, copiarlo como `rules.json` en la misma carpeta.
2. **Registrarlo en la IA.** El archivo de entrada es `src/server.js`. En Claude
   Code, desde una terminal (no desde adentro del chat):
   ```
   claude mcp add tradingview -s user -- node "C:\RUTA\COMPLETA\tradingview-mcp-jackson\src\server.js"
   ```
   Con la ruta absoluta real. Después **cerrar y volver a abrir Claude Code**: los
   MCP se cargan solo al arrancar, así que si se instala en medio de una sesión
   las herramientas `tv_*`, `chart_*` y `draw_*` no aparecen. Para verificar:
   `claude mcp list` tiene que mostrar `tradingview` como conectado.
3. **Un perfil de Chrome aparte, solo para esto.**
   - Crear una carpeta, por ejemplo `%USERPROFILE%\tv-cdp-profile`.
   - Abrir Chrome con:
     ```
     chrome.exe --remote-debugging-port=9222 --user-data-dir=%USERPROFILE%\tv-cdp-profile --no-first-run --no-default-browser-check https://www.tradingview.com/chart/<ID-DE-TU-LAYOUT>/
     ```
   - La primera vez, iniciar sesión en TradingView en esa ventana. El perfil
     queda guardado y la sesión sigue abierta las veces siguientes.
   - Va en un perfil aparte porque Chrome no abre el puerto si ya hay otro
     Chrome abierto con el mismo perfil. Además, así no se toca el Chrome de
     todos los días.
4. **Un script para levantarlo** (`relanzar_chrome_cdp.ps1`). Tiene que:
   - fijarse si `http://127.0.0.1:9222/json/version` responde; si responde, no
     hace nada;
   - si no responde, matar **solo** los procesos de Chrome cuya línea de comando
     contenga la carpeta del perfil (nunca todos los `chrome.exe`, porque se
     cerraría el Chrome normal);
   - abrir Chrome con el comando de arriba y esperar hasta 60 segundos a que
     el puerto responda, más unos 20 segundos para que cargue el gráfico.

   La IA lo corre antes de cada estudio y cada vez que se corta la conexión.
5. **Probar.** Pedirle a la IA que corra `tv_health_check` y que lea 5 velas
   diarias de NASDAQ:GGAL.

### Si no conecta: revisar en este orden

1. **¿Chrome abrió el puerto?** Abrir en cualquier navegador
   `http://127.0.0.1:9222/json/version`. Si no carga nada:
   - Había un Chrome abierto con ese mismo perfil: cerrar esas ventanas y
     relanzar.
   - Falta `--user-data-dir`: desde Chrome 136, el puerto de depuración **se
     ignora** con el perfil normal. Tiene que ser una carpeta aparte.
   - En Mac el comando es
     `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/tv-cdp-profile" ...`
2. **¿Hay un gráfico abierto?** El MCP busca una pestaña cuya dirección contenga
   `tradingview.com/chart`. La portada de TradingView, una pestaña de login o
   el Chrome de todos los días no sirven: el error es "No TradingView chart target
   found".
3. **¿La IA ve las herramientas?** Si dice que no tiene herramientas de
   TradingView, el MCP no está registrado o no se reinició Claude Code (paso 2).
   `claude mcp list` muestra si falló al arrancar; el error típico es una ruta
   mal escrita a `server.js` o que falta el `npm install`.
4. **Puerto abierto pero el MCP dice "connection refused".** El MCP se conecta a
   `localhost` y en algunas máquinas eso va a IPv6 (`::1`), mientras Chrome
   escucha solo en `127.0.0.1`. Solución: en `src/connection.js` y
   `src/core/tab.js`, cambiar `CDP_HOST = 'localhost'` por
   `CDP_HOST = '127.0.0.1'` y reiniciar Claude Code.
5. **No usar `tv_launch`** para abrirlo: busca la app de escritorio y con la web
   falla (ver abajo).

### Lo que aprendimos a los golpes

- **`tv_launch` del MCP no sirve con TradingView web.** Está pensado para la
  aplicación de escritorio. Con la web, Chrome se abre con el script de arriba.
- **Primero el timeframe, después el símbolo.** Al revés, el feed a veces queda
  pegado en el símbolo anterior. Después de cambiarlos, verificar con JavaScript
  en la página (`activeChart().symbol()` y `activeChart().resolution()`) que
  quedó lo que se pidió. Si no, `location.reload()` y repetir.
- **`chart_set_symbol` a veces no aplica o se cuelga.** La alternativa es
  `TradingViewApi.activeChart().setSymbol(...)` con la herramienta que ejecuta
  JavaScript en la página (`ui_evaluate`).
- **`quote_get` ignora el símbolo que le pasás** y devuelve el del gráfico. Para
  leer SPY, EWZ, etc., hay que cambiar el gráfico a cada uno, leer y volver.
- **No usar `data_get_study_values`.** Hace que el símbolo cambie solo y borra los
  dibujos. Los valores de los indicadores se leen del modelo con JavaScript: la
  fuente de datos del estudio, `data().last()`.
- **No usar `draw_clear`.** Borra todo, incluidas tus líneas hechas a mano.
  Conviene bloquearlo en la configuración de permisos de la IA. Las líneas
  propias se borran una por una, por id (`draw_remove_one`).
- **Gráfico congelado o paneles en altura 0** (el RSI existe pero no se ve):
  - primero forzar un redibujado con
    `w = activeChart()._chartWidget; w.resize(1279,584); w.resize(1280,585);`;
  - si no alcanza, `location.reload()`.
- **Plan gratis o Basic de TradingView:**
  - 2 indicadores por gráfico (el volumen no cuenta);
  - tope de unos 30 dibujos en todo el layout; pasado eso aparece el error
    "Cannot create shape".

  Por eso la SMA 200 se calcula con las velas y no se agrega al gráfico.
- **Hasta 300 velas por timeframe** salen de `mainSeries().bars()`. Para niveles,
  alcanza en diario y en semanal.
- **Sin capturas de pantalla.** Los números van en el informe y los dibujos
  quedan en el gráfico.
- **Guardar el layout** al final, con `saveChart()`.

---

## Parte 2: el estudio, solo a pedido

### La "skill" o comando `/estudio`

Una instrucción para la IA que se activa cuando el usuario escribe
`/estudio` o algo como "haceme el estudio de GGAL".

1. **Elegir el turno por la hora** (Argentina; NYSE abre 11:30 y cierra 18:00
   hora argentina, pero esto cambia con el horario de verano de EE. UU.):
   - antes de que abra Nueva York: `previa`, que trabaja sobre el cierre
     anterior;
   - durante la rueda: `intradia`;
   - después del cierre: `cierre`.

   Si el usuario nombra un turno, es ese.
2. **No pisar:** si ya existe el informe de hoy para ese turno, preguntar antes
   de rehacerlo.
3. **Levantar Chrome** con el script de la Parte 1 y verificar la conexión.
4. **Seguir la receta** (abajo), escribir el informe y, si el proyecto usa git,
   commitearlo.
5. **Contestar en el chat** con el precio, qué cambió desde el informe anterior y
   qué decide la próxima rueda, en pocas líneas.

**La receta va en un archivo aparte** (`estudio_prompt.md`) y la skill solo la
lee y la sigue. Para cambiar qué hace el estudio se edita la receta. Cada regla
nueva lleva una nota con la fecha y el porqué: con el tiempo es lo que te salva
de volver a cometer el mismo error.

### La receta, paso por paso

**1. Verificar el gráfico.**
- Timeframe `D`, después símbolo `NASDAQ:GGAL`.
- Confirmar que la última vela es de la última rueda.
- Si se corta la conexión (`WebSocket connection closed`), correr el script de
  Chrome y retomar. Si después de dos intentos no responde, escribir el informe
  con "SIN DATOS" y terminar.

**2. Indicadores en el gráfico:** EMA 20, RSI 14 y volumen superpuesto al
precio. Los valores se leen del modelo y se recalculan con las velas para
cruzarlos: la EMA y el RSI de Wilder sobre los cierres. Si difieren más de 1%,
manda el gráfico y se anota la diferencia.

**3. Datos.**
- Las velas diarias desde el gráfico (`mainSeries().bars()`, hasta 300). Nada
  de la web.
- **SMA 200** calculada con esas velas. Se reporta:
  - el valor;
  - la distancia del precio en %;
  - la pendiente contra 20 ruedas atrás;
  - el último cierre que la cruzó.
- **Macro del feed:** SPY, EWZ y, si hay, DXY y ARGT, con su % del día (cierre de
  hoy contra el anterior). Al terminar, volver a GGAL en diario.

**4. Niveles: la parte importante.** Un nivel cuenta solo si **hizo girar al
precio**, no por estar ahí. Todo se calcula con una sola función en JavaScript
sobre las velas diarias, siempre la misma.
- **Toque:** el mínimo de la vela (soporte) o el máximo (resistencia) queda a
  0,8% o menos del nivel.
- **Reacción:** después del toque, el precio **cierra** al menos 3% del lado del
  rebote dentro de las 5 velas siguientes, sin cerrar antes del otro lado.
- **Entra** si:
  - es el mínimo o máximo de un **swing confirmado** (3 velas de cada lado con
    mínimos más altos, o máximos más bajos) y tiene **2 reacciones** separadas
    por 5 velas o más, o **1 reacción fuerte** (cierra 5% o más dentro de 10
    velas); o
  - es el mínimo o máximo de cualquier otra vela con **3 reacciones**.
- **Sale** si en las últimas 20 velas:
  - el precio lo cruzó en cierre 2 veces o más; o
  - lo tocó 3 veces sin ninguna reacción. En ese caso está "gastado": se
    menciona en el informe pero no se dibuja.
- **Pocos y con fundamento:**
  - máximo 3 por lado;
  - al menos 1,5% de separación entre líneas;
  - a más de 5% del precio, una sola línea por lado;
  - si dos candidatos chocan, gana el de reacción más reciente y, si empatan,
    el de más reacciones.
- **Si un lado queda vacío en diario,** correr la misma función sobre velas
  semanales (`setResolution('1W')`) y tomar hasta 2 líneas de ese lado,
  separadas 5% o más. Volver a `1D` antes de dibujar.
- **Mejor un lado vacío que una línea sin fundamento.** No cuentan los números
  redondos, los puntos medios, los bordes de gap sin reacción ni un máximo
  suelto.
- **Soporte o resistencia** depende de dónde está el nivel respecto del precio de
  hoy, no de su historia.
- Cada corrida califica todo de nuevo. El mapa anterior no es fuente.

Esta regla se probó contra datos reales: de las veces que el precio llegó a una
línea, aguantó en cierre un 70%.

**5. Dibujar.**
- `draw_list`, y borrar **solo** las líneas propias, por id. Son las que tienen
  texto exacto `Resistencia N` o `Soporte N`.
- Todo lo demás lo dibujó el usuario y no se toca. Si el usuario retoca una
  línea propia, anotar su id en la receta como intocable.
- Solo líneas horizontales, sin rectángulos ni zonas.
- Colores con transparencia, para que no tapen las velas. El texto de la
  etiqueta va sin transparencia:

  | Línea | Color de la línea | Color del texto |
  |---|---|---|
  | Resistencias | `rgba(239,83,80,0.45)` | `#ef5350` |
  | Soportes | `rgba(38,166,154,0.45)` | `#26a69a` |

- La etiqueta lleva solo el nombre, numerado desde el precio hacia afuera:
  `Resistencia 1` es la más cercana arriba y `Soporte 1` la más cercana abajo.
  Sin precio ni fechas; eso va en el informe.
- Dejar visibles las últimas ~40 ruedas y guardar el layout.

**6. Escribir el informe** en `estudios/ggal/<fecha>-<turno>.md`. Antes de
escribirlo, leer el informe anterior y marcar qué cambió. Si no cambió nada,
decirlo en una línea.

```markdown
# GGAL ADR — <FECHA> (<TURNO>)
**Precio** X · **Día** O/H/L/C · **EMA20** X · **RSI14** X · **SMA200** X

## Qué cambió desde el informe anterior
## Estructura        (tendencia, swings, qué se rompió o se respetó, gaps abiertos)
## Mapa de niveles   (tabla: nombre, precio, fundamento con fechas de las reacciones)
## Indicadores
## Macro del feed    (SPY, EWZ, DXY, ARGT y si GGAL va con el bloque o sola)
## Escenarios        (rotura / recuperación / rango, con el nivel que gatilla cada uno)
## En criollo        (3 a 5 oraciones simples, como se lo contarías por teléfono)
```

**Reglas de escritura:**
- Números concretos. Si un dato no se pudo leer, `N/D`; nunca inventarlo.
- **Todo gatillo es un cierre**: "si cierra debajo de X", nunca "si pierde X".
  Un toque intradía no activa nada.
- **Contra la tendencia**, un gatillo se confirma con dos cierres seguidos. Con
  uno solo se escribe "rebote en curso, sin confirmar".
- **Con la vela del día abierta,** no se inclinan los escenarios por esa vela:
  se arman sobre el último cierre.
- Sin órdenes de compra o venta.

---

## Orden sugerido para armarlo

1. Chrome con CDP y el script para levantarlo. Probar que `json/version`
   responde.
2. Instalar el MCP de TradingView, registrarlo y probar leer velas y cambiar el
   símbolo.
3. Bloquear `draw_clear` en los permisos de la IA.
4. La receta (`estudio_prompt.md`) con la función de niveles. Probarla primero
   sin dibujar: que liste los niveles y sus reacciones, y revisarlos a ojo en el
   gráfico.
5. Sumar el dibujo y el informe.
6. La skill `/estudio` que elige el turno, chequea si ya hay informe y sigue la
   receta.
