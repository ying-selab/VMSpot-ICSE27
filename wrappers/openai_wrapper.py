import os
import re

from openai import OpenAI

from config import VLLM_BASE_URL, INFRON_BASE_URL, INFRON_PROVIDER


def openai_message(model_name, system_prompt, user_prompt):
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY not set for OpenAI model")

    if model_name is None:
        model_name = "gpt-5.1"

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    # Combine system and user prompts for GPT-5.1 input
    combined_input = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    response = client.responses.create(
        model=model_name,
        input=combined_input,
        reasoning={"effort": "high"},
    )

    return response


def vllm_message(model_name, system_prompt, user_prompt, think=None):
    """gpt-oss served by vLLM's OpenAI-compatible Responses API (model type 'ollama-vllm')."""
    client = OpenAI(base_url=VLLM_BASE_URL, api_key="EMPTY")

    response = client.responses.create(
        model=model_name or "openai/gpt-oss-120b",
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        reasoning={"effort": think or "high"},
    )

    return response


def gateway_extra_body(web_search=False):
    """Gateway-specific request fields for model type 'infron' (Infron, or OpenRouter via INFRON_BASE_URL)."""
    extra = {}
    if INFRON_PROVIDER:  # OpenRouter provider routing: only this upstream, no fallback
        extra["provider"] = {"only": [INFRON_PROVIDER], "allow_fallbacks": False}
    if web_search:
        if "openrouter.ai" in INFRON_BASE_URL:
            # OpenRouter ignores web_search_options for Gemini; its web plugin with the native engine runs the
            # provider's own search, i.e. Google Search grounding (grounding-api-redirect citations in annotations)
            extra["plugins"] = [{"id": "web", "engine": "native"}]
        else:
            # Infron: Google Search grounding on Vertex AI, grounding_metadata on the message
            extra["web_search_options"] = {}
    return extra


def infron_message(model_name, system_prompt, user_prompt, think=None):
    """Any gateway-hosted model (openai/..., anthropic/..., google/...) via its Responses API (model type 'infron')."""
    if not os.getenv("INFRON_KEY"):
        raise RuntimeError("INFRON_KEY not set for the LLM gateway")

    client = OpenAI(base_url=INFRON_BASE_URL, api_key=os.environ["INFRON_KEY"])

    response = client.responses.create(
        model=model_name,
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        reasoning={"effort": think or "high"},
        text={"format": {"type": "json_object"}},
        extra_body=gateway_extra_body(),
    )

    return response


def infron_web_search_message(model_name, system_prompt, user_prompt, think=None):
    """
    Gateway chat completion with web search. For google/gemini-* models this is Google Search grounding on Vertex AI:
    Infron returns Gemini's grounding_metadata on the message, OpenRouter returns url_citation annotations.
    """
    if not os.getenv("INFRON_KEY"):
        raise RuntimeError("INFRON_KEY not set for the LLM gateway")

    client = OpenAI(base_url=INFRON_BASE_URL, api_key=os.environ["INFRON_KEY"])

    return client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        reasoning_effort=think or "high",
        response_format={"type": "json_object"},
        extra_body=gateway_extra_body(web_search=True),
    )


def infron_output_text(response):
    """JSON answer text of an infron_message / infron_web_search_message response."""
    # Some models ignore the JSON format request: they may write prose first and put the answer in a ```json
    # block, or write prose followed by bare JSON
    text = getattr(response, "output_text", None)  # Responses API; chat completions carry it on the message
    result_text = (text if text is not None else response.choices[0].message.content or "").strip()
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*(?:```|$)", result_text, re.DOTALL)
    bare = list(re.finditer(r'\{\s*"vulnerable_methods"', result_text))
    if fenced:
        return fenced[-1]
    if bare and not result_text.startswith("{"):
        return result_text[bare[-1].start():result_text.rfind("}") + 1]
    return result_text
