from __future__ import annotations

import asyncio
import copy
import logging
from dataclasses import dataclass, field
from time import monotonic
from typing import Any

from fastapi import HTTPException
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import BYPASS_MODEL_ACCESS_CONTROL, REDIS_KEY_PREFIX
from open_webui.models.config import Config
from open_webui.models.models import Models
from open_webui.utils.ai_error_notifications import classify_ai_error
from open_webui.utils.credit.utils import check_credit_by_user_id
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import get_response_error_detail
from open_webui.utils.models import check_model_access, get_all_models
from starlette.responses import Response, StreamingResponse

log = logging.getLogger(__name__)

MAX_NON_SUBSTANTIVE_PROBE_CHUNKS = 64

NON_FALLBACK_CATEGORIES = frozenset(
    {
        'insufficient_credit',
        'content_filtered',
        'payload_too_large',
        'image_too_large',
        'too_many_attachments',
        'unprocessable_request',
        'invalid_request',
        'context_length_exceeded',
        'tool_failed',
    }
)

FALLBACK_CATEGORIES = frozenset(
    {
        'upstream_overloaded',
        'rate_limited',
        'server_failed',
        'timeout',
        'network_error',
        'model_not_found',
        'authentication_failed',
        'response_interrupted',
    }
)

_LOCAL_PERMISSION_MARKERS = (
    'access prohibited',
    'you do not have permission',
    str(ERROR_MESSAGES.ACCESS_PROHIBITED).lower(),
)

_SUBSTANTIVE_RESPONSES_TYPES = frozenset(
    {
        'response.output_text.delta',
        'response.reasoning_summary_text.delta',
        'response.reasoning_text.delta',
        'response.output_item.added',
        'response.output_item.done',
        'response.content_part.added',
        'response.function_call_arguments.delta',
    }
)

_memory_health: dict[str, dict[str, float | int]] = {}
_memory_health_lock = asyncio.Lock()


@dataclass
class FallbackResult:
    response: Any = None
    model_id: str = ''
    model: dict | None = None
    fallback_used: bool = False
    fallback_from: str | None = None
    attempts: list[dict] = field(default_factory=list)
    error_detail: str | None = None
    error_status: int | None = None


def reset_health_state() -> None:
    """Clear in-memory circuit breaker state (intended for unit tests)."""
    _memory_health.clear()


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() == 'true'


