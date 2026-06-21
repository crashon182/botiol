# Bot Trader IOL — Backtesting, Paper Trading y (futura) Operación Real

Sistema modular de trading algorítmico pensado para operar inicialmente
con **dinero ficticio** (paper trading) y backtesting sobre instrumentos
disponibles en InvertirOnline (IOL) — CEDEARs, acciones argentinas, etc.
La integración con dinero real existe como interfaz preparada, pero está
**bloqueada por defecto** y requiere una activación explícita.

## ⚠️ Advertencias importantes (leer antes de usar)

- **Este software no garantiza rentabilidad.** La estrategia incluida
  (`EMARSITrendStrategy`) es un punto de partida transparente y testeable,
  no una fórmula ganadora. Cualquier sistema de trading puede perder dinero.
- **El trading con CEDEARs/acciones implica riesgo de pérdida de capital.**
  Nunca operes con dinero que no podés permitirte perder.
- **El modo real está deshabilitado por defecto** (`REAL_TRADING_ENABLED=false`).
  No lo actives hasta haber validado el sistema a fondo en backtest y paper
  trading durante un período prolongado.
- Los resultados de un backtest **no predicen resultados futuros**: los
  mercados cambian, y el backtest no modela todos los riesgos reales
  (gaps, liquidez, fallas de conexión, cambios regulatorios, etc.).
- Los endpoints de la API de IOL en `bot_trader/broker/iol_client.py` están
  verificados contra el spec oficial (Swagger v2 de IOL), pero las APIs
  pueden cambiar con el tiempo. **Volvé a verificar contra
  `https://api.invertironline.com/swagger/ui/index` antes de activar el
  modo real**, sobre todo si pasó mucho tiempo desde que se escribió esto.
- Según la propia documentación de IOL, salvo que tengas el entorno
  Sandbox habilitado, **toda llamada autenticada a su API impacta tu
  cuenta real** — pedile a IOL el Sandbox si querés probar órdenes sin
  riesgo real más allá del paper trading local de este proyecto.

## Estructura del proyecto

```
bot-trader/
├── main.py                       # CLI: backtest / paper / analyze / live
├── requirements.txt
├── .env.example                  # copiar a .env y completar
├── bot_trader/
│   ├── config/
│   │   └── settings.py           # carga y valida variables de entorno
│   ├── broker/
│   │   ├── iol_client.py         # cliente API IOL (demo/real, con placeholders)
│   │   ├── paper_broker.py       # broker simulado con dinero ficticio (en memoria)
│   │   ├── persistent_paper_broker.py  # PaperBroker que persiste en la base de datos
│   │   └── market_data.py        # conversión de respuestas IOL a DataFrame
│   ├── database/
│   │   ├── models.py              # modelos SQLAlchemy (SQLite por defecto)
│   │   └── repository.py          # lectura/escritura de estado de cuenta, trades, señales
│   ├── runner.py                  # loop de paper trading en vivo (polling de cotizaciones IOL)
│   ├── strategies/
│   │   ├── indicators.py         # SMA, EMA, RSI, MACD, ATR, volumen, cruces
│   │   ├── base.py                # interfaz Strategy / Signal
│   │   └── ema_rsi_trend.py       # EMARSITrendStrategy
│   ├── risk/
│   │   └── risk_manager.py        # tamaño de posición, stops, límites diarios
│   ├── backtest/
│   │   └── engine.py              # motor de backtesting vela por vela
│   ├── api/
│   │   └── app.py                 # API FastAPI opcional
│   └── utils/
│       └── logger.py               # logging centralizado, sin exponer secretos
├── tests/                         # pytest: indicadores, estrategia, broker,
│                                  # risk manager, backtest, seguridad
├── data/                          # CSVs / SQLite db (gitignored)
└── logs/                         # logs rotativos (gitignored)
```

## Instalación

Requiere **Python 3.11+** (el proyecto usa `from __future__ import annotations`
y tipado moderno; en macOS, si solo tenés Python 3.9 vía Xcode, instalar
3.11 con `brew install python@3.11`).

```bash
cd bot-trader
python3.11 -m venv .venv
source .venv/bin/activate          # En Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
# Editar .env con tus credenciales de IOL (opcional para backtest/paper con CSV)
```

## Correr los tests

```bash
pytest -q
```

Incluye tests de seguridad (`tests/test_real_trading_safety.py`) que
verifican que **ninguna orden real pueda enviarse** mientras
`REAL_TRADING_ENABLED=false`, sin importar el modo del cliente.

