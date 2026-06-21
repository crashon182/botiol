"""
Cliente para la API REST de InvertirOnline (IOL).

Los endpoints y formatos de este archivo fueron verificados contra la
documentación oficial vigente al momento de escribir este código:
  - https://api.invertironline.com/Help/Autenticacion (autenticación)
  - https://api.invertironline.com/v2/swagger (spec Swagger/OpenAPI v2,
    descubierta desde https://api.invertironline.com/swagger/ui/index)

Si IOL cambia su API en el futuro, volver a esas URLs (o pedir el spec
actualizado a `GET /v2/swagger`) para confirmar antes de operar con
dinero real.

⚠️ Importante según la propia documentación de IOL: "Todas las acciones
realizadas por este medio impactan en el entorno REAL." — es decir, salvo
que tu cuenta tenga habilitado el entorno Sandbox (pedirlo a IOL desde la
sección de mensajes de la plataforma), cualquier llamada autenticada
contra esta API (incluso solo lectura) opera contra tu cuenta real. Por
eso esta clase nunca envía `place_order`/`cancel_order` salvo que se
cumplan ambas condiciones de seguridad descritas más abajo.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Literal

import httpx

from bot_trader.config.settings import IOLCredentials, settings
from bot_trader.utils.logger import get_logger, mask_secret

logger = get_logger(__name__)

OrderSideType = Literal["buy", "sell"]
OrderType = Literal["market", "limit"]

# Mercados válidos según el spec oficial de IOL (OJO: el casing exacto,
# con la primera letra en minúscula, importa para el enum del lado del
# servidor). "bCBA" es el mercado de CEDEARs/acciones argentinas.
Market = Literal["bCBA", "nYSE", "nASDAQ", "aMEX", "bCS", "rOFX"]

# Plazo de liquidación: t0 = inmediato, t1 = 24hs, t2 = 72hs, t3 = ...
Plazo = Literal["t0", "t1", "t2", "t3"]


class IOLAuthenticationError(RuntimeError):
    """Falló la autenticación contra la API de IOL."""


class IOLAPIError(RuntimeError):
    """La API de IOL devolvió un error de negocio/HTTP."""


class RealTradingDisabledError(RuntimeError):
    """Se intentó enviar una orden real con REAL_TRADING_ENABLED=false."""


class IOLClient:
    """
    Cliente HTTP para la API de IOL con dos modos de operación:

    - demo_mode=True (por defecto): el cliente puede autenticar y leer
      datos de mercado/portafolio reales (si hay credenciales), pero
      `place_order` jamás llega a la red: solo loguea y devuelve una
      respuesta simulada.
    - demo_mode=False: `place_order` solo llega a la red si, ADEMÁS,
      settings.real_trading_enabled es True. Si no lo es, se lanza
      RealTradingDisabledError sin excepción posible.
    """

    TOKEN_URL = "/token"

    def __init__(
        self,
        credentials: IOLCredentials | None = None,
        demo_mode: bool = True,
        timeout: float = 15.0,
    ) -> None:
        self.credentials = credentials or settings.iol
        self.demo_mode = demo_mode
        self._client = httpx.Client(base_url=self.credentials.base_url, timeout=timeout)
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expires_at: dt.datetime | None = None

    # ------------------------------------------------------------------
    # Autenticación — POST /token, application/x-www-form-urlencoded.
    # IOL NO usa client_id/client_secret (a diferencia de otros OAuth2):
    # solo username + password + grant_type para el login inicial, y
    # refresh_token + grant_type para renovar.
    # ------------------------------------------------------------------
    def authenticate(self) -> None:
        """Login inicial: POST /token con grant_type=password."""
        if not self.credentials.is_complete():
            raise IOLAuthenticationError(
                "Faltan credenciales IOL_USERNAME/IOL_PASSWORD en el entorno."
            )

        payload = {
            "username": self.credentials.username,
            "password": self.credentials.password,
            "grant_type": "password",
        }

        logger.info(
            "Autenticando contra IOL (usuario=%s)", mask_secret(self.credentials.username)
        )
        self._request_token(payload)
        logger.info("Autenticación IOL exitosa.")

    def refresh_token(self) -> None:
        """Renueva el access_token: POST /token con grant_type=refresh_token."""
        if not self._refresh_token:
            logger.warning("No hay refresh_token disponible; reautenticando desde cero.")
            self.authenticate()
            return

        payload = {
            "refresh_token": self._refresh_token,
            "grant_type": "refresh_token",
        }
        self._request_token(payload)
        logger.info("Token IOL renovado correctamente.")

    def _request_token(self, payload: dict[str, str]) -> None:
        try:
            response = self._client.post(
                self.TOKEN_URL,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            logger.error("IOL rechazó la autenticación (HTTP %s)", exc.response.status_code)
            raise IOLAuthenticationError(
                f"IOL rechazó las credenciales o el refresh token (HTTP {exc.response.status_code})."
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Error de conexión autenticando contra IOL: %s", exc)
            raise IOLAuthenticationError(f"No se pudo conectar a IOL: {exc}") from exc

        data = response.json()
        self._access_token = data.get("access_token")
        self._refresh_token = data.get("refresh_token")
        # IOL documenta que el bearer token dura 15 minutos (900s); por las
        # dudas restamos un margen de 30s para renovar antes de que expire.
        expires_in = int(data.get("expires_in", 900))
        self._token_expires_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(
            seconds=max(expires_in - 30, 0)
        )

        if not self._access_token:
            raise IOLAuthenticationError("La respuesta de IOL no incluyó access_token.")

    def _ensure_valid_token(self) -> None:
        if self._access_token is None:
            self.authenticate()
            return
        if self._token_expires_at and dt.datetime.now(dt.timezone.utc) >= self._token_expires_at:
            logger.info("Token IOL por expirar, renovando...")
            self.refresh_token()

    def _auth_headers(self) -> dict[str, str]:
        self._ensure_valid_token()
        return {"Authorization": f"Bearer {self._access_token}"}

    def _get(self, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.get(path, headers=self._auth_headers(), **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            logger.error("IOL devolvió HTTP %s para GET %s", exc.response.status_code, path)
            raise IOLAPIError(
                f"GET {path} -> HTTP {exc.response.status_code}: {exc.response.text[:300]}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Error de conexión en GET %s: %s", path, exc)
            raise IOLAPIError(str(exc)) from exc

    # ------------------------------------------------------------------
    # Lectura de cuenta y mercado
    # ------------------------------------------------------------------
    def get_account_status(self) -> dict[str, Any]:
        """GET /api/v2/estadocuenta -> {cuentas: [...], estadisticas: [...], totalEnPesos}."""
        return self._get("/api/v2/estadocuenta")

    def get_available_balance(self, account_type: str | None = None) -> float:
        """
        Extrae el saldo disponible (`disponible`) de la primera cuenta que
        coincida, ya que `estadocuenta` puede devolver varias cuentas
        (pesos, dólares, etc.). Si no se especifica `account_type`
        (ej. "inversion_Argentina_Pesos"), devuelve la primera cuenta operable.
        """
        status = self.get_account_status()
        cuentas = status.get("cuentas", [])
        for cuenta in cuentas:
            if account_type is None or cuenta.get("tipo") == account_type:
                if cuenta.get("estado", "operable") == "operable" or account_type is not None:
                    return float(cuenta.get("disponible", 0.0))
        return 0.0

    def get_portfolio(self, country: str = "argentina") -> dict[str, Any]:
        """GET /api/v2/portafolio/{pais}. `pais` debe ser 'argentina' o
        'estados_Unidos' (enum exacto de la API)."""
        return self._get(f"/api/v2/portafolio/{country}")

    def get_market_data(
        self, symbol: str, market: Market = "bCBA", plazo: Plazo = "t0"
    ) -> dict[str, Any]:
        """
        Cotización actual: GET /api/v2/{mercado}/Titulos/{simbolo}/Cotizacion
        El `symbol` debe coincidir EXACTAMENTE con el ticker tal cual figura
        en IOL (puede diferir del ticker original en EEUU para CEDEARs).
        Devuelve un dict con, entre otros, `ultimoPrecio`, `apertura`,
        `maximo`, `minimo`, `volumenNominal`, `fechaHora`.
        """
        return self._get(
            f"/api/v2/{market}/Titulos/{symbol}/Cotizacion", params={"model.plazo": plazo}
        )

    def get_historical_prices(
        self,
        symbol: str,
        timeframe: str,
        from_date: dt.date,
        to_date: dt.date,
        market: Market = "bCBA",
        adjusted: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Serie histórica diaria:
        GET /api/v2/{mercado}/Titulos/{simbolo}/Cotizacion/seriehistorica/{fechaDesde}/{fechaHasta}/{ajustada}

        Nota: la API de IOL no tiene un parámetro de timeframe intradiario
        documentado en este endpoint — siempre devuelve velas diarias. El
        parámetro `timeframe` se conserva en la firma para no romper el
        resto del proyecto, pero hoy no tiene efecto sobre la llamada real.
        `ajustada` se traduce al literal "ajustada"/"sinAjustar" que pide
        la API (no es un booleano de texto "true"/"false").
        """
        ajustada_literal = "ajustada" if adjusted else "sinAjustar"
        path = (
            f"/api/v2/{market}/Titulos/{symbol}/Cotizacion/seriehistorica/"
            f"{from_date.isoformat()}/{to_date.isoformat()}/{ajustada_literal}"
        )
        return self._get(path)

    # ------------------------------------------------------------------
    # Órdenes — esta es la zona crítica de seguridad del proyecto
    # ------------------------------------------------------------------
    def place_order(
        self,
        symbol: str,
        side: OrderSideType,
        quantity: float,
        price: float | None = None,
        order_type: OrderType = "market",
        market: Market = "bCBA",
        plazo: Plazo = "t0",
        validez: dt.date | None = None,
    ) -> dict[str, Any]:
        """
        Envía una orden de compra/venta.

        REGLAS DE SEGURIDAD (no remover):
          1. Si self.demo_mode es True, NUNCA se llega a la red: se
             registra la intención en logs y se devuelve una respuesta
             simulada con status "demo_simulated".
          2. Si self.demo_mode es False, se exige además que
             settings.real_trading_enabled sea True. Si no lo es, se
             lanza RealTradingDisabledError.

        Endpoints reales (confirmados contra el spec oficial de IOL):
          POST /api/v2/operar/Comprar  (ComprarBindingModel)
          POST /api/v2/operar/Vender   (VenderBindingModel)
        Ambos requieren `precio` y `validez` (fecha de validez de la orden)
        incluso para órdenes de mercado — es un campo de la API de IOL, no
        una decisión de este proyecto.
        """
        self._validate_order_params(symbol, quantity, price)

        if self.demo_mode:
            logger.info(
                "[DEMO] Orden simulada: %s %s x%s @ %s (%s) — NO se envía a IOL",
                side.upper(),
                symbol,
                quantity,
                price if price is not None else "market",
                order_type,
            )
            return {
                "status": "demo_simulated",
                "symbol": symbol,
                "side": side,
                "quantity": quantity,
                "price": price,
                "order_type": order_type,
            }

        if not settings.real_trading_enabled:
            logger.warning(
                "Intento de orden REAL bloqueado por REAL_TRADING_ENABLED=false: %s %s x%s",
                side,
                symbol,
                quantity,
            )
            raise RealTradingDisabledError(
                "REAL_TRADING_ENABLED=false: no se pueden enviar órdenes reales. "
                "Activar explícitamente la variable de entorno solo después de "
                "probar el sistema a fondo."
            )

        if price is None:
            raise ValueError(
                "La API de IOL exige un campo 'precio' incluso para órdenes de "
                "mercado (se usa como referencia/protección)."
            )

        validez = validez or dt.date.today()
        tipo_orden = "precioMercado" if order_type == "market" else "precioLimite"
        endpoint = "/api/v2/operar/Comprar" if side == "buy" else "/api/v2/operar/Vender"
        payload = {
            "mercado": market,
            "simbolo": symbol,
            "cantidad": quantity,
            "precio": price,
            "plazo": plazo,
            "validez": validez.isoformat(),
            "tipoOrden": tipo_orden,
        }

        logger.warning(
            "ENVIANDO ORDEN REAL A IOL: %s %s x%s @ %s",
            side.upper(),
            symbol,
            quantity,
            price,
        )
        try:
            response = self._client.post(endpoint, json=payload, headers=self._auth_headers())
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            logger.error("IOL rechazó la orden (HTTP %s): %s", exc.response.status_code, exc.response.text[:300])
            raise IOLAPIError(
                f"IOL rechazó la orden (HTTP {exc.response.status_code}): {exc.response.text[:300]}"
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Error de conexión enviando orden real a IOL: %s", exc)
            raise IOLAPIError(str(exc)) from exc

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        """
        Cancela una operación: DELETE /api/v2/operaciones/{numero}.
        `order_id` debe ser el número de operación devuelto por IOL al
        crear la orden (entero, aunque se acepta como str/int acá).
        """
        if self.demo_mode:
            logger.info("[DEMO] Cancelación simulada de orden %s", order_id)
            return {"status": "demo_simulated_cancel", "order_id": order_id}

        if not settings.real_trading_enabled:
            raise RealTradingDisabledError(
                "REAL_TRADING_ENABLED=false: no se pueden cancelar órdenes reales."
            )

        try:
            response = self._client.delete(
                f"/api/v2/operaciones/{order_id}", headers=self._auth_headers()
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            logger.error("IOL rechazó la cancelación (HTTP %s)", exc.response.status_code)
            raise IOLAPIError(
                f"IOL rechazó la cancelación (HTTP {exc.response.status_code})."
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("Error de conexión cancelando orden %s en IOL: %s", order_id, exc)
            raise IOLAPIError(str(exc)) from exc

    # ------------------------------------------------------------------
    # Validación
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_order_params(symbol: str, quantity: float, price: float | None) -> None:
        if not symbol or not isinstance(symbol, str):
            raise ValueError("El símbolo es inválido o está vacío.")
        if quantity <= 0:
            raise ValueError("La cantidad debe ser mayor a cero.")
        if price is not None and price <= 0:
            raise ValueError("El precio, si se especifica, debe ser mayor a cero.")

    def close(self) -> None:
        self._client.close()
