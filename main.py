import os

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import StaticTokenVerifier
import httpx
from starlette.responses import JSONResponse
from starlette.requests import Request
import uvicorn

EXCHANGE_RATES_URL = "https://bcd-api-dca-ipa.cbsa-asfc.cloud-nuage.canada.ca/exchange-rate-lambda/exchange-rates"
REQUEST_TIMEOUT = httpx.Timeout(10.0)

MCP_BEARER_TOKEN = os.environ.get("MCP_BEARER_TOKEN")
if not MCP_BEARER_TOKEN:
    raise RuntimeError(
        "MCP_BEARER_TOKEN environment variable is not set. "
        "Set it to a long random secret before starting the server."
    )

auth_verifier = StaticTokenVerifier(
    tokens={MCP_BEARER_TOKEN: {"client_id": "bankofcanada-exchangerates-client"}}
)

# FastMCP server configuration
mcp = FastMCP("bankofcanada-exchangerates", auth=auth_verifier)

http_client = httpx.AsyncClient(timeout=REQUEST_TIMEOUT)


async def getExchangeRates():
    try:
        r = await http_client.get(EXCHANGE_RATES_URL)
        r.raise_for_status()
        return r.json()["ForeignExchangeRates"]
    except httpx.HTTPError as exc:
        raise ToolError("Unable to retrieve exchange rates right now") from exc
    except (KeyError, ValueError) as exc:
        raise ToolError("Unexpected response from the exchange rate provider") from exc


async def getExchangeRate(currencyCode: str):
    rates = await getExchangeRates()

    # find rate using FromCurrency field
    for rate in rates:
        if rate["FromCurrency"]["Value"] == currencyCode:
            return float(rate['Rate'])

    return None

@mcp.tool()
async def convertToCanadianDollars(amount: float, currencyCode: str):
    """
    Converts a given amount of Canadian Dollars (CAD) into a target foreign currency,
    using the Bank of Canada's current daily exchange rate.

    Args:
        amount: The amount in Canadian Dollars (CAD) to convert (e.g. 500.23)
        currencyCode: The ISO 4217 currency code of the target foreign currency (e.g. "USD")

    Returns:
        The equivalent amount in the target foreign currency
    """
    rate = await getExchangeRate(currencyCode)
    if rate is None:
        raise ToolError(f"Unknown currency code: {currencyCode!r}")
    convertedAmount = amount / rate
    return round(convertedAmount, 2)

@mcp.tool()
async def listCurrencies():
    """
    Lists all foreign currencies available for conversion in ISO 4217 currency code format

    Returns:
        foreign currency codes list
    """
    rates = await getExchangeRates()
    currencies = [x['FromCurrency']['Value'] for x in rates]
    return sorted(currencies)


# Add health check endpoint for Azure Container Apps
@mcp.custom_route("/health", methods=["GET"])
async def health_check(request):
    return JSONResponse({"status": "ok"})


def _require_bearer_token(request: Request) -> JSONResponse | None:
    """Checks the Authorization header for the plain REST routes below.

    Returns a 401 JSONResponse if the token is missing/invalid, else None.
    """
    header = request.headers.get("authorization", "")
    token = header[len("Bearer "):] if header.startswith("Bearer ") else ""
    if token != MCP_BEARER_TOKEN:
        return JSONResponse({"error": "invalid_token"}, status_code=401)
    return None


# Plain REST wrappers around the tools above, for callers (like Power
# Platform custom connectors) that want simple JSON in/out instead of the
# MCP JSON-RPC envelope.
@mcp.custom_route("/api/listCurrencies", methods=["GET"])
async def list_currencies_route(request: Request):
    unauthorized = _require_bearer_token(request)
    if unauthorized:
        return unauthorized
    currencies = await listCurrencies.fn()
    return JSONResponse({"currencies": currencies})


@mcp.custom_route("/api/convertToCanadianDollars", methods=["POST"])
async def convert_to_cad_route(request: Request):
    unauthorized = _require_bearer_token(request)
    if unauthorized:
        return unauthorized
    body = await request.json()
    try:
        amount = float(body["amount"])
        currency_code = str(body["currencyCode"])
    except (KeyError, TypeError, ValueError):
        return JSONResponse(
            {"error": "amount (number) and currencyCode (string) are required"},
            status_code=400,
        )
    try:
        converted = await convertToCanadianDollars.fn(amount, currency_code)
    except ToolError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"amount": amount, "currencyCode": currency_code, "convertedAmount": converted})


# Create a Starlette ASGI web application for uvicorn to serve
# stateless_http + json_response let each request be self-contained (no
# initialize/session handshake needed), which is required for callers like
# Power Platform custom connectors that can't maintain an MCP session.
app = mcp.http_app(stateless_http=True, json_response=True)

if __name__ == "__main__":
     uvicorn.run(app, host="0.0.0.0", port=8000)
    # import asyncio
    # result = asyncio.run(listCurrencies.fn())
    # print(result)