## Cómo correr un backtest

Necesitás un CSV con columnas `timestamp,open,high,low,close,volume`
(o credenciales de IOL configuradas en `.env` para traer el histórico
directamente desde la API, una vez completados los endpoints reales):

```bash
python main.py backtest --symbol MELI --csv data/MELI_historico.csv
```

Salida: rentabilidad total, drawdown máximo, cantidad de operaciones,
win rate, ganancia/pérdida promedio, profit factor y relación riesgo/beneficio.

> El ticker debe coincidir EXACTAMENTE con el instrumento tal como figura
> en IOL. AAPL, MSFT, KO y MELI se usan en los ejemplos como CEDEARs
> genéricos — confirmá el símbolo exacto en la plataforma de IOL.

## Cómo correr paper trading

El estado de la cuenta de paper trading (efectivo, posiciones, trades,
PnL) **se persiste en SQLite** (`data/bot_trader.db`), así que se va
acumulando entre ejecuciones — no se resetea cada vez que corrés el CLI.

### Modo 1: evaluación puntual sobre un CSV

```bash
python main.py paper --symbol MELI --csv data/MELI_historico.csv
```

Evalúa la estrategia sobre la última vela del CSV, aplica `RiskManager`
(tamaño de posición, stop loss obligatorio, límites diarios) y, si
corresponde, ejecuta y guarda la operación. Útil para revisar manualmente
un símbolo o re-evaluar con un CSV actualizado.

### Modo 2: loop continuo sobre cotizaciones reales de IOL (`--live`)

Para que el bot vaya consultando el mercado solo, sin enviar **ninguna**
orden real (siempre usa `PersistentPaperBroker`, dinero ficticio):

```bash
python main.py paper --symbol GGAL --live --interval 60
```

Esto:
1. Se autentica contra IOL (necesita `IOL_USERNAME`/`IOL_PASSWORD` en `.env`
   — solo para *leer* cotizaciones, nunca para operar real).
2. Trae ~400 días de histórico para poder calcular EMA200, RSI, etc.
3. Cada `--interval` segundos consulta la cotización actual, evalúa
   `EMARSITrendStrategy`, y si hay señal válida, compra/vende con
   `RiskManager` aplicado — todo persistido en la base de datos.
4. Se detiene con `Ctrl+C`, o con `--max-iterations N` para pruebas cortas.

> ⚠️ Esto depende de los endpoints `get_market_data` / `get_historical_prices`
> de `IOLClient`, marcados como `PLACEHOLDER`. Si la primera corrida falla
> al autenticar o al traer cotizaciones, leé el mensaje de error: probablemente
> haya que ajustar el endpoint o el nombre de campo de precio en
> `bot_trader/broker/iol_client.py` y `bot_trader/runner.py` contra la
> documentación vigente de IOL. Mientras tanto, el Modo 1 (CSV) funciona
> sin depender de esto.

### Ver el estado de la cuenta (dashboard con colores)

```bash
python main.py status
```

Muestra un panel con efectivo disponible, PnL realizado acumulado,
posiciones abiertas y últimas operaciones — en verde cuando hay ganancia,
en rojo cuando hay pérdida.

Para dejarlo abierto en una terminal mientras `paper --live` corre en otra,
y que se actualice solo:

```bash
python main.py status --watch --refresh 5
```

(`Ctrl+C` para salir del modo `--watch`).

### Empezar de nuevo desde cero

Si querés reiniciar la cuenta de paper trading (otra ronda de pruebas con
capital limpio), borrá el archivo de base de datos:

```bash
rm data/bot_trader.db
```

(se vuelve a crear automáticamente con el capital de `CAPITAL_INICIAL_DEMO`
la próxima vez que corras cualquier comando).

## Cómo conectar con IOL cuando tengas las credenciales

Los endpoints de `bot_trader/broker/iol_client.py` están verificados
contra el spec oficial de IOL (Swagger v2, descubierto desde
`https://api.invertironline.com/swagger/ui/index`), no son placeholders
adivinados. Resumen de lo confirmado:

- **Autenticación**: `POST /token` (form-urlencoded), `username` +
  `password` + `grant_type=password` — IOL no usa client_id/client_secret.
  El bearer token dura 15 minutos; se renueva con
  `refresh_token=...&grant_type=refresh_token` al mismo endpoint.
