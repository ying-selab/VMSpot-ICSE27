import os
import uuid
from google import genai
from google.genai import types

from wrappers import openai_wrapper
from wrappers.ollama_wrapper import ollama_message
from wrappers.claude_wrapper import claude_message_with_tracing

def generate_content_with_llm(system_prompt: str, user_prompt: str, model_type: str = "gemini", model_name: str = None, commit_url: str = None):
    if model_type.lower() == "gemini":
        if not os.getenv("GOOGLE_API_KEY"):
            raise RuntimeError("GOOGLE_API_KEY not set for Gemini model")

        if model_name is None:
            model_name = "gemini-3-pro-preview"

        client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            system_instruction=system_prompt,
        )

        resp = client.models.generate_content(
            model=model_name,
            contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
            config=config
        )

        return resp

    elif model_type.lower() == "ollama":
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]
        return ollama_message(messages, str(uuid.uuid4()), commit_url)

    elif model_type.lower() == "openai":
        return openai_wrapper.openai_message(model_name, system_prompt, user_prompt)

    elif model_type.lower() == "ollama-vllm":
        return openai_wrapper.vllm_message(model_name, system_prompt, user_prompt)

    elif model_type.lower() == "infron":
        return openai_wrapper.infron_message(model_name, system_prompt, user_prompt)

    elif model_type.lower() == "claude":
        if model_name is None:
            model_name = "claude-opus-4-5-20251101"

        # Use the manual tracing wrapper for Claude
        message = claude_message_with_tracing(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_name=model_name,
            session_id=str(uuid.uuid4()),
            commit_url=commit_url,
            max_tokens=16384,
            output_schema={
                "type": "json_schema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "vulnerable_methods": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "rank": {"type": "integer"},
                                    "method": {"type": "string"}
                                },
                                "required": ["rank", "method"],
                                "additionalProperties": False
                            }
                        }
                    },
                    "required": ["vulnerable_methods"],
                    "additionalProperties": False
                }
            }
        )
        return message
    else:
        raise ValueError(f"Unsupported model_type: {model_type}. Use 'gemini', 'ollama', 'claude', 'openai', 'ollama-vllm' or 'infron'.")