def _normalize_model_list(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = value.split(',')
    elif isinstance(value, (list, tuple)):
        raw_items = value
    else:
        return []

    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            continue
        model_id = item.strip()
        if not model_id or model_id.startswith('agent:') or model_id in seen:
            continue
        seen.add(model_id)
        normalized.append(model_id)
    return normalized


async def get_model_fallback_config() -> dict[str, Any]:
    """Load and normalize the global model fallback configuration."""
    values = await Config.get_many(
        'models.fallback.enabled',
        'models.fallback.models',
        'models.fallback.max_attempts',
        'models.fallback.cooldown_seconds',
        'models.fallback.failure_threshold',
    )
    return {
        'enabled': _normalize_bool(values.get('models.fallback.enabled', False)),
        'models': _normalize_model_list(values.get('models.fallback.models', [])),
        'max_attempts': _clamp_int(values.get('models.fallback.max_attempts'), 2, 1, 10),
        'cooldown_seconds': _clamp_int(values.get('models.fallback.cooldown_seconds'), 60, 0, 3600),
        'failure_threshold': _clamp_int(values.get('models.fallback.failure_threshold'), 3, 1, 20),
    }


def is_fallback_eligible_error(
    error_detail: str,
    status_code: int | None = None,
    exc: BaseException | None = None,
) -> tuple[bool, str]:
    """Determine whether an error warrants falling back to another model."""
    if isinstance(exc, asyncio.CancelledError):
        return False, 'cancelled'

    detail_text = str(error_detail or '')
    lowered = detail_text.lower()
    if any(marker in lowered for marker in _LOCAL_PERMISSION_MARKERS):
        return False, 'access_prohibited'

    category, detected_status = classify_ai_error(detail_text, status_code)
    if category in NON_FALLBACK_CATEGORIES:
        return False, category
    if category in FALLBACK_CATEGORIES:
        return True, category
    if category == 'unknown_error':
        if detected_status is None or detected_status >= 500 or detected_status in (408, 429):
            return True, category
        return False, category
    return False, category


def _redis_cooldown_key(model_id: str) -> str:
    return f'{REDIS_KEY_PREFIX}:model_fallback:cooldown:{model_id}'


def _redis_failures_key(model_id: str) -> str:
    return f'{REDIS_KEY_PREFIX}:model_fallback:failures:{model_id}'


def _get_redis(app: Any):
    state = getattr(app, 'state', None)
    return getattr(state, 'redis', None) if state is not None else None


async def is_model_in_cooldown(app: Any, model_id: str, cooldown_seconds: int) -> bool:
    """Return True if the model's short-term circuit breaker is currently open."""
    if cooldown_seconds <= 0 or not model_id:
        return False

    redis = _get_redis(app)
    if redis is not None:
        try:
            return bool(await redis.get(_redis_cooldown_key(model_id)))
        except Exception as exc:
            log.debug('Redis cooldown check failed for %s, falling back to memory: %s', model_id, exc)

    now = monotonic()
    async with _memory_health_lock:
        entry = _memory_health.get(model_id)
        if not entry:
            return False
        cooldown_until = float(entry.get('cooldown_until', 0.0))
        if cooldown_until > now:
            return True
        if cooldown_until > 0:
            entry['cooldown_until'] = 0.0
            if float(entry.get('window_expires', 0.0)) <= now:
                _memory_health.pop(model_id, None)
        return False


async def record_model_failure(
    app: Any,
    model_id: str,
    cooldown_seconds: int,
    failure_threshold: int,
) -> bool:
    """Record a fallback-eligible failure; returns True if cooldown was opened."""
    if cooldown_seconds <= 0 or not model_id:
        return False

    threshold = max(1, int(failure_threshold))
    redis = _get_redis(app)
    if redis is not None:
        try:
            fail_key = _redis_failures_key(model_id)
            count = int(await redis.incr(fail_key))
            if count == 1:
                await redis.expire(fail_key, cooldown_seconds)
            if count >= threshold:
                await redis.set(_redis_cooldown_key(model_id), '1', ex=cooldown_seconds)
                await redis.delete(fail_key)
                log.warning(
                    'Opened fallback cooldown for model %s (%ds after %d failures)',
                    model_id,
                    cooldown_seconds,
                    count,
                )
                return True
            return False
        except Exception as exc:
            log.debug('Redis failure record failed for %s, falling back to memory: %s', model_id, exc)

    now = monotonic()
    async with _memory_health_lock:
        entry = _memory_health.setdefault(model_id, {'failures': 0, 'window_expires': 0.0, 'cooldown_until': 0.0})
        if float(entry.get('window_expires', 0.0)) <= now:
            entry['failures'] = 0
        entry['failures'] = int(entry.get('failures', 0)) + 1
        entry['window_expires'] = now + cooldown_seconds
        if entry['failures'] >= threshold:
            entry['cooldown_until'] = now + cooldown_seconds
            entry['failures'] = 0
            log.warning(
                'Opened fallback cooldown for model %s (%ds after threshold %d)',
                model_id,
                cooldown_seconds,
                threshold,
            )
            return True
        return False


async def record_model_success(app: Any, model_id: str) -> None:
    """Reset failure counter and close any active cooldown for the model."""
    if not model_id:
        return

    redis = _get_redis(app)
    if redis is not None:
        try:
            await redis.delete(_redis_failures_key(model_id), _redis_cooldown_key(model_id))
        except Exception as exc:
            log.debug('Redis success reset failed for %s: %s', model_id, exc)

    async with _memory_health_lock:
        _memory_health.pop(model_id, None)


def _request_has_vision(form_data: dict) -> bool:
    for message in form_data.get('messages') or []:
        if not isinstance(message, dict):
            continue
        if message.get('images'):
            return True
        content = message.get('content')
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get('type') in ('image_url', 'input_image', 'image'):
                    return True
    return False


def _provider_excludes_tools(model: dict) -> bool:
    # Only trust a well-formed, provider-reported parameter list. Unknown support
    # is common, and disabling built-in tools doesn't disable external functions.
    provider = model.get('openai')
    params = provider.get('supported_parameters') if isinstance(provider, dict) else None
    return (
        isinstance(params, list)
        and all(isinstance(name, str) and name.strip() for name in params)
        and not any(name.strip() == 'tools' for name in params)
    )


async def select_fallback_candidates(
    request: Any,
    user: Any,
    primary_model_id: str,
    form_data: dict,
    fallback_config: dict,
) -> tuple[list[dict], list[dict]]:
    """Filter configured fallback models into (healthy, cooling) candidate model dicts."""
    state = getattr(request, 'app', None)
    app_state = getattr(state, 'state', None)
    all_models = getattr(app_state, 'MODELS', None) or {}
    if not all_models:
        try:
            await get_all_models(request, user=user)
            all_models = getattr(app_state, 'MODELS', None) or {}
        except Exception as exc:
            log.debug('Unable to load models for fallback candidate selection: %s', exc)
            all_models = {}

    excluded_base_ids = {primary_model_id}
    try:
        primary_info = await Models.get_model_by_id(primary_model_id)
    except Exception:
        primary_info = None
    if primary_info and getattr(primary_info, 'base_model_id', None):
        excluded_base_ids.add(primary_info.base_model_id)

    needs_vision = _request_has_vision(form_data)
    needs_tools = bool(form_data.get('tools'))
    enforce_access = bool(
        not BYPASS_MODEL_ACCESS_CONTROL
        and user is not None
        and (getattr(user, 'role', None) != 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL)
    )

    healthy: list[dict] = []
    cooling: list[dict] = []
    cooldown_seconds = int(fallback_config.get('cooldown_seconds') or 0)

    for candidate_id in fallback_config.get('models') or []:
        if not candidate_id or candidate_id in excluded_base_ids or candidate_id.startswith('agent:'):
            continue

        candidate = all_models.get(candidate_id)
        if not candidate or candidate.get('owned_by') == 'router' or candidate.get('agent'):
            continue

        try:
            candidate_info = await Models.get_model_by_id(candidate_id)
        except Exception:
            candidate_info = None

        if candidate_info is not None and not candidate_info.is_active:
            continue
        if candidate_info and candidate_info.base_model_id in excluded_base_ids:
            continue

        if needs_tools:
            # Presets inherit their transport from the base model; the registry
            # stores the provider's original metadata only on that base entry.
            base_id = candidate_info.base_model_id if candidate_info else None
            transport = (all_models.get(base_id) if base_id else None) or candidate
            if _provider_excludes_tools(transport):
                continue

        if needs_vision:
            caps = ((candidate.get('info') or {}).get('meta') or {}).get('capabilities') or {}
            if caps.get('vision') is False:
                continue

        if enforce_access:
            try:
                await check_model_access(user, candidate, model_info=candidate_info)
            except Exception as exc:
                log.debug('Skipping fallback candidate %s due to access check: %s', candidate_id, exc)
                continue

        user_id = getattr(user, 'id', None)
        if user_id:
            try:
                check_credit_by_user_id(user_id=user_id, form_data={**form_data, 'model': candidate_id})
            except Exception as exc:
                log.debug('Skipping fallback candidate %s due to credit check: %s', candidate_id, exc)
                continue

        if await is_model_in_cooldown(getattr(request, 'app', None), candidate_id, cooldown_seconds):
            cooling.append(candidate)
        else:
            healthy.append(candidate)

    return healthy, cooling


def _extract_error_detail_and_status(error: Any) -> tuple[str, int | None]:
    if isinstance(error, dict):
        status_code = error.get('status_code') or error.get('status') or error.get('code')
        try:
            parsed_status = int(status_code) if status_code is not None else None
        except (TypeError, ValueError):
            parsed_status = None
        if parsed_status is not None and not (400 <= parsed_status <= 599):
            parsed_status = None
        nested = error.get('error')
        if nested is not None and nested is not error:
            nested_msg, nested_status = _extract_error_detail_and_status(nested)
            return nested_msg, parsed_status or nested_status
        message = error.get('message') or error.get('detail') or str(error)
        return str(message), parsed_status
    return str(error), None


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and value != ''


def _classify_sse_line(line: str) -> tuple[str, str | None, int | None]:
    stripped = line.strip()
    if not stripped or stripped.startswith(':') or stripped.startswith('event:'):
        return 'neutral', None, None

    if not stripped.startswith('data:'):
        try:
            raw_obj = JSONCodec.loads(stripped)
        except Exception:
            return 'neutral', None, None
        if isinstance(raw_obj, dict) and raw_obj.get('error'):
            detail, status_code = _extract_error_detail_and_status(raw_obj['error'])
            return 'error', detail, status_code
        return 'neutral', None, None

    payload = stripped[5:].strip()
    if not payload:
        return 'neutral', None, None
    if payload == '[DONE]':
        return 'done', None, None

    try:
        obj = JSONCodec.loads(payload)
    except Exception:
        return 'neutral', None, None

    if not isinstance(obj, dict):
        return 'neutral', None, None

    if obj.get('error'):
        detail, status_code = _extract_error_detail_and_status(obj['error'])
        return 'error', detail, status_code

    event_type = obj.get('type') or ''
    if event_type == 'error':
        detail, status_code = _extract_error_detail_and_status(obj.get('error') or obj.get('message') or obj)
        return 'error', detail, status_code
    if event_type == 'response.failed':
        err = (obj.get('response') or {}).get('error') or obj.get('error') or obj
        detail, status_code = _extract_error_detail_and_status(err)
        return 'error', detail, status_code

    if obj.get('selected_model_id') and not obj.get('choices') and not obj.get('content') and not obj.get('output'):
        return 'neutral', None, None

    choices = obj.get('choices')
    if isinstance(choices, list):
        usage = obj.get('usage')
        if (
            len(choices) == 0
            and isinstance(usage, dict)
            and (usage.get('cost_detail') or {}).get('is_empty_response') is True
        ):
            return 'done', None, None

        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get('delta')
            if isinstance(delta, dict) and (
                _is_nonempty_str(delta.get('content'))
                or _is_nonempty_str(delta.get('reasoning_content'))
                or _is_nonempty_str(delta.get('reasoning'))
                or bool(delta.get('tool_calls'))
                or bool(delta.get('function_call'))
                or bool(delta.get('audio'))
            ):
                return 'substantive', None, None
            msg = choice.get('message')
            if isinstance(msg, dict) and (
                _is_nonempty_str(msg.get('content'))
                or _is_nonempty_str(msg.get('reasoning_content'))
                or bool(msg.get('tool_calls'))
            ):
                return 'substantive', None, None

    if event_type in _SUBSTANTIVE_RESPONSES_TYPES:
        return 'substantive', None, None
    if event_type == 'response.completed':
        resp_obj = obj.get('response') or {}
        if resp_obj.get('output') or resp_obj.get('status') == 'completed':
            return 'substantive', None, None

    if _is_nonempty_str(obj.get('content')) or obj.get('output') or obj.get('sources'):
        return 'substantive', None, None

    return 'neutral', None, None


def _classify_sse_chunk(raw_chunk: Any) -> tuple[str, str | None, int | None]:
    text = raw_chunk.decode('utf-8', 'replace') if isinstance(raw_chunk, (bytes, bytearray)) else str(raw_chunk)
    for line in text.splitlines():
        result = _classify_sse_line(line)
        if result[0] != 'neutral':
            # The first meaningful event wins, independent of transport chunking.
            return result
    return 'neutral', None, None


async def _close_async_iterator(iterator: Any) -> None:
    aclose = getattr(iterator, 'aclose', None)
    if callable(aclose):
        try:
            await aclose()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


def _copy_streaming_headers(response: StreamingResponse) -> dict[str, str]:
    return {k: v for k, v in response.headers.items() if k.lower() != 'content-length'}


async def probe_streaming_response(
    response: StreamingResponse,
) -> tuple[StreamingResponse | None, str | None, int | None]:
    """Peek at the start of an SSE stream before committing to it.

    Returns (rebuilt_streaming_response, None, None) once substantive output starts
    (or after MAX_NON_SUBSTANTIVE_PROBE_CHUNKS neutral chunks), or closes the stream
    and returns (None, error_detail, status_code) if an early error / empty EOF occurs.
    """
    content_type = (response.headers.get('content-type') or response.media_type or '').lower()
    if content_type and not any(ct in content_type for ct in ('text/event-stream', 'application/x-ndjson')):
        return response, None, None

    iterator = response.body_iterator.__aiter__()
    buffered: list[Any] = []
    neutral_chunks = 0

    try:
        while True:
            try:
                chunk = await iterator.__anext__()
            except StopAsyncIteration:
                await _close_async_iterator(iterator)
                return None, 'Provider returned an empty stream before any output', None

            kind, detail, status_code = _classify_sse_chunk(chunk)
            if kind == 'error':
                await _close_async_iterator(iterator)
                return None, detail or 'Provider returned a stream error', status_code
            if kind == 'done':
                await _close_async_iterator(iterator)
                return None, 'Provider returned an empty stream before any output', None

            buffered.append(chunk)
            if kind == 'substantive':
                break

            neutral_chunks += 1
            if neutral_chunks >= MAX_NON_SUBSTANTIVE_PROBE_CHUNKS:
                break
    except asyncio.CancelledError:
        await _close_async_iterator(iterator)
        raise
    except Exception as exc:
        await _close_async_iterator(iterator)
        return None, str(exc) or exc.__class__.__name__, getattr(exc, 'status_code', None)

    async def replay_iterator():
        try:
            for item in buffered:
                yield item
            async for item in iterator:
                yield item
        finally:
            await _close_async_iterator(iterator)

    return (
        StreamingResponse(
            replay_iterator(),
            status_code=response.status_code,
            headers=_copy_streaming_headers(response),
            media_type=response.media_type,
            background=response.background,
        ),
        None,
        None,
    )


def _is_selected_model_frame(raw_chunk: Any) -> bool:
    text = raw_chunk.decode('utf-8', 'replace') if isinstance(raw_chunk, (bytes, bytearray)) else str(raw_chunk)
    stripped = text.strip()
    if not stripped.startswith('data:'):
        return False
    payload = stripped[5:].strip()
    if not payload or payload == '[DONE]':
        return False
    try:
        obj = JSONCodec.loads(payload)
    except Exception:
        return False
    return (
        isinstance(obj, dict)
        and bool(obj.get('selected_model_id'))
        and not obj.get('choices')
        and not obj.get('content')
        and not obj.get('output')
        and not obj.get('error')
    )


def _wrap_fallback_response(response: Any, fallback_model_id: str) -> Any:
    if isinstance(response, StreamingResponse):
        original_iterator = response.body_iterator

        async def wrapped_stream():
            yield f'data: {JSONCodec.dumps({"selected_model_id": fallback_model_id, "strategy": "fallback"})}\n\n'
            iterator = original_iterator.__aiter__()
            try:
                async for chunk in iterator:
                    if _is_selected_model_frame(chunk):
                        continue
                    yield chunk
            finally:
                await _close_async_iterator(iterator)

        return StreamingResponse(
            wrapped_stream(),
            status_code=response.status_code,
            headers=_copy_streaming_headers(response),
            media_type=response.media_type,
            background=response.background,
        )

    if isinstance(response, dict):
        return {**response, 'selected_model_id': fallback_model_id, 'strategy': 'fallback'}

    return response


def _prepare_attempt_form_data(
    base_form_data: dict,
    candidate_model_id: str,
    candidate_model: dict | None,
    is_fallback: bool,
) -> dict:
    # Middleware puts live async MCP sessions and tool handles in metadata.
    # Preserve these request-scoped resources; isolate ordinary mutable payloads.
    metadata = base_form_data.get('metadata')
    memo = (
        {id(metadata[k]): metadata[k] for k in ('mcp_clients', 'tools') if k in metadata}
        if isinstance(metadata, dict)
        else {}
    )
    attempt = copy.deepcopy(base_form_data, memo)
    attempt['model'] = candidate_model_id

    if is_fallback:
        attempt_metadata = attempt.get('metadata')
        if isinstance(attempt_metadata, dict):
            attempt_metadata.pop('selected_model_id', None)
            attempt_metadata.pop('strategy', None)

        if (candidate_model or {}).get('owned_by') != 'ollama':
            attempt.pop('options', None)

        caps = ((candidate_model or {}).get('info') or {}).get('meta') or {}
        capabilities = caps.get('capabilities') or {}
        if attempt.get('stream'):
            if capabilities.get('usage') is False:
                attempt.pop('stream_options', None)
            elif capabilities.get('usage'):
                attempt['stream_options'] = {**(attempt.get('stream_options') or {}), 'include_usage': True}

    return attempt


def _model_display_name(model: dict | None, model_id: str) -> str:
    if isinstance(model, dict) and model.get('name'):
        return str(model['name'])
    return model_id


async def _emit_status(event_emitter: Any, data: dict) -> None:
    if not event_emitter:
        return
    try:
        await event_emitter({'type': 'status', 'data': data})
    except asyncio.CancelledError:
        raise
    except Exception:
        log.debug('Failed to emit model fallback status event', exc_info=True)


async def execute_chat_completion_with_fallback(
    request: Any,
    form_data: dict,
    user: Any,
    *,
    completion_handler: Any,
    model: dict | None = None,
    metadata: dict | None = None,
    event_emitter: Any = None,
    bypass_filter: bool = False,
    bypass_system_prompt: bool = False,
) -> FallbackResult:
    """Execute chat completion with transparent fallback to configured global models."""
    primary_model_id = form_data['model']
    app = getattr(request, 'app', None)
    all_models = getattr(getattr(app, 'state', None), 'MODELS', None) or {}
    primary_model = all_models.get(primary_model_id) or model

    fallback_config = await get_model_fallback_config()
    if not fallback_config['enabled'] or not fallback_config['models']:
        response = await completion_handler(
            request,
            form_data,
            user,
            bypass_filter=bypass_filter,
            bypass_system_prompt=bypass_system_prompt,
        )
        return FallbackResult(response=response, model_id=primary_model_id, model=primary_model)

    base_form_data = form_data
    healthy_candidates, cooling_candidates = await select_fallback_candidates(
        request,
        user,
        primary_model_id,
        base_form_data,
        fallback_config,
    )
    fallback_candidates = (healthy_candidates + cooling_candidates)[: fallback_config['max_attempts']]

    if not fallback_candidates:
        response = await completion_handler(
            request,
            form_data,
            user,
            bypass_filter=bypass_filter,
            bypass_system_prompt=bypass_system_prompt,
        )
        return FallbackResult(response=response, model_id=primary_model_id, model=primary_model)

    primary_in_cooldown = bool(healthy_candidates) and await is_model_in_cooldown(
        app,
        primary_model_id,
        fallback_config['cooldown_seconds'],
    )

    attempts: list[dict] = []
    attempt_plan: list[tuple[str, dict | None, bool]] = []
    if primary_in_cooldown:
        attempts.append({'model_id': primary_model_id, 'status': 'skipped_cooldown'})
        log.info('Skipping primary model %s due to active fallback cooldown', primary_model_id)
    else:
        attempt_plan.append((primary_model_id, primary_model, False))

    for candidate in fallback_candidates:
        attempt_plan.append((candidate['id'], candidate, True))

    req_state = getattr(request, 'state', None)
    state_metadata = getattr(req_state, 'metadata', None) if req_state is not None else None
    has_orig_selected = isinstance(state_metadata, dict) and 'selected_model_id' in state_metadata
    has_orig_strategy = isinstance(state_metadata, dict) and 'strategy' in state_metadata
    orig_state_selected = state_metadata.get('selected_model_id') if has_orig_selected else None
    orig_state_strategy = state_metadata.get('strategy') if has_orig_strategy else None

    emitted_switching_status = False
    primary_error_detail: str | None = None
    primary_error_status: int | None = None
    last_error_status: int | None = None

    primary_label = _model_display_name(primary_model, primary_model_id)

    try:
        for candidate_id, candidate_model, is_fallback in attempt_plan:
            last_error_response = None
            candidate_label = _model_display_name(candidate_model, candidate_id)
            if is_fallback:
                await _emit_status(
                    event_emitter,
                    {
                        'action': 'model_fallback',
                        'from_model': primary_label,
                        'to_model': candidate_label,
                        'description': f'当前模型暂不可用，正在自动切换至备用模型 {candidate_label}…',
                        'done': False,
                    },
                )
                emitted_switching_status = True
                if isinstance(state_metadata, dict):
                    state_metadata.pop('selected_model_id', None)
                    state_metadata.pop('strategy', None)

            attempt_form_data = _prepare_attempt_form_data(
                base_form_data,
                candidate_id,
                candidate_model,
                is_fallback=is_fallback,
            )

            resp = None
            err_detail: str | None = None
            err_status: int | None = None
            err_exc: Exception | None = None

            try:
                resp = await completion_handler(
                    request,
                    attempt_form_data,
                    user,
                    bypass_filter=bypass_filter,
                    bypass_system_prompt=True if is_fallback else bypass_system_prompt,
                )
            except asyncio.CancelledError:
                raise
            except HTTPException as exc:
                err_exc = exc
                err_detail = str(exc.detail or exc)
                err_status = exc.status_code
            except Exception as exc:
                err_exc = exc
                err_detail = str(exc) or exc.__class__.__name__
                err_status = getattr(exc, 'status_code', None)

            if err_detail is None:
                if isinstance(resp, Response) and not isinstance(resp, StreamingResponse) and resp.status_code >= 400:
                    err_detail = get_response_error_detail(resp)
                    err_status = resp.status_code
                    last_error_response = resp
                elif isinstance(resp, dict) and resp.get('error'):
                    err_detail, err_status = _extract_error_detail_and_status(resp.get('error'))
                    last_error_response = resp
                elif isinstance(resp, StreamingResponse):
                    probed_resp, stream_err, stream_status = await probe_streaming_response(resp)
                    if stream_err is not None:
                        err_detail = stream_err
                        err_status = stream_status
                    else:
                        resp = probed_resp

            if err_detail is None:
                await record_model_success(app, candidate_id)
                attempts.append({'model_id': candidate_id, 'status': 'succeeded'})
                if is_fallback:
                    log.warning(
                        'Model fallback succeeded: primary=%s -> fallback=%s (attempts=%d)',
                        primary_model_id,
                        candidate_id,
                        len(attempts),
                    )
                    await _emit_status(
                        event_emitter,
                        {
                            'action': 'model_fallback',
                            'from_model': primary_label,
                            'to_model': candidate_label,
                            'description': f'原模型 {primary_label} 暂不可用，已自动切换至 {candidate_label} 回答',
                            'done': True,
                        },
                    )
                    resp = _wrap_fallback_response(resp, candidate_id)
                return FallbackResult(
                    response=resp,
                    model_id=candidate_id,
                    model=candidate_model,
                    fallback_used=is_fallback,
                    fallback_from=primary_model_id if is_fallback else None,
                    attempts=attempts,
                )

            eligible, category = is_fallback_eligible_error(err_detail, err_status, err_exc)
            attempts.append(
                {
                    'model_id': candidate_id,
                    'error': err_detail,
                    'status_code': err_status,
                    'category': category,
                    'eligible': eligible,
                }
            )
            last_error_status = err_status
            if primary_error_detail is None:
                primary_error_detail = err_detail
                primary_error_status = err_status

            if eligible:
                await record_model_failure(
                    app,
                    candidate_id,
                    fallback_config['cooldown_seconds'],
                    fallback_config['failure_threshold'],
                )

            if not eligible:
                if emitted_switching_status:
                    await _emit_status(
                        event_emitter, {'action': 'model_fallback', 'description': '', 'done': True, 'hidden': True}
                    )
                if isinstance(state_metadata, dict):
                    if has_orig_selected:
                        state_metadata['selected_model_id'] = orig_state_selected
                    if has_orig_strategy:
                        state_metadata['strategy'] = orig_state_strategy
                if err_exc is not None:
                    raise err_exc
                return FallbackResult(
                    response=last_error_response,
                    model_id=candidate_id,
                    model=candidate_model,
                    attempts=attempts,
                    error_detail=err_detail,
                    error_status=err_status,
                )

            log.warning(
                'Model attempt failed (%s, category=%s, status=%s), continuing fallback chain: %s',
                candidate_id,
                category,
                err_status,
                err_detail,
            )

        if emitted_switching_status:
            await _emit_status(
                event_emitter,
                {
                    'action': 'model_fallback',
                    'description': '',
                    'done': True,
                    'hidden': True,
                },
            )

        if isinstance(state_metadata, dict):
            if has_orig_selected:
                state_metadata['selected_model_id'] = orig_state_selected
            if has_orig_strategy:
                state_metadata['strategy'] = orig_state_strategy

        failed_fallbacks = [
            f'{item["model_id"]}: {item["error"]}'
            for item in attempts
            if item.get('model_id') != primary_model_id and item.get('error')
        ]
        if primary_error_detail is None:
            combined_detail = (
                f'Primary model {primary_model_id} in cooldown and fallback models failed: '
                f'{", ".join(failed_fallbacks)}'
                if failed_fallbacks
                else f'Primary model {primary_model_id} is temporarily unavailable'
            )
        elif failed_fallbacks:
            combined_detail = f'{primary_error_detail} (fallback attempts failed: {", ".join(failed_fallbacks)})'
        else:
            combined_detail = primary_error_detail

        return FallbackResult(
            response=None,
            model_id=primary_model_id,
            model=primary_model,
            attempts=attempts,
            error_detail=combined_detail,
            error_status=primary_error_status or last_error_status,
        )
    except asyncio.CancelledError:
        if isinstance(state_metadata, dict):
            if has_orig_selected:
                state_metadata['selected_model_id'] = orig_state_selected
            if has_orig_strategy:
                state_metadata['strategy'] = orig_state_strategy
        raise
