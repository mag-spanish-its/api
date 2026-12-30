"""The only place that calls an AI model. All calls go through OpenRouter and are saved in llm_calls."""

import asyncio
from time import perf_counter

import structlog
from pydantic import BaseModel
from pydantic_ai import Agent, NativeOutput, capture_run_messages
from pydantic_ai.exceptions import AgentRunError
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelResponse
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.providers.openrouter import OpenRouterProvider
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.llm.config import ModelSettings, load_models
from app.llm.tables import LlmCall

log = structlog.get_logger()


class NoAnswer(Exception):
    """The model could not be reached, was too slow or gave no usable answer."""


async def ask[Answer: BaseModel](
    session: AsyncSession, task: str, instructions: str, prompt: str, answer: type[Answer], *,
    prompt_version: str, learner_id: int | None = None,
) -> tuple[Answer, int]:
    """Ask the model that llm.toml names for this task. Returns its answer and the id of the call in llm_calls.

    Never put a name, email or learner id in the prompt. Raises NoAnswer, so have something else ready.
    """
    if session.in_transaction():
        raise RuntimeError("Commit before asking a model: it can take a minute, and nothing may stay locked that long")
    use = load_models()[task]
    agent = Agent(connect(use.model), output_type=NativeOutput(answer), instructions=instructions, retries=1)

    call = LlmCall(learner_id=learner_id, task=task, prompt_version=prompt_version, model=use.model, error="interrupted")
    started = perf_counter()
    with capture_run_messages() as messages:
        try:
            async with asyncio.timeout(use.seconds):
                result = await agent.run(prompt, model_settings=request_settings(use))
            call.error = None
        except (AgentRunError, TimeoutError) as error:
            call.error = f"{type(error).__name__}: {error}"
            raise NoAnswer(call.error) from error
        finally:
            call.seconds = round(perf_counter() - started, 2)
            await save(session, call, messages)
    return result.output, call.id


def connect(model: str) -> OpenRouterModel:
    if settings.openrouter_api_key is None:
        raise NoAnswer("OPENROUTER_API_KEY is not set")
    return OpenRouterModel(
        model, provider=OpenRouterProvider(api_key=settings.openrouter_api_key.get_secret_value()),
        profile=ModelProfile(supports_json_schema_output=True),  # Pydantic AI does not know this of new models
    )


def request_settings(use: ModelSettings) -> OpenRouterModelSettings:
    request = OpenRouterModelSettings(
        max_tokens=use.max_tokens,
        # Skip companies that ignore something we ask for, such as the form of the answer.
        openrouter_provider={"require_parameters": True},
    )
    if use.temperature is not None:
        request["temperature"] = use.temperature
    if use.thinking:
        request["openrouter_reasoning"] = {"effort": use.thinking}
    if use.fallback:
        request["openrouter_models"] = [use.fallback]
    return request


async def save(session: AsyncSession, call: LlmCall, messages: list[ModelMessage]) -> None:
    responses = [message for message in messages if isinstance(message, ModelResponse)]
    if responses:
        call.answered_by = responses[-1].model_name
        call.provider = (responses[-1].provider_details or {}).get("downstream_provider")
    call.messages = ModelMessagesTypeAdapter.dump_python(messages, mode="json")
    call.input_tokens = sum(response.usage.input_tokens for response in responses)
    call.output_tokens = sum(response.usage.output_tokens for response in responses)
    costs = [response.usage.cost for response in responses]
    call.cost = None if None in costs else sum(costs)
    session.add(call)
    await session.commit()

    details = {"task": call.task, "model": call.answered_by or call.model, "provider": call.provider, "seconds": call.seconds,
               "tokens": call.input_tokens + call.output_tokens, "cost": str(call.cost)}
    if call.error is None:
        log.info("model_answered", **details)
    else:
        log.warning("model_failed", error=call.error.split(":")[0], **details)
