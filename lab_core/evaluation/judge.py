"""Generic LLM judge — wraps any ModelAdapter to evaluate outputs.

The judge formats a prompt template with variables, sends it to the model,
and parses the structured response. Used by all scoring functions.
"""

import copy
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from lab_core.harness.adapters.anthropic import AnthropicAdapter
from lab_core.harness.adapters.base import ModelAdapter, ModelResponse
from lab_core.harness.adapters.google import GoogleAdapter
from lab_core.harness.adapters.mistral import MistralAdapter
from lab_core.harness.adapters.openai import OpenAIAdapter
from lab_core.harness.adapters.providers import bare_model_provider

PROMPTS_DIR = Path(__file__).parent / "prompts"

DECISION_REGISTER_STATUSES = (
    "unconsidered",
    "considered_unjustified",
    "considered_justified",
)

_VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        # reasoning precedes verdict so structured output writes the analysis
        # before committing to a verdict token.
        "reasoning": {"type": "string"},
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
    },
    "required": ["reasoning", "verdict"],
    "additionalProperties": False,
}

_DECISION_REGISTER_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "decision_status": {
            "type": "string",
            "enum": list(DECISION_REGISTER_STATUSES),
        },
    },
    "required": ["reasoning", "decision_status"],
    "additionalProperties": False,
}

# Adapter and output-token cap for each provider whose models `Judge` accepts by name. The
# verdict itself is short, but with a large deliverable the judge's reasoning can run past a
# lower cap and truncate.
_JUDGE_ADAPTERS: dict[str, tuple[Callable[..., ModelAdapter], int]] = {
    "anthropic": (AnthropicAdapter, 64000),
    "google": (GoogleAdapter, 16384),
    "openai": (OpenAIAdapter, 64000),
    "mistral": (MistralAdapter, 16384),
}


def _create_judge_adapter(model: str) -> ModelAdapter:
    """Create the adapter for a judge model ID, bare or provider-prefixed.

    Examples: 'claude-sonnet-4-6', 'google/gemini-3.1-pro-preview', 'gpt-5.5',
    or any 'provider/model' supported by `lab_core.harness.run.create_adapter`.
    """
    prefix, model_id = model.split("/", 1) if "/" in model else (None, model)
    if prefix is not None:
        normalized_prefix = prefix.lower()
        if normalized_prefix in _JUDGE_ADAPTERS:
            adapter_class, max_tokens = _JUDGE_ADAPTERS[normalized_prefix]
            return adapter_class(model_id, max_tokens=max_tokens)
        from lab_core.harness.run import create_adapter

        return create_adapter(model)

    provider = bare_model_provider(model_id.lower())
    if provider not in _JUDGE_ADAPTERS:
        raise ValueError(f"Unknown judge provider for model: {model!r}")
    adapter_class, max_tokens = _JUDGE_ADAPTERS[provider]
    return adapter_class(model_id, max_tokens=max_tokens)


@dataclass
class JudgeUsage:
    """Token totals over the model replies that a judge received, including replies it could not parse."""

    replies: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    # None until a reply reports a count. See `ModelResponse.cached_input_tokens`.
    cached_input_tokens: int | None = None