- **Cuenta**: `GET /api/v2/estadocuenta` (saldo disponible anidado en
  `cuentas[].disponible` — usar `IOLClient.get_available_balance()`).
- **Cotización**: `GET /api/v2/{mercado}/Titulos/{simbolo}/Cotizacion`,
  con `mercado` = `bCBA` para CEDEARs/acciones argentinas.
- **Histórico**: `GET /api/v2/{mercado}/Titulos/{simbolo}/Cotizacion/seriehistorica/{desde}/{hasta}/{ajustada}`,
  donde `ajustada` es literalmente `"ajustada"` o `"sinAjustar"`.
- **Órdenes**: `POST /api/v2/operar/Comprar` / `.../Vender`, body con
  `mercado`, `simbolo`, `cantidad`, `precio` (obligatorio, incluso para
  "mercado"), `plazo` (t0/t1/t2/t3), `validez` (fecha) y `tipoOrden`
  (`precioMercado`/`precioLimite`).
- **Cancelación**: `DELETE /api/v2/operaciones/{numero}`.

Pasos para conectar:

1. Activar la API en tu cuenta de IOL: loguearte en invertironline.com →
   Mensajes → solicitar activación de APIs, y luego Mi Cuenta >
   Personalización > APIs para aceptar los términos.
2. Completá `IOL_USERNAME` e `IOL_PASSWORD` en `.env`.
3. Corré primero `python main.py analyze --symbol <TICKER>` (sin `--csv`)
   para validar que la autenticación y la traída de histórico funcionan,
   sin riesgo de enviar órdenes.
4. ⚠️ La propia documentación de IOL aclara: *"Todas las acciones
   realizadas por este medio impactan en el entorno REAL"*. Salvo que tu
   cuenta tenga habilitado el entorno Sandbox (pedirlo a IOL por
   mensajes), cualquier llamada autenticada opera contra tu cuenta real
   — incluso las de solo lectura no arriesgan capital, pero confirmá con
   IOL si tu cuenta tiene Sandbox disponible antes de hacer pruebas más
   intensivas.
5. Solo cuando todo lo anterior esté validado y hayas probado el sistema
   extensamente en backtest/paper, considerá activar
   `REAL_TRADING_ENABLED=true` en `.env`.

## Activar el modo real (cuando estés listo)

```bash
# En .env:
REAL_TRADING_ENABLED=true
```

```bash
python main.py live --symbol MELI
```

El CLI pedirá una confirmación explícita por consola
(`CONFIRMO OPERAR REAL <SYMBOL>`) antes de enviar cualquier orden, y cada
intento queda registrado en `logs/bot_trader.log`. Si
`REAL_TRADING_ENABLED=false`, el modo `live` se aborta inmediatamente, sin
excepción posible — esto está cubierto por tests automatizados.

## API FastAPI (opcional)

```bash
uvicorn bot_trader.api.app:app --reload
```

Endpoints: `GET /health`, `/portfolio`, `/positions`, `/trades`, `/signals`,
`POST /analyze/{symbol}`, `/paper/start` (body: `{"symbol": "GGAL", "interval_seconds": 60}`,
lanza el mismo loop en vivo de `paper --live` en un hilo en background),
`/paper/stop`, `/live/start` (siempre bloqueado con HTTP 403 si
`REAL_TRADING_ENABLED=false`). `/portfolio`, `/positions` y `/trades` leen
del mismo `data/bot_trader.db` que usa el CLI, así que reflejan el mismo
estado sin importar si operaste por CLI o por API.

## Próximos pasos sugeridos para mejorar el sistema

- Completar y validar los endpoints reales de IOL contra su documentación
  vigente (paso crítico antes de cualquier operación real, y antes de que
  `paper --live` funcione de punta a punta).
- Sumar walk-forward analysis o validación out-of-sample al backtesting,
  para reducir el riesgo de sobreajuste de los parámetros de la estrategia.
- Migrar `DATABASE_URL` a PostgreSQL/MySQL si el volumen de datos crece.
- Agregar más estrategias (heredando de `Strategy`) y comparar sus métricas
  de backtest antes de decidir cuál usar en paper trading.
- Sumar reporting (curva de equity, métricas) en un dashboard simple sobre
  los endpoints de la API, leyendo de la tabla `signals` para histórico
  completo de señales (hoy expuesta solo como mensaje informativo en
  `GET /signals`).
- Soportar más de un símbolo corriendo en simultáneo en `paper --live`
  (hoy el runner está pensado para un símbolo por proceso).
