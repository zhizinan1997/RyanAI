import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from open_webui.constants import ERROR_MESSAGES
from open_webui.routers import configs as configs_router
from open_webui.utils import model_fallback
from open_webui.utils.ai_error_notifications import classify_ai_error
from pydantic import ValidationError
from starlette.responses import JSONResponse, StreamingResponse


def _make_request(models: dict | None = None, redis=None, metadata: dict | None = None):
    state = SimpleNamespace(MODELS=models or {}, redis=redis)
    if metadata is not None:
        req_state = SimpleNamespace(metadata=metadata)
    else:
        req_state = SimpleNamespace()
    return SimpleNamespace(app=SimpleNamespace(state=state), state=req_state)


def _make_user(user_id='user-1', role='user'):
    return SimpleNamespace(id=user_id, role=role, name='Test User')


def _model_entry(
    model_id: str,
    name: str | None = None,
    *,
    owned_by: str = 'openai',
    capabilities: dict | None = None,
):
    return {
        'id': model_id,
        'name': name or model_id,
        'owned_by': owned_by,
        'info': {'meta': {'capabilities': capabilities or {}}},
    }


def _model_record(model_id: str, *, base_model_id: str | None = None, is_active: bool = True):
    return SimpleNamespace(id=model_id, base_model_id=base_model_id, is_active=is_active)


async def _collect_streaming_text(response: StreamingResponse) -> list[str]:
    chunks = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode('utf-8', 'replace') if isinstance(chunk, (bytes, bytearray)) else str(chunk))
    return chunks


class ModelFallbackConfigTests(IsolatedAsyncioTestCase):
    def test_form_normalizes_and_rejects_agent_models(self):
        form = configs_router.ModelFallbackConfigForm(
            ENABLE_MODEL_FALLBACK=True,
            MODEL_FALLBACK_LIST=' gpt-a , gpt-b , gpt-a , ',
            MODEL_FALLBACK_MAX_ATTEMPTS=3,
            MODEL_FALLBACK_COOLDOWN_SECONDS=90,
            MODEL_FALLBACK_FAILURE_THRESHOLD=2,
        )
        self.assertTrue(form.ENABLE_MODEL_FALLBACK)
        self.assertEqual(form.MODEL_FALLBACK_LIST, ['gpt-a', 'gpt-b'])

        with self.assertRaises(ValidationError):
            configs_router.ModelFallbackConfigForm(
                ENABLE_MODEL_FALLBACK=True,
                MODEL_FALLBACK_LIST=['agent:local-1'],
            )

    async def test_set_model_fallback_config_rejects_router_models(self):
        request = _make_request(
            models={
                'router-1': _model_entry('router-1', owned_by='router'),
                'gpt-a': _model_entry('gpt-a'),
            }
        )
        form = configs_router.ModelFallbackConfigForm(
            ENABLE_MODEL_FALLBACK=True,
            MODEL_FALLBACK_LIST=['router-1'],
        )
        with patch.object(configs_router.Config, 'get', AsyncMock(return_value=[{'id': 'router-1'}])):
            with self.assertRaises(HTTPException) as ctx:
                await configs_router.set_model_fallback_config(request, form, user=_make_user(role='admin'))
        self.assertEqual(ctx.exception.status_code, 400)


