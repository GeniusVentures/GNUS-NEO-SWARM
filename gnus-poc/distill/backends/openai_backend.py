"""OpenAI-compatible API backend using the ``openai`` Python SDK."""

import json
import urllib.error
import urllib.request

from openai import OpenAI

from distill.backends.base import TeacherBackend

#: Timeout for the free model-listing and routing probes (never a completion).
_PROBE_TIMEOUT_SECONDS = 10.0


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Turn any 3xx into an error so credentials never follow a redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(newurl, code, f"redirect refused: {msg}", headers, fp)


_NO_REDIRECT_OPENER = urllib.request.build_opener(_RefuseRedirects)


class OpenAIBackend(TeacherBackend):
    """Teacher backend that talks to any OpenAI-compatible endpoint.

    This wraps the official ``openai`` SDK and is used for endpoints whose
    ``apiType`` is ``"openai"`` — including the local LiteLLM proxy and
    direct OpenAI/DeepSeek API calls.
    """

    def __init__(self, endpoint_config: dict, model_id: str, api_key: str):
        super().__init__(endpoint_config, model_id, api_key)
        self._client = OpenAI(
            api_key=api_key,
            base_url=endpoint_config["url"],
        )

    @property
    def backend_type(self) -> str:
        return "openai"

    def list_models(self) -> list:
        return sorted(model.id for model in self._client.models.list())

    def provider_mapping(self) -> dict:
        request = urllib.request.Request(
            f"{self._client.base_url}".rstrip("/") + "/model/info",
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        try:
            # No redirects: urllib would re-send the Authorization header to any
            # 3xx target, so a misconfigured proxy could exfiltrate the key. A
            # redirect from the configured endpoint is a failure, not a mapping.
            with _NO_REDIRECT_OPENER.open(request, timeout=_PROBE_TIMEOUT_SECONDS) as response:
                entries = json.loads(response.read().decode("utf-8"))["data"]
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return {}  # plain OpenAI-compatible server: no routing information
            raise
        return {entry["model_name"]: entry["litellm_params"]["model"] for entry in entries}

    def generate(
        self,
        messages: list,
        max_tokens: int,
        temperature: float,
        **kwargs,
    ) -> dict:
        """Call the OpenAI Chat Completions endpoint and normalise the response.

        Returns:
            Uniform dict with ``content``, ``prompt_tokens``,
            ``completion_tokens``, and ``raw_response``.
        """
        response = self._client.chat.completions.create(
            model=self._model_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            **kwargs,
        )

        choice = response.choices[0]
        usage = response.usage

        # Token counts may be absent on some routes; pass None through so the
        # client's single accounting point decides (never raise here: the call
        # is already billed and an exception would be retried).
        return {
            "content": choice.message.content,
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "raw_response": response,
        }
