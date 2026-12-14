import os
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

import time as _time

import httpx
from src.settings_provider import get_setting_value, get_secret

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

logger = logging.getLogger(__name__)


class OpenRouterClient:
    """
    Minimal async client for OpenRouter (OpenAI-compatible Chat Completions API).
    Requires a model provided via constructor or OPENROUTER_MODEL; no hard-coded defaults.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        # API key
        self.api_key = api_key or get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or ""
        if not self.api_key:
            raise ValueError(
                "Missing OPENROUTER_API_KEY. Set it in DB settings or environment/.env."
            )

        # Model: require explicit value via param or OPENROUTER_MODEL (no hard-coded default)
        raw_model = (model or get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL") or "").strip()
        if not raw_model:
            raise ValueError("Missing model. Provide 'model' or set OPENROUTER_MODEL.")
        self.model = self._normalize_model_id(raw_model)
        logger.info(f"OpenRouter initial model resolved to '{self.model}'")
        
        # Base URL: allow OPENROUTER_API_URL to specify either .../v1 or .../v1/chat/completions
        if base_url:
            resolved_base = base_url
        else:
            env_base = get_setting_value("OPENROUTER_API_URL") or os.getenv("OPENROUTER_API_URL")
            if env_base:
                eb = env_base.rstrip("/")
                if eb.endswith("/chat/completions"):
                    resolved_base = eb
                elif eb.endswith("/v1"):
                    resolved_base = eb + "/chat/completions"
                else:
                    # Assume full path already or append chat/completions as safe default
                    if "/chat/completions" in eb:
                        resolved_base = eb
                    else:
                        resolved_base = eb + "/chat/completions"
            else:
                resolved_base = "https://openrouter.ai/api/v1/chat/completions"
        self.base_url = resolved_base

        # Timeout
        if timeout is not None:
            self.timeout = float(timeout)
        else:
            try:
                self.timeout = float(os.getenv("OPENROUTER_TIMEOUT", "60"))
            except Exception:
                self.timeout = 60.0

        # Optional telemetry headers recommended by OpenRouter
        self.site_url = os.getenv("OPENROUTER_SITE_URL")  # e.g., https://your.site
        self.app_name = os.getenv("OPENROUTER_APP_NAME")  # e.g., Your App Name

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.site_url:
            headers["HTTP-Referer"] = self.site_url
        if self.app_name:
            headers["X-Title"] = self.app_name
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _normalize_model_id(model_id: str) -> str:
        """
        Normalize gemini-flash-1.5 aliases to the canonical OpenRouter slug.
        Other models are not normalized by design.
        """
        mid = (model_id or "").strip()
        mid_lower = mid.lower()
        mapping = {
            # "gemini-flash-1.5": "google/gemini-flash-1.5",
            # "google/gemini-flash-1.5": "google/gemini-flash-1.5",
            # "gemini-flash-1.5-0125": "google/gemini-flash-1.5",
            # "google/gemini-flash-1.5-0125": "google/gemini-flash-1.5",
            # "gemini-flash-1.5": "google/gemini-flash-1.5",
            # "google/gemini-flash-1.5": "google/gemini-flash-1.5",
            # "gemini-flash-1.5": "google/gemini-flash-1.5",
            # "google/gemini-flash-1.5": "google/gemini-flash-1.5",
        }
        normalized = mapping.get(mid_lower, mid)
        if normalized != model_id:
            logger.warning(f"Normalized OpenRouter model '{model_id}' -> '{normalized}'")
        return normalized
        
    def _fallback_candidates(self, model_id: str) -> List[str]:
        """
        Return a prioritized list of alternate model slugs to try when the given one is unsupported.

        Only sources:
          - OPENROUTER_FALLBACK_MODELS (comma-separated), normalized.
        No hard-coded fallbacks are used.
        """
        cands: List[str] = []
        try:
            env_fb = os.getenv("OPENROUTER_FALLBACK_MODELS") or ""
            if env_fb.strip():
                for raw in env_fb.split(","):
                    m = self._normalize_model_id((raw or "").strip())
                    if m:
                        cands.append(m)
        except Exception:
            pass

        # De-duplicate while preserving order
        seen = set()
        unique: List[str] = []
        for m in cands:
            if m and m not in seen:
                seen.add(m)
                unique.append(m)
        return unique

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        response_format: Optional[str] = "json_object",  # "json_object" or None
        extra_headers: Optional[Dict[str, str]] = None,
        extra_params: Optional[Dict[str, Any]] = None,
        caller: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Send a chat completion request. Returns raw JSON response from OpenRouter.
        """
        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }

        # Enable summarized reasoning traces when supported by the underlying model/provider.
        # For Gemini 3 Flash via OpenRouter, this maps to the provider-specific "includeThoughts" capability.
        # Providers that don't support it will ignore the flag.
        body["include_thoughts"] = True
        # Encourage deeper reasoning output (summarized). Providers unaware of this field will ignore it safely.
        body["thinking_level"] = "high"
        if response_format == "json_object":
            # OpenAI-compatible response_format; supported by many models via OpenRouter
            body["response_format"] = {"type": "json_object"}
        if extra_params:
            body.update(extra_params)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                # Prepare safe headers (redact Authorization) and summarize messages
                req_headers = self._headers(extra_headers)
                log_headers = dict(req_headers)
                if "Authorization" in log_headers:
                    log_headers["Authorization"] = "Bearer ****"
                try:
                    msg_summary = [{"role": m.get("role"), "chars": len(m.get("content") or "")} for m in messages]
                except Exception:
                    msg_summary = [{"role": m.get("role")} for m in messages]

                # Log request
                try:
                    logger.info(
                        f"OpenRouter request: url={self.base_url}, model={body.get('model')}, "
                        f"temperature={body.get('temperature')}, response_format={'json_object' if response_format=='json_object' else 'none'}, "
                        f"extra_params_keys={(list(extra_params.keys()) if extra_params else [])}, messages={msg_summary}"
                    )
                except Exception:
                    pass

                _t0 = _time.time()
                resp = await client.post(
                    self.base_url,
                    headers=req_headers,
                    json=body,
                )
                _elapsed_ms = int((_time.time() - _t0) * 1000)
                resp.raise_for_status()
                data = resp.json()
                _caller_module = caller or "openrouter_client"
                track_llm_usage(module=_caller_module, step_label="chat",
                                model=body.get("model", self.model), http_status=resp.status_code,
                                latency_ms=_elapsed_ms, **extract_usage(data))
                # Log primary response details
                try:
                    preview = self.extract_message_content(data)
                    _finish = (data.get("choices", [{}])[0] or {}).get("finish_reason")
                    logger.info(
                        f"OpenRouter response: status={resp.status_code}, model={body.get('model')}, "
                        f"choices={len(data.get('choices', []))}, usage={data.get('usage')}, content_chars={(len(preview) if preview else 0)}, finish_reason={_finish}"
                    )
                    if _finish == "length":
                        logger.warning(
                            f"OpenRouter response truncated (finish_reason=length) | model={body.get('model')} | max_tokens={body.get('max_tokens')} | content_chars={(len(preview) if preview else 0)}"
                        )
                except Exception:
                    pass
                # Record and log the final working model
                try:
                    self.model = body.get("model") or self.model
                    logger.info(f"OpenRouter working model: '{self.model}'")
                except Exception:
                    pass
                return data
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                text = e.response.text or ""
                # Retry on invalid/unknown model slugs
                retryable = status in (400, 404) or ("not a valid model" in text.lower()) or ("no endpoints found" in text.lower())
                if retryable:
                    for alt_model in self._fallback_candidates(self.model):
                        if alt_model == self.model:
                            continue
                        logger.warning(f"OpenRouter {status} for model '{self.model}'. Retrying with '{alt_model}'.")
                        body["model"] = alt_model
                        # update client model for subsequent calls
                        self.model = alt_model
                        try:
                            _t0r = _time.time()
                            resp = await client.post(
                                self.base_url,
                                headers=self._headers(extra_headers),
                                json=body,
                            )
                            _elapsed_r = int((_time.time() - _t0r) * 1000)
                            resp.raise_for_status()
                            data = resp.json()
                            track_llm_usage(module=_caller_module, step_label="chat_retry",
                                            model=alt_model, http_status=resp.status_code,
                                            latency_ms=_elapsed_r, **extract_usage(data))
                            try:
                                preview = self.extract_message_content(data)
                                _finish = (data.get("choices", [{}])[0] or {}).get("finish_reason")
                                logger.info(
                                    f"OpenRouter retry response: status={resp.status_code}, model={alt_model}, "
                                    f"choices={len(data.get('choices', []))}, usage={data.get('usage')}, content_chars={(len(preview) if preview else 0)}, finish_reason={_finish}"
                                )
                                if _finish == "length":
                                    logger.warning(
                                        f"OpenRouter retry response truncated (finish_reason=length) | model={alt_model} | max_tokens={body.get('max_tokens')} | content_chars={(len(preview) if preview else 0)}"
                                    )
                            except Exception:
                                pass
                            # Record and log the final working model
                            try:
                                self.model = body.get("model") or alt_model or self.model
                                logger.info(f"OpenRouter working model: '{self.model}'")
                            except Exception:
                                pass
                            return data
                        except httpx.HTTPStatusError as e2:
                            status2 = e2.response.status_code
                            text2 = e2.response.text or ""
                            logger.warning(f"OpenRouter retry failed for '{alt_model}' with {status2}: {text2}")
                            continue
                logger.error(f"OpenRouter error {status}: {text}")
                raise

    @staticmethod
    def extract_message_content(resp_json: Dict[str, Any]) -> str:
        """
        Extract assistant message content from a Chat Completions response.
        """
        try:
            return (
                resp_json.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                or ""
            )
        except Exception:
            return ""

    async def complete_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        strict: bool = False,
        caller: Optional[str] = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        """
        Ask model for a JSON object response. Returns (parsed_json_or_none, raw_text).
        If strict=True and parsing fails, raises ValueError.
        """
        resp = await self.chat(
            messages,
            temperature=temperature,
            response_format="json_object",
            caller=caller,
            extra_params=extra_params,
        )
        text = self.extract_message_content(resp)
        if not text:
            if strict:
                raise ValueError("Empty response from model")
            return None, ""

        # Clean markdown code blocks and try to extract JSON
        import re

        # Strip common markdown fences
        text = re.sub(r'^```json\s*\n?', '', text, flags=re.MULTILINE)
        text = re.sub(r'\n?```$', '', text, flags=re.MULTILINE)

        # Try direct JSON parse
        try:
            parsed = json.loads(text)
            return parsed, text
        except Exception:
            pass

        # Try to find a JSON array or object in text
        # For arrays: \[[\s\S]*\]
        array_match = re.search(r'\[[\s\S]*\]', text)
        if array_match:
            try:
                parsed = json.loads(array_match.group(0))
                return parsed, text
            except Exception:
                pass

        # For objects: \{[\s\S]*\}
        obj_match = re.search(r'\{[\s\S]*\}', text)
        if obj_match:
            try:
                parsed = json.loads(obj_match.group(0))
                return parsed, text
            except Exception:
                pass

        if strict:
            raise ValueError(f"Model response is not valid JSON: {text[:500]}")
        return None, text
