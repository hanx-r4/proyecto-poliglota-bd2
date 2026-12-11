"""Cliente Gemini (Google AI Studio) con backoff exponencial ante límites de cuota gratuita (429)."""

from __future__ import annotations

import json
import random
import re
import time
from typing import Any, Callable, Dict, Optional

from google import genai
from google.genai import types

from core.config import (
    GEMINI_FALLBACK_MODEL,
    GEMINI_MAX_RETRIES,
    GEMINI_MODEL,
    obtener_api_key,
)
from core.sql_utils import limpiar_bloques_codigo

LogFn = Callable[[str], None]


def _es_error_cuota_o_transitorio(error_msg: str) -> bool:
    texto = error_msg.lower()
    indicadores = (
        "429",
        "resource_exhausted",
        "quota",
        "rate limit",
        "too many requests",
        "503",
        "unavailable",
        "overloaded",
        "deadline exceeded",
    )
    return any(ind in texto for ind in indicadores)


def _es_error_autenticacion(error_msg: str) -> bool:
    texto = error_msg.lower()
    return any(
        ind in texto
        for ind in ("api_key_invalid", "invalid api key", "api key not valid", "401", "403", "permission_denied")
    )


def _es_error_modelo_no_disponible(error_msg: str) -> bool:
    texto = error_msg.lower()
    return any(
        ind in texto
        for ind in ("404", "not_found", "no longer available", "not found for api version")
    )


def _es_cuota_diaria_agotada(error_msg: str) -> bool:
    texto = error_msg.lower()
    return any(
        ind in texto
        for ind in (
            "perday",
            "per_day",
            "requestsperday",
            "daily",
            "limit: 0",
        )
    )


def _extraer_espera_sugerida(error_msg: str) -> Optional[float]:
    m = re.search(r"retry\s*(?:in|delay)[^\d]*(\d+(?:\.\d+)?)\s*s", error_msg, re.IGNORECASE)
    if m:
        return min(float(m.group(1)) + 1.0, 65.0)
    return None


class GeminiAgentClient:
    """Envoltorio resiliente sobre `google-genai` optimizado para la capa gratuita de Gemini."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        max_retries: Optional[int] = None,
    ) -> None:
        self.api_key = (api_key or obtener_api_key()).strip()
        if not self.api_key:
            raise RuntimeError(
                "Falta GEMINI_API_KEY en el archivo .env o en las variables de entorno. "
                "Obtén una clave gratuita en https://aistudio.google.com/apikey"
            )
        self.model = model or GEMINI_MODEL
        self.fallback_model = fallback_model if fallback_model is not None else GEMINI_FALLBACK_MODEL
        self.max_retries = max_retries if max_retries is not None else GEMINI_MAX_RETRIES
        self._client = genai.Client(api_key=self.api_key)

    def _invocar(
        self,
        prompt: str,
        json_mode: bool = False,
        log: Optional[LogFn] = None,
    ) -> str:
        modelos = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            modelos.append(self.fallback_model)

        ultimo_error: Optional[Exception] = None
        config = (
            types.GenerateContentConfig(response_mime_type="application/json")
            if json_mode
            else None
        )

        for idx_modelo, modelo_actual in enumerate(modelos):
            if idx_modelo > 0 and log:
                log(
                    f"[Gemini] Cambiando automáticamente al modelo de respaldo '{modelo_actual}' "
                    "tras agotar reintentos por cuota gratuita."
                )

            for intento in range(1, self.max_retries + 1):
                try:
                    kwargs: Dict[str, Any] = {
                        "model": modelo_actual,
                        "contents": prompt,
                    }
                    if config is not None:
                        kwargs["config"] = config
                    resp = self._client.models.generate_content(**kwargs)
                    texto = (resp.text or "").strip()
                    if not texto:
                        raise RuntimeError("Gemini devolvió una respuesta vacía.")
                    return texto
                except Exception as exc:
                    ultimo_error = exc
                    msg = str(exc)

                    if _es_error_autenticacion(msg):
                        raise RuntimeError(
                            "Error de autenticación con Google AI Studio. Verifica tu GEMINI_API_KEY en .env "
                            f"(https://aistudio.google.com/apikey). Detalle: {msg}"
                        ) from exc

                    if _es_error_modelo_no_disponible(msg):
                        if log:
                            log(
                                f"[Gemini 404] El modelo '{modelo_actual}' no está disponible para esta clave. "
                                "Intentando modelo de respaldo..."
                            )
                        break

                    if _es_error_cuota_o_transitorio(msg):
                        hay_fallback = idx_modelo + 1 < len(modelos)
                        if hay_fallback and _es_cuota_diaria_agotada(msg):
                            if log:
                                log(
                                    f"[Gemini 429/Cuota diaria] El modelo '{modelo_actual}' agotó su cuota diaria. "
                                    "Cambiando inmediatamente al modelo de respaldo..."
                                )
                            break
                        espera = _extraer_espera_sugerida(msg)
                        # Si hay modelo de respaldo y Google pide esperar >= 30s tras el 1er intento, cambiar rápido
                        if hay_fallback and intento >= 1 and espera is not None and espera >= 30.0:
                            if log:
                                log(
                                    f"[Gemini 429/Cuota] Modelo '{modelo_actual}' pidió espera larga ({espera:.0f}s). "
                                    "Cambiando al modelo de respaldo sin bloquear el pipeline..."
                                )
                            break
                        if intento < self.max_retries:
                            if espera is None:
                                espera = min(45.0, (2.5 * (2 ** (intento - 1))) + random.uniform(0.5, 2.0))
                            if log:
                                log(
                                    f"[Gemini 429/Cuota] Modelo '{modelo_actual}' limitado temporalmente. "
                                    f"Backoff exponencial: esperando {espera:.1f}s "
                                    f"(reintento {intento}/{self.max_retries})..."
                                )
                            time.sleep(espera)
                            continue
                        # Agotó reintentos para este modelo -> intentar fallback si existe
                        break

                    # Otro tipo de error no recuperable con espera
                    raise

        raise RuntimeError(
            f"No se pudo completar la llamada a Gemini tras los reintentos configurados: {ultimo_error}"
        ) from ultimo_error

    def generar_texto(self, prompt: str, log: Optional[LogFn] = None) -> str:
        """Invoca a Gemini y retorna texto plano."""
        return self._invocar(prompt, json_mode=False, log=log)

    def generar_json(self, prompt: str, log: Optional[LogFn] = None) -> Dict[str, Any]:
        """Invoca a Gemini en modo JSON estricto y valida el parseo de la respuesta."""
        raw = self._invocar(prompt, json_mode=True, log=log)
        limpio = limpiar_bloques_codigo(raw)
        try:
            data = json.loads(limpio)
        except json.JSONDecodeError as exc:
            # Segundo intento buscando el primer objeto JSON balanceado en la respuesta
            m = re.search(r"\{.*\}", limpio, re.DOTALL)
            if not m:
                raise RuntimeError(
                    f"La respuesta de Gemini no es JSON válido: {exc}\nFragmento: {limpio[:300]}"
                ) from exc
            data = json.loads(m.group(0))
        if not isinstance(data, dict):
            raise RuntimeError("Se esperaba un objeto JSON raíz desde Gemini.")
        return data