class ModelFallbackClassificationTests(IsolatedAsyncioTestCase):
    def test_retryable_vs_non_retryable_classification(self):
        retryable_cases = [
            ('Rate limit exceeded', 429),
            ('Upstream server unavailable', 503),
            ('Our servers are currently overloaded', None),
            ('Request timed out', None),
            ('Connection error to upstream', None),
            ('Model not found', 404),
            ('Invalid API key', 401),
            ('Unexpected EOF while reading stream', None),
            ('Weird upstream error', 502),
            ('Transient error without code', None),
        ]
        for detail, status in retryable_cases:
            with self.subTest(retryable=detail):
                eligible, _ = model_fallback.is_fallback_eligible_error(detail, status)
                self.assertTrue(eligible)

        non_retryable_cases = [
            ('当前积分不足', 403, None),
            ('Content policy violation', 400, None),
            ('Payload too large', 413, None),
            ('Image too large: resize the image', 400, None),
            ('单次对话最多支持 8 个附件', 400, None),
            ('Maximum context length exceeded', 400, None),
            ('field messages is required', 400, None),
            ('Tool-call limit reached', None, None),
            (str(ERROR_MESSAGES.ACCESS_PROHIBITED), 403, None),
            ('Bad client parameter', 400, None),
            ('Cancelled', None, asyncio.CancelledError()),
        ]
        for detail, status, exc in non_retryable_cases:
            with self.subTest(non_retryable=detail):
                eligible, _ = model_fallback.is_fallback_eligible_error(detail, status, exc)
                self.assertFalse(eligible)


class ModelFallbackExecutionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        model_fallback.reset_health_state()

    def tearDown(self):
        model_fallback.reset_health_state()

    async def test_fast_path_when_disabled_does_not_probe_stream(self):
        request = _make_request({'primary': _model_entry('primary')})
        consumed = False

        async def raw_stream():
            nonlocal consumed
            consumed = True
            yield 'data: {"choices": [{"delta": {"content": "hello"}}]}\n\n'

        handler = AsyncMock(return_value=StreamingResponse(raw_stream(), media_type='text/event-stream'))

        with patch.object(
            model_fallback,
            'get_model_fallback_config',
            AsyncMock(
                return_value={
                    'enabled': False,
                    'models': ['backup-1'],
                    'max_attempts': 2,
                    'cooldown_seconds': 60,
                    'failure_threshold': 3,
                }
            ),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True},
                _make_user(),
                completion_handler=handler,
            )

        self.assertFalse(result.fallback_used)
        self.assertFalse(consumed)
        handler.assert_awaited_once()

    async def test_live_tool_sessions_survive_attempt_copy(self):
        client = asyncio.get_running_loop().create_future()
        body = {
            'metadata': {'mcp_clients': {'s': client}, 'selected_model_id': 'primary'},
            'messages': [{'content': 'hi'}],
        }
        attempt = model_fallback._prepare_attempt_form_data(body, 'backup', {}, True)
        self.assertIs(attempt['metadata']['mcp_clients']['s'], client)
        attempt['messages'][0]['content'] = 'changed'
        self.assertEqual(body['messages'][0]['content'], 'hi')
        self.assertEqual(body['metadata']['selected_model_id'], 'primary')

    def test_coalesced_stream_events_preserve_wire_order(self):
        content = 'data: {"choices": [{"delta": {"content": "answer"}}]}'
        error = 'data: {"error": {"message": "stream disconnected"}}'
        self.assertEqual(model_fallback._classify_sse_chunk(content + chr(10) * 2 + error)[0], 'substantive')
        self.assertEqual(model_fallback._classify_sse_chunk(error + chr(10) * 2 + content)[0], 'error')

    async def test_nonretryable_backup_stops_chain(self):
        models = {k: _model_entry(k) for k in ['primary', 'backup-1', 'backup-2']}
        cfg = dict(
            enabled=True, models=['backup-1', 'backup-2'], max_attempts=3, cooldown_seconds=60, failure_threshold=3
        )
        calls = []
        emitter = AsyncMock()

        async def handler(_req, form_data, _user, **_kwargs):
            calls.append(form_data['model'])
            if form_data['model'] == 'primary':
                return JSONResponse({'error': {'message': 'Service unavailable'}}, status_code=503)
            return JSONResponse({'error': {'message': 'Unprocessable entity'}}, status_code=422)

        with (
            patch.object(model_fallback, 'get_model_fallback_config', AsyncMock(return_value=cfg)),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                _make_request(models),
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}]},
                _make_user(),
                completion_handler=handler,
                event_emitter=emitter,
            )
        self.assertEqual(calls, ['primary', 'backup-1'])
        self.assertEqual(result.error_status, 422)
        self.assertEqual(result.response.status_code, 422)
        self.assertTrue(emitter.await_args.args[0]['data']['hidden'])

    async def test_non_streaming_http_503_falls_back_and_emits_status(self):
        models = {
            'primary': _model_entry('primary', 'Primary Model'),
            'backup-1': _model_entry('backup-1', 'Backup One'),
        }
        request = _make_request(models)
        events = []

        async def emitter(event):
            events.append(event)

        calls = []

        async def handler(_req, form_data, _user, **_kwargs):
            calls.append(form_data['model'])
            if form_data['model'] == 'primary':
                return JSONResponse(status_code=503, content={'error': {'message': 'Service unavailable'}})
            return {'id': 'resp-1', 'choices': [{'message': {'content': 'Recovered answer'}}]}

        with (
            patch.object(
                model_fallback,
                'get_model_fallback_config',
                AsyncMock(
                    return_value={
                        'enabled': True,
                        'models': ['backup-1'],
                        'max_attempts': 2,
                        'cooldown_seconds': 60,
                        'failure_threshold': 3,
                    }
                ),
            ),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': False},
                _make_user(),
                completion_handler=handler,
                event_emitter=emitter,
            )

        self.assertEqual(calls, ['primary', 'backup-1'])
        self.assertTrue(result.fallback_used)
        self.assertEqual(result.fallback_from, 'primary')
        self.assertEqual(result.model_id, 'backup-1')
        self.assertIsNone(result.error_detail)
        self.assertEqual(result.response['selected_model_id'], 'backup-1')
        self.assertEqual(result.response['strategy'], 'fallback')
        self.assertEqual(len(events), 2)
        self.assertFalse(events[0]['data']['done'])
        self.assertTrue(events[1]['data']['done'])
        self.assertEqual(events[1]['data']['to_model'], 'Backup One')

    async def test_sse_first_chunk_error_closes_stream_cleanly_and_falls_back(self):
        models = {
            'primary': _model_entry('primary', 'Primary'),
            'backup-1': _model_entry('backup-1', 'Backup 1'),
        }
        request = _make_request(models)
        closed_primary = False
        credit_aborted = False

        async def primary_stream():
            nonlocal closed_primary, credit_aborted
            try:
                yield 'data: {"choices": [{"delta": {"role": "assistant"}}]}\n\n'
                yield 'data: {"error": {"message": "Our servers are currently overloaded"}}\n\n'
                await asyncio.sleep(0)
            except BaseException:
                credit_aborted = True
                raise
            finally:
                closed_primary = True

        async def backup_stream():
            yield 'data: {"choices": [{"delta": {"role": "assistant"}}]}\n\n'
            yield 'data: {"choices": [{"delta": {"content": "Hello"}}]}\n\n'
            yield 'data: {"choices": [{"delta": {"content": " world"}}]}\n\n'
            yield 'data: [DONE]\n\n'

        async def handler(_req, form_data, _user, **_kwargs):
            if form_data['model'] == 'primary':
                return StreamingResponse(primary_stream(), media_type='text/event-stream')
            return StreamingResponse(backup_stream(), media_type='text/event-stream')

        with (
            patch.object(
                model_fallback,
                'get_model_fallback_config',
                AsyncMock(
                    return_value={
                        'enabled': True,
                        'models': ['backup-1'],
                        'max_attempts': 2,
                        'cooldown_seconds': 60,
                        'failure_threshold': 3,
                    }
                ),
            ),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True},
                _make_user(),
                completion_handler=handler,
            )

        self.assertTrue(closed_primary)
        self.assertTrue(credit_aborted)
        self.assertTrue(result.fallback_used)
        self.assertEqual(result.model_id, 'backup-1')
        chunks = await _collect_streaming_text(result.response)
        first_frame = json.loads(chunks[0].removeprefix('data: ').strip())
        self.assertEqual(first_frame, {'selected_model_id': 'backup-1', 'strategy': 'fallback'})
        joined = ''.join(chunks)
        self.assertIn('"content": "Hello"', joined)
        self.assertIn('"content": " world"', joined)

    async def test_empty_stream_and_empty_usage_message_fall_back_before_credit_commit(self):
        models = {
            'primary': _model_entry('primary'),
            'backup-1': _model_entry('backup-1'),
        }
        request = _make_request(models)

        for empty_case in ('eof', 'done', 'empty_usage'):
            with self.subTest(empty_case=empty_case):
                charged = False

                async def primary_stream():
                    nonlocal charged
                    try:
                        if empty_case == 'done':
                            yield 'data: [DONE]\n\n'
                        elif empty_case == 'empty_usage':
                            yield (
                                'data: '
                                + json.dumps(
                                    {
                                        'choices': [],
                                        'usage': {'cost_detail': {'is_empty_response': True}},
                                    }
                                )
                                + '\n\n'
                            )
                        else:
                            return
                        charged = True
                    except BaseException:
                        # GeneratorExit aborts CreditDeduct.__exit__ before charging
                        raise

                async def backup_stream():
                    yield 'data: {"choices": [{"delta": {"content": "OK"}}]}\n\n'
                    yield 'data: [DONE]\n\n'

                async def handler(_req, form_data, _user, **_kwargs):
                    if form_data['model'] == 'primary':
                        return StreamingResponse(primary_stream(), media_type='text/event-stream')
                    return StreamingResponse(backup_stream(), media_type='text/event-stream')

                with (
                    patch.object(
                        model_fallback,
                        'get_model_fallback_config',
                        AsyncMock(
                            return_value={
                                'enabled': True,
                                'models': ['backup-1'],
                                'max_attempts': 2,
                                'cooldown_seconds': 60,
                                'failure_threshold': 3,
                            }
                        ),
                    ),
                    patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
                    patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
                    patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
                ):
                    result = await model_fallback.execute_chat_completion_with_fallback(
                        request,
                        {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True},
                        _make_user(),
                        completion_handler=handler,
                    )

                self.assertFalse(charged)
                self.assertTrue(result.fallback_used)
                self.assertEqual(result.model_id, 'backup-1')

    async def test_mid_stream_error_after_substantive_content_does_not_fallback(self):
        models = {
            'primary': _model_entry('primary'),
            'backup-1': _model_entry('backup-1'),
        }
        request = _make_request(models)
        calls = []

        async def primary_stream():
            yield 'data: {"choices": [{"delta": {"content": "Partial answer"}}]}\n\n'
            yield 'data: {"error": {"message": "Stream disconnected"}}\n\n'

        async def handler(_req, form_data, _user, **_kwargs):
            calls.append(form_data['model'])
            return StreamingResponse(primary_stream(), media_type='text/event-stream')

        with (
            patch.object(
                model_fallback,
                'get_model_fallback_config',
                AsyncMock(
                    return_value={
                        'enabled': True,
                        'models': ['backup-1'],
                        'max_attempts': 2,
                        'cooldown_seconds': 60,
                        'failure_threshold': 3,
                    }
                ),
            ),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True},
                _make_user(),
                completion_handler=handler,
            )

        self.assertEqual(calls, ['primary'])
        self.assertFalse(result.fallback_used)
        chunks = await _collect_streaming_text(result.response)
        self.assertEqual(len(chunks), 2)
        self.assertIn('Partial answer', chunks[0])
        self.assertIn('Stream disconnected', chunks[1])

    async def test_fallback_filters_only_known_incompatible_provider_tool_requests(
        self,
    ):
        models = {
            'no-tools': {
                **_model_entry('no-tools'),
                'openai': {'supported_parameters': ['temperature']},
            },
            'preset': _model_entry('preset'),
            'unknown': _model_entry('unknown', capabilities={'builtin_tools': False}),
            'malformed': {
                **_model_entry('malformed'),
                'openai': {'supported_parameters': [None]},
            },
            'compatible': {
                **_model_entry('compatible'),
                'openai': {'supported_parameters': ['tools']},
            },
        }
        config = {'models': list(models), 'cooldown_seconds': 0}
        records = {'preset': _model_record('preset', base_model_id='no-tools')}
        with patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(side_effect=records.get)):
            for payload, expected in [
                (
                    {'tools': [{'type': 'function'}]},
                    ['unknown', 'malformed', 'compatible'],
                ),
                ({'tools': []}, list(models)),
                (
                    {
                        'metadata': {
                            'tools': {'resolved': {}},
                            'params': {'function_calling': 'legacy'},
                        }
                    },
                    list(models),
                ),
            ]:
                with self.subTest(payload=payload):
                    healthy, cooling = await model_fallback.select_fallback_candidates(
                        _make_request(models), None, 'primary', payload, config
                    )
                    self.assertEqual([entry['id'] for entry in healthy], expected)
                    self.assertEqual(cooling, [])

    async def test_candidate_filtering_and_max_attempts(self):
        models = {
            'custom-primary': _model_entry('custom-primary'),
            'shared-base': _model_entry('shared-base'),
            'sibling-preset': _model_entry('sibling-preset'),
            'inactive-model': _model_entry('inactive-model'),
            'no-vision': _model_entry('no-vision', capabilities={'vision': False}),
            'no-access': _model_entry('no-access'),
            'no-credit': _model_entry('no-credit'),
            'router-x': _model_entry('router-x', owned_by='router'),
            'good-1': _model_entry('good-1', capabilities={'vision': True}),
            'good-2': _model_entry('good-2', capabilities={'vision': True}),
            'good-3': _model_entry('good-3', capabilities={'vision': True}),
        }
        request = _make_request(models)
        records = {
            'custom-primary': _model_record('custom-primary', base_model_id='shared-base'),
            'shared-base': _model_record('shared-base'),
            'sibling-preset': _model_record('sibling-preset', base_model_id='shared-base'),
            'inactive-model': _model_record('inactive-model', is_active=False),
            'no-vision': _model_record('no-vision'),
            'no-access': _model_record('no-access'),
            'no-credit': _model_record('no-credit'),
            'good-1': _model_record('good-1'),
            'good-2': _model_record('good-2'),
            'good-3': _model_record('good-3'),
        }

        async def get_model_by_id(mid):
            return records.get(mid)

        async def check_access(_user, candidate, **_kwargs):
            if candidate['id'] == 'no-access':
                raise Exception('Model not found')

        def check_credit(*, user_id, form_data):
            if form_data['model'] == 'no-credit':
                raise HTTPException(status_code=403, detail='您的积分不足')

        config = {
            'enabled': True,
            'models': [
                'custom-primary',
                'shared-base',
                'sibling-preset',
                'inactive-model',
                'no-vision',
                'no-access',
                'no-credit',
                'router-x',
                'agent:bot',
                'good-1',
                'good-2',
                'good-3',
            ],
            'max_attempts': 2,
            'cooldown_seconds': 60,
            'failure_threshold': 3,
        }
        vision_payload = {
            'model': 'custom-primary',
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {'type': 'text', 'text': 'describe'},
                        {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,abc'}},
                    ],
                }
            ],
        }

        with (
            patch.object(model_fallback.Models, 'get_model_by_id', side_effect=get_model_by_id),
            patch.object(model_fallback, 'check_model_access', side_effect=check_access),
            patch.object(model_fallback, 'check_credit_by_user_id', side_effect=check_credit),
        ):
            healthy, cooling = await model_fallback.select_fallback_candidates(
                request,
                _make_user(),
                'custom-primary',
                vision_payload,
                config,
            )

        self.assertEqual([m['id'] for m in healthy], ['good-1', 'good-2', 'good-3'])
        self.assertEqual(cooling, [])

        calls = []

        async def handler(_req, form_data, _user, **_kwargs):
            calls.append(form_data['model'])
            if form_data['model'] == 'good-2':
                return {'choices': [{'message': {'content': 'Done'}}]}
            return JSONResponse(status_code=503, content={'error': {'message': 'unavailable'}})

        with (
            patch.object(model_fallback, 'get_model_fallback_config', AsyncMock(return_value=config)),
            patch.object(model_fallback.Models, 'get_model_by_id', side_effect=get_model_by_id),
            patch.object(model_fallback, 'check_model_access', side_effect=check_access),
            patch.object(model_fallback, 'check_credit_by_user_id', side_effect=check_credit),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                vision_payload,
                _make_user(),
                completion_handler=handler,
            )

        self.assertEqual(calls, ['custom-primary', 'good-1', 'good-2'])
        self.assertTrue(result.fallback_used)
        self.assertEqual(result.model_id, 'good-2')

    async def test_circuit_breaker_skips_cooling_primary_and_recovers_on_success(self):
        models = {
            'primary': _model_entry('primary'),
            'backup-1': _model_entry('backup-1'),
        }
        request = _make_request(models)
        config = {
            'enabled': True,
            'models': ['backup-1'],
            'max_attempts': 2,
            'cooldown_seconds': 120,
            'failure_threshold': 2,
        }
        calls = []

        async def handler(_req, form_data, _user, **_kwargs):
            calls.append(form_data['model'])
            if form_data['model'] == 'primary':
                return JSONResponse(status_code=503, content={'error': {'message': 'down'}})
            return {'choices': [{'message': {'content': 'backup ok'}}]}

        with (
            patch.object(model_fallback, 'get_model_fallback_config', AsyncMock(return_value=config)),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            # Two failures open cooldown on primary
            await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': '1'}]},
                _make_user(),
                completion_handler=handler,
            )
            await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': '2'}]},
                _make_user(),
                completion_handler=handler,
            )

            calls.clear()
            # Third request skips primary completely
            third = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': '3'}]},
                _make_user(),
                completion_handler=handler,
            )
            self.assertEqual(calls, ['backup-1'])
            self.assertEqual(third.attempts[0]['status'], 'skipped_cooldown')
            self.assertTrue(third.fallback_used)

            # Recovery clears cooldown
            await model_fallback.record_model_success(request.app, 'primary')
            self.assertFalse(await model_fallback.is_model_in_cooldown(request.app, 'primary', 120))

    async def test_all_attempts_fail_hides_status_and_preserves_root_cause(self):
        models = {
            'primary': _model_entry('primary'),
            'backup-1': _model_entry('backup-1'),
        }
        request = _make_request(models)
        events = []

        async def emitter(event):
            events.append(event)

        async def handler(_req, form_data, _user, **_kwargs):
            if form_data['model'] == 'primary':
                return JSONResponse(status_code=429, content={'error': {'message': 'Rate limit exceeded'}})
            return JSONResponse(status_code=503, content={'error': {'message': 'Backup down'}})

        with (
            patch.object(
                model_fallback,
                'get_model_fallback_config',
                AsyncMock(
                    return_value={
                        'enabled': True,
                        'models': ['backup-1'],
                        'max_attempts': 2,
                        'cooldown_seconds': 60,
                        'failure_threshold': 3,
                    }
                ),
            ),
            patch.object(model_fallback.Models, 'get_model_by_id', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_model_access', AsyncMock(return_value=None)),
            patch.object(model_fallback, 'check_credit_by_user_id', return_value=None),
        ):
            result = await model_fallback.execute_chat_completion_with_fallback(
                request,
                {'model': 'primary', 'messages': [{'role': 'user', 'content': 'hi'}]},
                _make_user(),
                completion_handler=handler,
                event_emitter=emitter,
            )

        self.assertFalse(result.fallback_used)
        self.assertIsNotNone(result.error_detail)
        self.assertIsNone(result.response)  # The API must not return the last backup's 503 instead.
        self.assertEqual(result.error_status, 429)
        self.assertIn('Rate limit exceeded', result.error_detail)
        self.assertIn('backup-1: Backup down', result.error_detail)
        category, _ = classify_ai_error(result.error_detail, result.error_status)
        self.assertEqual(category, 'rate_limited')
        self.assertTrue(events[-1]['data']['done'])
        self.assertTrue(events[-1]['data']['hidden'])
