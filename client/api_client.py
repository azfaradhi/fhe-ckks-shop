from __future__ import annotations

from typing import Any

import httpx

from client.config import ClientConfig


class ServerConnectionError(Exception):
    """Raised when the HTTP server cannot be reached or times out."""


class ApiClientError(Exception):
    """Raised when the HTTP server returns a non-2xx error response."""

    def __init__(
        self,
        status_code: int,
        user_message: str,
        server_error: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(user_message)
        self.status_code = status_code
        self.user_message = user_message
        self.server_error = server_error
        self.details = details or []


def _map_status_message(status_code: int, server_error: str) -> str:
    if status_code == 400:
        return f"permintaan atau payload ditolak server (400): {server_error}"
    if status_code == 404:
        return f"akun belum aktif di server (404): {server_error}"
    if status_code == 409:
        return f"akun sudah aktif di server (409): {server_error}"
    if status_code == 500:
        return f"terjadi kesalahan internal di server (500): {server_error}"
    return f"server mengembalikan galat ({status_code}): {server_error}"


class ApiClient:
    """Pure HTTP REST client communicating with the separate FHE shop server process."""

    def __init__(
        self,
        config: ClientConfig,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config
        client_kwargs: dict[str, Any] = {
            "base_url": config.server_url,
            "timeout": config.http_timeout,
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        self._client = httpx.Client(**client_kwargs)

    def __enter__(self) -> ApiClient:
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self._client.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.TimeoutException, httpx.RequestError) as exc:
            raise ServerConnectionError("server tidak dapat dihubungi") from exc

        if 200 <= response.status_code < 300:
            try:
                payload = response.json()
            except ValueError as exc:
                raise ApiClientError(
                    response.status_code,
                    "respons server bukan JSON yang valid",
                    "invalid JSON response",
                ) from exc
            if not isinstance(payload, dict):
                raise ApiClientError(
                    response.status_code,
                    "format respons server tidak valid",
                    "non-object JSON response",
                )
            return payload

        server_error = f"HTTP {response.status_code}"
        details: list[dict[str, Any]] = []
        try:
            err_body = response.json()
            if isinstance(err_body, dict):
                if isinstance(err_body.get("error"), str) and err_body["error"]:
                    server_error = err_body["error"]
                if isinstance(err_body.get("details"), list):
                    details = err_body["details"]
        except ValueError:
            pass

        raise ApiClientError(
            response.status_code,
            _map_status_message(response.status_code, server_error),
            server_error,
            details=details,
        )

    def get_info(self) -> dict[str, Any]:
        return self._request("GET", "/api/info")

    def get_catalog(self) -> dict[str, Any]:
        return self._request("GET", "/api/catalog")

    def activate(
        self,
        user_id: str,
        params_b64: str,
        public_key_b64: str,
        relin_key_b64: str,
        balance_ct_b64: str,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/activate",
            json={
                "user_id": user_id,
                "params": params_b64,
                "public_key": public_key_b64,
                "relin_key": relin_key_b64,
                "balance_ct": balance_ct_b64,
            },
        )

    def get_balance(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", "/api/balance", params={"user_id": user_id})

    def topup(self, user_id: str, amount_ct_b64: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/topup",
            json={"user_id": user_id, "amount_ct": amount_ct_b64},
        )

    def transact(
        self,
        user_id: str,
        product_id: str,
        discount_code: str | None,
        quantity_ct_b64: str,
        metadata_ct_b64: str,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/transact",
            json={
                "user_id": user_id,
                "product_id": product_id,
                "discount_code": discount_code,
                "quantity_ct": quantity_ct_b64,
                "metadata_ct": metadata_ct_b64,
            },
        )

    def get_transactions(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", "/api/transactions", params={"user_id": user_id})
