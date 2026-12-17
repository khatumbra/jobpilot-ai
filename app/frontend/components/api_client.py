"""The UI talks to the backend only through this client."""
from __future__ import annotations

import httpx

from app.utils.config import get_config


class ApiError(RuntimeError):
    pass


class ApiClient:
    def __init__(self, http: httpx.Client | None = None):
        config = get_config()
        headers = {"X-API-Token": config.jobpilot_api_token} if config.jobpilot_api_token else {}
        # Searches and browser sessions can take a while.
        self.http = http or httpx.Client(base_url=config.api_url, timeout=180, headers=headers)

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self.http.request(method, f"/api{path}", **kwargs)
        except httpx.HTTPError as error:
            raise ApiError("Cannot reach the JobPilot API. Start it with: python run.py") from error
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", "Request failed")
            except ValueError:
                detail = f"Request failed (HTTP {response.status_code})"
            if isinstance(detail, list):  # validation errors
                detail = "; ".join(f"{d['loc'][-1]}: {d['msg']}" for d in detail)
            raise ApiError(str(detail))
        return response

    def get(self, path: str, **params):
        return self._request("GET", path, params={k: v for k, v in params.items() if v not in (None, "")}).json()

    def post(self, path: str, json=None, files=None):
        response = self._request("POST", path, json=json, files=files)
        return response.json() if response.content else None

    def put(self, path: str, json):
        return self._request("PUT", path, json=json).json()

    def patch(self, path: str, json):
        return self._request("PATCH", path, json=json).json()

    def delete(self, path: str) -> None:
        self._request("DELETE", path)

    def download(self, path: str) -> bytes:
        return self._request("GET", path).content
