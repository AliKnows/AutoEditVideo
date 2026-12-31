"""Cliente de integraci\u00f3n con Buffer API (GraphQL).

Este cliente implementa la comunicaci\u00f3n con Buffer para:
- Autenticar mediante API key.
- Consultar organizaciones y canales (TikTok y otras redes).
- Subir recursos multimedia (media assets) mediante protocolo tus.
- Crear publicaciones (posts) y programarlas.

IMPORTANTE: Buffer ha migrado su API REST legacy a GraphQL. Todos los
endpoints van a un \u00fanico endpoint POST: https://api.buffer.com

Documentaci\u00f3n oficial: https://developers.buffer.com/
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

GRAPHQL_ENDPOINT = "https://api.buffer.com"
UPLOAD_ENDPOINT = "https://uploads.buffer.com/uploads"
UPLOAD_URL_ENDPOINT = "https://uploads.buffer.com/uploads/url"
REQUEST_TIMEOUT = httpx.Timeout(120.0, connect=10.0)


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
    """Cliente GraphQL para Buffer API.

    Args:
        api_key: Clave de API de Buffer (solo backend, nunca se expone).
        organization_id: ID de la organizaci\u00f3n de Buffer.
        client: Cliente httpx opcional (para tests con mocks).
    """

    def __init__(
        self,
        api_key: str,
        organization_id: str | None = None,
        client: httpx.AsyncClient | None = None,
        base_url: str | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise BufferClientError(
                "BUFFER_API_KEY_MISSING",
                "Falta BUFFER_API_KEY para conectar con Buffer.",
            )
        self.api_key = api_key.strip()
        self.organization_id = organization_id
        self.base_url = (base_url or GRAPHQL_ENDPOINT).rstrip("/")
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

    async def _graphql(
        self,
        query: str,
        operation_name: str | None = None,
    ) -> dict[str, Any]:
        """Ejecuta una consulta o mutaci\u00f3n GraphQL."""
        payload: dict[str, Any] = {"query": query}
        if operation_name:
            payload["operationName"] = operation_name
        try:
            response = await self._client.post(
                self.base_url,
                headers=self._headers(),
                json=payload,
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

        if "errors" in body:
            errs = body["errors"]
            msg = "; ".join(str(e.get("message", e)) for e in errs)
            code = errs[0].get("extensions", {}).get("code", "BUFFER_GRAPHQL_ERROR")
            raise BufferClientError(code, msg, status_code=response.status_code, details=body)
        return body.get("data", {})

    async def close(self) -> None:
        """Cierra el cliente HTTP si es propio."""
        if self._own_client:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # Consultas (queries)
    # ------------------------------------------------------------------

    async def get_account(self) -> dict[str, Any]:
        """Obtiene informaci\u00f3n de la cuenta y organizaciones."""
        query = """
        query GetAccount {
          account {
            id
            email
            name
            organizations {
              id
              name
              ownerEmail
            }
          }
        }
        """
        return await self._graphql(query, "GetAccount")

    async def get_channels(self) -> dict[str, Any]:
        """Obtiene los canales de la organizaci\u00f3n."""
        if not self.organization_id:
            raise BufferClientError(
                "BUFFER_ORG_ID_MISSING",
                "Falta BUFFER_ORGANIZATION_ID para listar canales.",
            )
        query = f"""
        query GetChannels {{
          channels(input: {{ organizationId: "{self.organization_id}" }}) {{
            id
            name
            displayName
            service
            avatar
            isQueuePaused
          }}
        }}
        """
        return await self._graphql(query, "GetChannels")

    async def get_asset_status(self, asset_ids: list[str]) -> dict[str, Any]:
        """Consulta el estado de uno o varios assets por ID."""
        ids_json = json.dumps(asset_ids)
        query = f"""
        query GetAssets {{
          assets(input: {{ organizationId: "{self.organization_id}", ids: {ids_json} }}) {{
            edges {{
              node {{
                id
                status
                type
              }}
            }}
          }}
        }}
        """
        return await self._graphql(query, "GetAssets")

    # ------------------------------------------------------------------
    # Subida de medios (tus protocol)
    # ------------------------------------------------------------------

    async def upload_file(
        self,
        file_path: str,
        mime_type: str,
    ) -> dict[str, Any]:
        """Sube un archivo de video a Buffer mediante protocolo tus.

        Args:
            file_path: Ruta local del archivo.
            mime_type: Tipo MIME del archivo (video/mp4, video/quicktime).

        Returns:
            Diccionario con el asset { id, type, mimeType, size, status, source }.
        """
        import os

        path = os.path.abspath(file_path)
        if not os.path.isfile(path):
            raise BufferClientError(
                "BUFFER_FILE_NOT_FOUND",
                f"El archivo no existe: {file_path}",
            )

        file_size = os.path.getsize(path)
        file_name = os.path.basename(path)
        org_id = self.organization_id or ""

        if not org_id:
            raise BufferClientError(
                "BUFFER_ORG_ID_MISSING",
                "Falta BUFFER_ORGANIZATION_ID para subir medios.",
            )

        # Codificar metadata en base64 (tus protocol)
        filename_b64 = base64.b64encode(file_name.encode("utf-8")).decode("ascii")
        org_b64 = base64.b64encode(org_id.encode("utf-8")).decode("ascii")

        upload_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Tus-Resumable": "1.0.0",
            "Content-Type": "application/offset+octet-stream",
            "Upload-Length": str(file_size),
            "Upload-Metadata": f"filename {filename_b64},organizationId {org_b64}",
        }

        try:
            with open(path, "rb") as f:
                file_data = f.read()

            response = await self._client.post(
                UPLOAD_ENDPOINT,
                headers=upload_headers,
                content=file_data,
            )
        except httpx.HTTPError as exc:
            raise BufferClientError(
                "BUFFER_UPLOAD_NETWORK_ERROR",
                f"No se pudo subir el archivo a Buffer: {exc}",
            ) from exc

        if response.status_code in (200, 201):
            try:
                asset = response.json()
            except ValueError:
                asset = {}
            return {
                "id": asset.get("id", ""),
                "type": asset.get("type", "video"),
                "mime_type": asset.get("mimeType", mime_type),
                "size": asset.get("size", file_size),
                "status": asset.get("status", "ready"),
                "source": asset.get("source", ""),
                "video": asset.get("video", {}),
            }
        elif response.status_code == 422:
            raise BufferClientError(
                "BUFFER_UPLOAD_INVALID",
                "Buffer no pudo leer o procesar el archivo.",
                status_code=422,
                details={"body": response.text[:500]},
            )
        elif response.status_code == 403:
            raise BufferClientError(
                "BUFFER_UPLOAD_FORBIDDEN",
                "El token no tiene el scope assets:write o no puede subir a esta organizaci\u00f3n.",
                status_code=403,
            )
        elif response.status_code == 413:
            raise BufferClientError(
                "BUFFER_UPLOAD_TOO_LARGE",
                "El archivo excede el tama\u00f1o m\u00e1ximo permitido.",
                status_code=413,
            )
        elif response.status_code == 415:
            raise BufferClientError(
                "BUFFER_UPLOAD_UNSUPPORTED",
                "El formato de archivo no es compatible.",
                status_code=415,
            )
        else:
            raise BufferClientError(
                "BUFFER_UPLOAD_ERROR",
                f"Error subiendo archivo (HTTP {response.status_code}).",
                status_code=response.status_code,
                details={"body": response.text[:500]},
            )

    async def upload_from_url(
        self,
        url: str,
        file_name: str,
    ) -> dict[str, Any]:
        """Sube un archivo desde una URL p\u00fablica a Buffer.

        Buffer descarga el archivo y lo almacena como asset.

        Args:
            url: URL HTTPS p\u00fablica del video.
            file_name: Nombre del archivo con extensi\u00f3n.

        Returns:
            Diccionario con el asset.
        """
        org_id = self.organization_id or ""
        if not org_id:
            raise BufferClientError(
                "BUFFER_ORG_ID_MISSING",
                "Falta BUFFER_ORGANIZATION_ID para subir desde URL.",
            )

        payload = {
            "url": url,
            "metadata": {
                "filename": file_name,
                "organizationId": org_id,
            },
        }

        try:
            response = await self._client.post(
                UPLOAD_URL_ENDPOINT,
                headers=self._headers(),
                json=payload,
            )
        except httpx.HTTPError as exc:
            raise BufferClientError(
                "BUFFER_UPLOAD_URL_NETWORK_ERROR",
                f"No se pudo subir desde URL: {exc}",
            ) from exc

        if response.status_code == 200:
            asset = response.json()
            return {
                "id": asset.get("id", ""),
                "type": asset.get("type", "video"),
                "mime_type": asset.get("mimeType", "video/mp4"),
                "size": asset.get("size", 0),
                "status": asset.get("status", "ready"),
                "source": asset.get("source", ""),
            }
        elif response.status_code == 202:
            asset = response.json()
            return {
                "id": asset.get("id", ""),
                "type": asset.get("type", "video"),
                "mime_type": "video/mp4",
                "size": 0,
                "status": asset.get("status", "processing"),
                "source": "",
            }
        elif response.status_code == 422:
            raise BufferClientError(
                "BUFFER_UPLOAD_URL_INVALID",
                "Buffer no pudo descargar el archivo desde la URL.",
                status_code=422,
            )
        else:
            raise BufferClientError(
                "BUFFER_UPLOAD_URL_ERROR",
                f"Error subiendo desde URL (HTTP {response.status_code}).",
                status_code=response.status_code,
                details={"body": response.text[:500]},
            )

    # ------------------------------------------------------------------
    # Mutaciones (mutations)
    # ------------------------------------------------------------------

    async def create_post(
        self,
        *,
        channel_id: str,
        text: str,
        asset_id: str | None = None,
        scheduling_type: str = "automatic",
        mode: str = "addToQueue",
        due_at: str | None = None,
    ) -> dict[str, Any]:
        """Crea una publicaci\u00f3n en Buffer.

        Args:
            channel_id: ID del canal destino (TikTok, etc.).
            text: Texto de la publicaci\u00f3n.
            asset_id: ID del asset multimedia ya subido (opcional).
            scheduling_type: "automatic" o "notification".
            mode: "addToQueue", "customScheduled", "shareNow", "shareNext".
            due_at: Fecha/hora ISO 8601 si mode es customScheduled.
        """
        assets_input = ""
        if asset_id:
            assets_input = f"""
      assets: [{{
        video: {{
          id: "{asset_id}"
          metadata: {{ thumbnailOffset: 2000 }}
        }}
      }}]
            """

        due_at_input = ""
        if due_at and mode == "customScheduled":
            due_at_input = f'\n      dueAt: "{due_at}"'

        query = f"""
        mutation CreatePost {{
          createPost(input: {{
            text: """ + json.dumps(text) + """
            channelId: "{channel_id}"
            schedulingType: {scheduling_type}
            mode: {mode}{due_at_input}
            {assets_input}
          }}) {{
            ... on PostActionSuccess {{
              post {{
                id
                text
                schedulingType
                dueAt
                status
                channelId
              }}
            }}
            ... on MutationError {{
              message
            }}
          }}
        }}
        """
        result = await self._graphql(query, "CreatePost")
        create_post = result.get("createPost", {})
        if "message" in create_post:
            raise BufferClientError(
                "BUFFER_CREATE_POST_ERROR",
                create_post["message"],
                details=create_post,
            )
        post = create_post.get("post", {})
        return {
            "publication_id": post.get("id", ""),
            "text": post.get("text", ""),
            "scheduling_type": post.get("schedulingType", ""),
            "due_at": post.get("dueAt"),
            "status": post.get("status", ""),
            "channel_id": post.get("channelId", ""),
        }

    async def get_post_status(self, post_id: str) -> dict[str, Any]:
        """Consulta el estado de un post por ID."""
        query = f"""
        query GetPost {{
          post(input: {{ id: "{post_id}" }}) {{
            id
            text
            status
            dueAt
            sentAt
            channelId
          }}
        }}
        """
        result = await self._graphql(query, "GetPost")
        post = result.get("post", {})
        return {
            "publication_id": post.get("id", ""),
            "text": post.get("text", ""),
            "status": post.get("status", ""),
            "due_at": post.get("dueAt"),
            "sent_at": post.get("sentAt"),
            "channel_id": post.get("channelId", ""),
        }
