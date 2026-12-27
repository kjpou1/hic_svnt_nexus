"""Ollama's native chat API. Only the translation of requests exists so far."""

from hic_svnt_nexus.core.config import OllamaOptions
from hic_svnt_nexus.harness.inference import InferenceRequest


def _build_payload(
    model: str, request: InferenceRequest, options: OllamaOptions
) -> dict[str, object]:
    """Translate ``request`` into the body of a streaming ``POST /api/chat``.

    Options that are ``None`` are left out, so that the service decides. Zero and
    ``False`` are choices, and are sent.
    """
    generation = request.options
    model_options = {
        "num_predict": generation.max_output_tokens,
        "temperature": generation.temperature,
        "seed": generation.seed,
        "num_ctx": options.num_ctx,
    }
    payload: dict[str, object] = {
        "model": model,
        "messages": [
            {"role": message.role, "content": message.content} for message in request.messages
        ],
        "stream": True,
        "options": {name: value for name, value in model_options.items() if value is not None},
    }
    # Not one of the model options: Ollama expects it at the top level.
    if options.think is not None:
        payload["think"] = options.think
    return payload