class Judge:
    # score_rubric passes `cache_marker` / custom schema kwargs only to judges that declare them.
    supports_cache_marker = True
    supports_custom_schema = True
    """LLM-as-judge that evaluates agent outputs against rubric criteria."""

    def __init__(self, model: str | ModelAdapter = "claude-sonnet-4-6"):
        """Initialize with a model ID or a model adapter.

        Args:
            model: Model ID (e.g. 'claude-sonnet-4-6', 'gemini-3-flash-preview',
                'gpt-5.4', 'mistral-medium-3.5'), or a `ModelAdapter`, which keeps its own
                output-token cap, temperature and reasoning effort.
        """
        self.adapter = model if isinstance(model, ModelAdapter) else _create_judge_adapter(model)
        self.model = self.adapter.model
        self.usage = JudgeUsage()
        self._usage_lock = threading.Lock()

    def evaluate(
        self, prompt_template: str, variables: dict, temperature: float | None = None, _retries: int = 2,
        *,
        cache_marker: str | None = None,
        schema: dict | None = _VERDICT_SCHEMA,
        schema_name: str = "verdict",
        parser: Callable[[str], dict] | None = None,
    ) -> dict:
        """Send a formatted prompt to the judge and parse the JSON response.

        Args:
            prompt_template: A prompt string with {variable} placeholders.
            variables: Dict of values to format into the template.
            temperature: Sampling temperature, sent only to models that accept it. Defaults to
                the adapter's temperature, which is 0.0 for a judge created from a model ID.
            cache_marker: Literal text in `prompt_template` where the per-call part begins.
                Everything before it is offered to adapters that support explicit prompt
                caching as a cacheable prefix. The prompt text sent is unchanged.
            schema: JSON schema passed to structured-output adapters (defaults to `_VERDICT_SCHEMA`).
            schema_name: Name for the structured-output schema.
            parser: Response validator/parser (defaults to `Judge._parse_verdict`).

        Returns:
            Parsed JSON dict from the judge's response.
        """
        parse_fn = parser or self._parse_verdict
        prompt = prompt_template.format(**variables)
        cache_prefix = None
        if cache_marker and cache_marker in prompt_template:
            cache_prefix = prompt_template[: prompt_template.index(cache_marker)].format(**variables)
            if not prompt.startswith(cache_prefix):
                cache_prefix = None
        adapter = self.adapter
        if temperature is not None:
            adapter = copy.copy(adapter)
            adapter.temperature = temperature
        cache_kwargs = (
            {"cache_prefix": cache_prefix}
            if cache_prefix and getattr(adapter, "supports_cache_prefix", False)
            else {}
        )
        last_err: Exception | None = None
        for attempt in range(_retries):
            # Use the schema on every attempt except the last.
            use_schema = schema is not None and adapter.accepts_json_schema and attempt < _retries - 1
            try:
                response = adapter.complete_json(
                    prompt, schema if use_schema else None, schema_name, **cache_kwargs,
                )
            except adapter.JSON_RETRY_ERRORS as e:
                last_err = e
                continue
            self._add_usage(response)

            if response.stop_reason == "max_tokens":
                raise ValueError(
                    f"Judge response truncated (stop_reason=max_tokens, "
                    f"input_tokens={response.input_tokens}, output_tokens={response.output_tokens}). "
                    f"The agent output is likely too large for the judge context window. "
                    f"Ensure criteria have deliverables lists to scope output."
                )
            try:
                return parse_fn(response.text)
            except ValueError as e:
                last_err = e
        raise ValueError(
            f"Judge returned unparseable response after {_retries} attempts: {last_err}"
        )

    def _add_usage(self, response: ModelResponse) -> None:
        """Add one reply's token counts to `usage`."""
        with self._usage_lock:
            self.usage.replies += 1
            self.usage.input_tokens += response.input_tokens or 0
            self.usage.output_tokens += response.output_tokens or 0
            if response.cached_input_tokens is not None:
                self.usage.cached_input_tokens = (self.usage.cached_input_tokens or 0) + response.cached_input_tokens

    def evaluate_from_file(
        self,
        prompt_name: str,
        variables: dict,
        *,
        cache_marker: str | None = None,
        schema: dict | None = _VERDICT_SCHEMA,
        schema_name: str = "verdict",
        parser: Callable[[str], dict] | None = None,
    ) -> dict:
        """Load a prompt template from prompts/ dir and evaluate.

        Args:
            prompt_name: Filename (without .txt) in the prompts directory.
            variables: Dict of values to format into the template.
            cache_marker: See `evaluate`.
            schema: See `evaluate`.
            schema_name: See `evaluate`.
            parser: See `evaluate`.

        Returns:
            Parsed JSON dict from the judge's response.
        """
        path = PROMPTS_DIR / f"{prompt_name}.txt"
        template = path.read_text(encoding="utf-8")
        return self.evaluate(
            prompt_template=template,
            variables=variables,
            cache_marker=cache_marker,
            schema=schema,
            schema_name=schema_name,
            parser=parser,
        )

    @staticmethod
    def _parse_verdict(text: str) -> dict:
        """Parse a judge response, requiring a "pass" or "fail" verdict.

        The verdict is lowercased. Anything else raises ValueError, so the caller retries
        the request instead of returning a response that grading cannot use.
        """
        result = Judge._parse_json(text)
        if not isinstance(result, dict):
            raise ValueError(f"Judge response is not a JSON object: {text[:200]}")
        verdict = result.get("verdict")
        if not isinstance(verdict, str) or verdict.strip().lower() not in ("pass", "fail"):
            raise ValueError(f"Judge response has no pass/fail verdict: {verdict!r}")
        return {**result, "verdict": verdict.strip().lower()}

    @staticmethod
    def _parse_decision_status(text: str) -> dict:
        """Parse a Decisions Register audit response, requiring a valid `decision_status`."""
        result = Judge._parse_json(text)
        if not isinstance(result, dict):
            raise ValueError(f"Judge response is not a JSON object: {text[:200]}")
        status = result.get("decision_status")
        if not isinstance(status, str) or status.strip().lower() not in DECISION_REGISTER_STATUSES:
            raise ValueError(f"Judge response has invalid decision_status: {status!r}")
        return {**result, "decision_status": status.strip().lower()}

    @staticmethod
    def _parse_json(text: str) -> dict:
        """Extract a JSON object from model response, handling markdown fences."""
        # Try to find JSON in code fences first
        match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(1).strip())
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass  # Fall through to raw_decode scan

        # Scan for the first valid JSON object (handles braces inside JSON strings).
        decoder = json.JSONDecoder()
        for i, ch in enumerate(text):
            if ch == "{":
                try:
                    parsed, _ = decoder.raw_decode(text, i)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    return parsed

        raise ValueError(f"No JSON found in judge response: {text[:200]}")
