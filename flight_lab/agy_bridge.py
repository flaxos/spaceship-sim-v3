"""Opt-in lazy-imported Google Antigravity SDK bridge (never owns simulation ticks)."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import inspect
import json
import math
import os
from types import SimpleNamespace
import urllib.parse

from .nl_bridge import HttpJsonTranslator, VALID_NL_LOOPBACK_HOSTS, _extract_json_array

VALID_AGY_BACKENDS = ("gemini", "local_openai", "litert")
AI_STUDIO_KEY_URL = "https://aistudio.google.com/app/api-keys"
INSTALL_HINT = (
    "Install optional SDK via `pip install google-antigravity`; "
    f"set GEMINI_API_KEY from {AI_STUDIO_KEY_URL} for hosted Gemini "
    "or use --nl-backend local_openai with a local Ollama/LM Studio server."
)


def import_antigravity_sdk():
    """Lazy-import google-antigravity only when live SDK execution is requested."""
    try:
        import google.antigravity as agy
        from google.antigravity import types
        from google.antigravity.hooks import policy
    except ImportError as err:
        raise RuntimeError(f"google-antigravity SDK is not installed. {INSTALL_HINT}") from err
    return SimpleNamespace(
        Agent=agy.Agent,
        LocalAgentConfig=agy.LocalAgentConfig,
        LocalOpenAIAgentConfig=agy.LocalOpenAIAgentConfig,
        LiteRTAgentConfig=agy.LiteRTAgentConfig,
        types=types,
        policy=policy,
    )


def build_action_plan_schema(pydantic_mod=None):
    """Build a strict Pydantic structured-output schema for proposed bridge actions."""
    if pydantic_mod is None:
        try:
            import pydantic as pydantic_mod
        except ImportError as err:
            raise RuntimeError(f"pydantic is required for Antigravity SDK structured output. {INSTALL_HINT}") from err

    class BridgeActionItem(pydantic_mod.BaseModel):
        kind: str
        action: str | None = None
        params: dict = pydantic_mod.Field(default_factory=dict)
        summary: str = ""

    class BridgeActionPlan(pydantic_mod.BaseModel):
        actions: list[BridgeActionItem]

    return BridgeActionPlan


def validate_local_openai_url(url, *, allow_remote=False):
    """Enforce loopback safety on OpenAI-compatible local model server URLs."""
    parsed = urllib.parse.urlparse(str(url))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("invalid_nl_bridge_endpoint")
    if not allow_remote and parsed.hostname.lower() not in VALID_NL_LOOPBACK_HOSTS:
        raise ValueError("unsafe_nl_bridge_remote_endpoint")
    return str(url)


def build_antigravity_config(
    *,
    backend="gemini",
    model=None,
    base_url=None,
    litert_model_path=None,
    api_key=None,
    vertex=False,
    project=None,
    location=None,
    allow_remote=False,
    system_instructions=None,
    tools=None,
    allowed_tool_names=None,
    response_schema=None,
    max_model_calls=2,
    max_tool_calls=0,
    max_total_tokens=8000,
    sdk_module=None,
):
    """Build a locked-down Antigravity SDK config (deny-all baseline + bounded budget)."""
    backend_key = str(backend).lower()
    if backend_key not in VALID_AGY_BACKENDS:
        raise ValueError(f"invalid_antigravity_backend:{backend}")

    sdk = sdk_module if sdk_module is not None else import_antigravity_sdk()
    sdk_types = sdk.types
    sdk_policy = sdk.policy

    policies = [sdk_policy.deny_all()]
    for name in (allowed_tool_names or ()):
        policies.append(sdk_policy.allow(str(name)))

    capabilities = sdk_types.CapabilitiesConfig(
        agent_behavior=sdk_types.AgentBehavior.AUTONOMOUS,
        enable_subagents=False,
    )
    budget_config = sdk_types.BudgetConfig(
        max_model_calls=int(max_model_calls),
        max_tool_calls=int(max_tool_calls),
        max_total_tokens=int(max_total_tokens),
    )

    common = {
        "capabilities": capabilities,
        "budget_config": budget_config,
        "policies": policies,
    }
    if system_instructions is not None:
        common["system_instructions"] = system_instructions
    if tools is not None:
        common["tools"] = list(tools)
    if response_schema is not None:
        common["response_schema"] = response_schema

    if backend_key == "gemini":
        kwargs = dict(common)
        if model:
            kwargs["model"] = str(model)
        if api_key:
            kwargs["api_key"] = str(api_key)
        if vertex:
            kwargs["vertex"] = True
            if project:
                kwargs["project"] = str(project)
            if location:
                kwargs["location"] = str(location)
        return sdk.LocalAgentConfig(**kwargs)

    if backend_key == "local_openai":
        url = validate_local_openai_url(base_url or "http://127.0.0.1:11434/v1", allow_remote=allow_remote)
        return sdk.LocalOpenAIAgentConfig(
            model=str(model or "gemma4:26b"),
            base_url=url,
            **common,
        ).lightweight()

    if not litert_model_path or not str(litert_model_path).strip():
        raise ValueError("missing_litert_model_path")
    expanded = os.path.abspath(os.path.expanduser(str(litert_model_path).strip()))
    return sdk.LiteRTAgentConfig(model_path=expanded, **common)


class AntigravityTranslator:
    """Opt-in off-tick advisory translator using google-antigravity structured output."""

    advisor_name = "antigravity_sdk"

    def __init__(
        self,
        *,
        backend="gemini",
        model=None,
        endpoint=None,
        litert_model_path=None,
        api_key=None,
        vertex=False,
        project=None,
        location=None,
        timeout_s=8.0,
        allow_remote=False,
        agent_runner=None,
        sdk_module=None,
    ):
        backend_key = str(backend).lower()
        if backend_key not in VALID_AGY_BACKENDS:
            raise ValueError(f"invalid_antigravity_backend:{backend}")
        if not math.isfinite(float(timeout_s)) or float(timeout_s) <= 0.0:
            raise ValueError("invalid_nl_bridge_timeout")
        if backend_key == "local_openai":
            validate_local_openai_url(endpoint or "http://127.0.0.1:11434/v1", allow_remote=allow_remote)
        if backend_key == "litert" and (not litert_model_path or not str(litert_model_path).strip()):
            raise ValueError("missing_litert_model_path")

        self.backend = backend_key
        self.model = str(model) if model else None
        self.endpoint = str(endpoint) if endpoint else None
        self.litert_model_path = str(litert_model_path) if litert_model_path else None
        self.api_key = str(api_key) if api_key else None
        self.vertex = bool(vertex)
        self.project = str(project) if project else None
        self.location = str(location) if location else None
        self.timeout_s = float(timeout_s)
        self.allow_remote = bool(allow_remote)
        self.agent_runner = agent_runner
        self.sdk_module = sdk_module

    def _config_spec(self):
        return {
            "backend": self.backend,
            "model": self.model,
            "endpoint": self.endpoint,
            "litert_model_path": self.litert_model_path,
            "policies": ["deny_all"],
            "enable_subagents": False,
            "budget": {
                "max_model_calls": 2,
                "max_tool_calls": 0,
                "max_total_tokens": 8000,
            },
        }

    async def _translate_async(self, payload):
        if self.agent_runner is not None:
            res = self.agent_runner(payload, self._config_spec())
            if inspect.isawaitable(res):
                res = await res
            return _extract_json_array(res)

        sdk = self.sdk_module if self.sdk_module is not None else import_antigravity_sdk()
        schema = build_action_plan_schema()
        config = build_antigravity_config(
            backend=self.backend,
            model=self.model,
            base_url=self.endpoint,
            litert_model_path=self.litert_model_path,
            api_key=self.api_key,
            vertex=self.vertex,
            project=self.project,
            location=self.location,
            allow_remote=self.allow_remote,
            system_instructions=HttpJsonTranslator.SYSTEM_PROMPT,
            response_schema=schema,
            max_model_calls=2,
            max_tool_calls=0,
            max_total_tokens=8000,
            sdk_module=sdk,
        )
        async with sdk.Agent(config=config) as agent:
            response = await agent.chat(payload)
            data = await response.structured_output()
            if data is None:
                return _extract_json_array(await response.text())
            return _extract_json_array(data)

    def __call__(self, prompt, context):
        payload = json.dumps({"prompt": str(prompt), "context": dict(context or {})}, separators=(",", ":"))

        async def _bounded():
            return await asyncio.wait_for(self._translate_async(payload), timeout=self.timeout_s)

        try:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(_bounded())
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="agy-loop") as pool:
                return pool.submit(lambda: asyncio.run(_bounded())).result(timeout=self.timeout_s + 0.5)
        except TimeoutError as err:
            raise ValueError("nl_bridge_timeout") from err
        except (ValueError, RuntimeError):
            raise
        except Exception as err:
            raise ValueError("nl_bridge_sdk_error") from err
