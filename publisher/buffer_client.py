"""Cliente de integraci\u00f3n con Buffer API.

Este cliente implementa la comunicaci\u00f3n con Buffer para:
- Autenticar mediante API key.
- Consultar organizaciones y perfiles/canales.
- Subir recursos multimedia (media assets).
- Crear publicaciones (updates) y programarlas.

IMPORTANTE: Los endpoints, campos y cuerpos de solicitud exactos deben
verificarse contra la documentaci\u00f3n oficial vigente de Buffer:
https://developers.buffer.com/
https://buffer.com/developers

Este cliente no inventa respuestas de Buffer. Cada m\u00e9todo lanza
BufferClientError con un c\u00f3digo claro cuando la API no responde como
se espera.
"""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_BASE_URL = "https://api.bufferapp.com/1"
REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class BufferClientError(RuntimeError):
    """Error devuelto por el cliente de Buffer."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class BufferClient:
    """Cliente HTTP para Buffer API v1.

    Args:
        api_key: Clave de API de Buffer (solo backend, nunca se expone).
        base_url: URL base de la API de Buffer.
        client: Cliente httpx opcional (para tests con mocks).
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise BufferClientError(
                "BUFFER_API_KEY_MISSING",
                "Falta BUFFER_API_KEY para conectar con Buffer.",
            )
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(timeout=REQUEST_TIMEOUT)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _url(self, path: str) -> str:
        from urllib.parse import urljoin

        return urljoin(self.base_url + "/", path.lstrip("/"))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = self._url(path)
        try:
            response = await self._client.request(
                method,
                url,
                headers=self._headers(),
                json=json,
                params=params,
            )
        except httpx.HTTPError as exc:
            raise BufferClientError(
                "BUFFER_NETWORK_ERROR",
                f"No se pudo comunicar con Buffer: {exc}",
            ) from exc

        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text}

        if response.status_code >= 400:
            code = str(body.get("error", {}).get("code", "BUFFER_API_ERROR"))
            message = str(body.get("error", {}).get("message", response.text))
            raise BufferClientError(
                code,
                message,
                status_code=response.status_code,
                details=body,
            )
        return body

    async def close(self) -> None:
        """Cierra el cliente HTTP si es propio."""
        if self._own_client:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # Autenticaci\u00f3n y perfil
    # ------------------------------------------------------------------

    async def verify_credentials(self) -> dict[str, Any]:
        """Verifica que la API key de Buffer es v\u00e1lida.

        Retorna informaci\u00f3n no sensible del usuario autenticado.
        """
        return await self._request("GET", "/user.json")

    # ------------------------------------------------------------------
    # Perfiles/canales (organizaciones)
    # ------------------------------------------------------------------

    async def list_profiles(
        self, organization_id: str | None = None
    ) -> dict[str, Any]:
        """Lista los perfiles/canales sociales disponibles en Buffer.

        Args:
            organization_id: ID de la organizaci\u00f3n (opcional).
        """
        params: dict[str, Any] = {}
        if organization_id:
            params["organization_id"] = organization_id
        return await self._request("GET", "/profiles.json", params=params)

    # ------------------------------------------------------------------
    # Recursos multimedia
    # ------------------------------------------------------------------

    async def create_media_asset(
        self,
        *,
        file_path: str,
        mime_type: str,
        size_bytes: int,
    ) -> dict[str, Any]:
        """Crea un recurso multimedia en Buffer para su posterior carga.

        Verificar en la documentaci\u00f3n de Buffer el endpoint exacto para
        inicializar la carga de video (media asset creation).
        """
        return await self._request(
            "POST",
            "/media/create.json",
            json={
                "file_path": file_path,
                "mime_type": mime_type,
                "size_bytes": size_bytes,
            },
        )

    async def upload_media(
        self,
        *,
        upload_url: str,
        file_path: str,
        mime_type: str,
    ) -> dict[str, Any]:
        """Transfiere el archivo de video a la URL de carga de Buffer.

        Verificar el mecanismo oficial de carga (PUT/POST con Content-Range
        o multipart) en la documentaci\u00f3n de Buffer.
        """
        raise BufferClientError(
            "BUFFER_NOT_IMPLEMENTED",
            "La transferencia de medios requiere el endpoint oficial de Buffer "
            "para carga de archivos.",
        )

    # ------------------------------------------------------------------
    # Publicaciones (updates)
    # ------------------------------------------------------------------

    async def create_update(
        self,
        *,
        profile_ids: list[str],
        text: str,
        media_id: str | None = None,
        scheduled_at: str | None = None,
        method: str = "automatic",
    ) -> dict[str, Any]:
        """Crea una publicaci\u00f3n en Buffer.

        Args:
            profile_ids: IDs de los perfiles/canales destino.
            text: Texto de la publicaci\u00f3n.
            media_id: ID del recurso multimedia ya subido.
            scheduled_at: Fecha/hora programada (ISO 8601) o None para cola autom\u00e1tica.
            method: "automatic" o "notification".
        """
        payload: dict[str, Any] = {
            "profile_ids": profile_ids,
            "text": text,
            "method": method,
        }
        if media_id:
            payload["media_ids"] = [media_id]
        if scheduled_at:
            payload["scheduled_at"] = scheduled_at
        return await self._request("POST", "/updates/create.json", json=payload)

    async def get_update_status(self, update_id: str) -> dict[str, Any]:
        """Consulta el estado de una publicaci\u00f3n en Buffer."""
        return await self._request("GET", f"/updates/{update_id}.json")
