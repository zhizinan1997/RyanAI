import asyncio
import importlib.util
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import tiktoken


class _InsufficientCreditError(Exception):
    def __init__(self, detail='no credit'):
        super().__init__(detail)
        self.detail = detail
        self.status_code = 403


class _Detail:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _FakeCredits:
    """Records holds and settlements instead of touching a database."""

    def __init__(self, balance=Decimal('10')):
        self.balance = balance
        self.holds = []
        self.settlements = []

    def reserve_credit(self, user_id, amount, detail):
        if self.balance < amount:
            raise _InsufficientCreditError()
        self.balance -= amount
        self.holds.append(amount)
        return f'log-{len(self.holds)}'

    def settle_credit(self, user_id, log_id, reserved, final, detail):
        self.balance += reserved - final
        self.settlements.append((log_id, reserved, final, detail))


def _load_usage_module(price=Decimal('1'), exempt=False):
    credit_dir = Path(__file__).parents[1] / 'open_webui' / 'utils' / 'credit'

    models_spec = importlib.util.spec_from_file_location('open_webui.utils.credit.models', credit_dir / 'models.py')
    models_mod = importlib.util.module_from_spec(models_spec)
    models_spec.loader.exec_module(models_mod)

    config_mod = ModuleType('open_webui.config')
    config_mod.CREDIT_NO_CHARGE_EMPTY_RESPONSE = True
    config_mod.USAGE_CALCULATE_MODEL_PREFIX_TO_REMOVE = ''
    config_mod.USAGE_DEFAULT_ENCODING_MODEL = 'gpt-4o'

    env_mod = ModuleType('open_webui.env')
    env_mod.GLOBAL_LOG_LEVEL = 'INFO'

    fake_credits = _FakeCredits()
    credits_mod = ModuleType('open_webui.models.credits')
    credits_mod.Credits = fake_credits
    credits_mod.InsufficientCreditError = _InsufficientCreditError
    credits_mod.SetCreditFormDetail = _Detail

    models_pkg_mod = ModuleType('open_webui.models.models')
    models_pkg_mod.Models = SimpleNamespace(get_model_by_id_sync=lambda model_id: None)

    users_mod = ModuleType('open_webui.models.users')
    users_mod.UserModel = object

    utils_mod = ModuleType('open_webui.utils.credit.utils')
    utils_mod.build_custom_fees = lambda body: {}
    utils_mod.calculate_image_token = lambda *a, **kw: 0
    utils_mod.credit_config = lambda key, default=None: default
    utils_mod.expected_call_cost = lambda model, body: (price, Decimal(0))
    utils_mod.is_exempt_task = lambda metadata: exempt
    utils_mod.credit_log_link = lambda metadata: {
        key: metadata[key] for key in ('chat_id', 'message_id') if isinstance(metadata, dict) and metadata.get(key)
    }

    stubs = {
        'open_webui.config': config_mod,
        'open_webui.env': env_mod,
        'open_webui.models.credits': credits_mod,
        'open_webui.models.models': models_pkg_mod,
        'open_webui.models.users': users_mod,
        'open_webui.utils.credit.models': models_mod,
        'open_webui.utils.credit.utils': utils_mod,
    }

    usage_spec = importlib.util.spec_from_file_location('_credit_usage_under_test', credit_dir / 'usage.py')
    usage_mod = importlib.util.module_from_spec(usage_spec)
    with patch.dict(sys.modules, stubs):
        usage_spec.loader.exec_module(usage_mod)
    usage_mod.calculator._encoder['gpt-4o'] = tiktoken.get_encoding('o200k_base')
    return usage_mod, models_mod, fake_credits


USER = SimpleNamespace(id='user', name='user')
BODY = {'model': 'gpt-4o', 'messages': [{'role': 'user', 'content': 'hello'}]}


def _deduct(usage_mod, stream=True, body=BODY):
    return usage_mod.CreditDeduct(user=USER, model_id='gpt-4o', body=body, is_stream=stream)


def _chunk(text):
    return f'data: {{"choices": [{{"delta": {{"content": "{text}"}}}}]}}\n\n'


class CreditUsageTests(TestCase):
    def test_calculate_usage_skips_none_and_empty_content_messages(self):
        usage_mod, models_mod, _ = _load_usage_module()
        calc = usage_mod.Calculator()
        calc._encoder['gpt-4o'] = tiktoken.get_encoding('o200k_base')

        messages = [
            {'role': 'user', 'content': 'hello'},
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [{'id': 'call_1', 'type': 'function', 'function': {'name': 't', 'arguments': '{}'}}],
            },
            {'role': 'tool', 'content': ''},
            {'role': 'assistant', 'content': []},
            {'role': 'user', 'content': [{'type': 'text', 'text': 'world'}]},
        ]
        chunk = models_mod.ChatCompletionChunk.model_validate({'choices': [{'delta': {'content': 'ok'}}]})
        cached = models_mod.CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)

        is_official, result = calc.calculate_usage(
            cached_usage=cached,
            model_id='gpt-4o',
            messages=messages,
            response=chunk,
        )

        self.assertFalse(is_official)
        expected_prompt = len(calc._encoder['gpt-4o'].encode('hello')) + len(calc._encoder['gpt-4o'].encode('world'))
        expected_completion = len(calc._encoder['gpt-4o'].encode('ok'))
        self.assertEqual(result.prompt_tokens, expected_prompt)
        self.assertEqual(result.completion_tokens, expected_completion)
        self.assertEqual(result.total_tokens, expected_prompt + expected_completion)

    def test_message_item_accepts_none_content(self):
        _, models_mod, _ = _load_usage_module()
        item = models_mod.MessageItem.model_validate({'role': 'assistant', 'content': None})
        self.assertIsNone(item.content)

    def test_price_is_held_on_entry_and_kept_on_success(self):
        usage_mod, _, credits = _load_usage_module()
        with _deduct(usage_mod) as deduct:
            self.assertEqual(credits.holds, [Decimal('1')])
            deduct.run(_chunk('Hello'))
        ((_, reserved, final, _),) = credits.settlements
        self.assertEqual((reserved, final), (Decimal('1'), Decimal('1')))
        self.assertEqual(credits.balance, Decimal('9'))

    def test_charge_records_the_chat_message_it_was_for(self):
        usage_mod, _, credits = _load_usage_module()
        body = {**BODY, 'metadata': {'chat_id': 'chat-1', 'message_id': 'message-1'}}
        with _deduct(usage_mod, body=body) as deduct:
            deduct.run(_chunk('Hello'))
        detail = credits.settlements[0][3]
        self.assertEqual(detail.api_params['chat_id'], 'chat-1')
        self.assertEqual(detail.api_params['message_id'], 'message-1')

    def test_insufficient_balance_is_refused_before_any_output(self):
        usage_mod, _, credits = _load_usage_module(price=Decimal('11'))
        with self.assertRaises(_InsufficientCreditError):
            with _deduct(usage_mod):
                self.fail('the body must not run without a hold')
        self.assertEqual(credits.settlements, [])

    def test_stopping_after_output_is_still_billed(self):
        usage_mod, _, credits = _load_usage_module()

        async def consume():
            async def stream():
                with _deduct(usage_mod) as deduct:
                    for part in ('Once', ' upon', ' a time'):
                        deduct.run(_chunk(part))
                        yield part

            gen = stream()
            await gen.__anext__()
            await gen.aclose()  # the user pressed stop / disconnected

        asyncio.run(consume())
        ((_, reserved, final, _),) = credits.settlements
        self.assertEqual(final, Decimal('1'))

    def test_cancel_before_any_output_is_refunded(self):
        usage_mod, _, credits = _load_usage_module()
        with self.assertRaises(asyncio.CancelledError):
            with _deduct(usage_mod):
                raise asyncio.CancelledError()
        ((_, reserved, final, _),) = credits.settlements
        self.assertEqual((reserved, final), (Decimal('1'), Decimal('0')))

    def test_failure_is_refunded(self):
        usage_mod, _, credits = _load_usage_module()
        with self.assertRaises(RuntimeError):
            with _deduct(usage_mod) as deduct:
                deduct.run(_chunk('partial'))
                raise RuntimeError('upstream broke')
        self.assertEqual(credits.settlements[0][2], Decimal('0'))
        self.assertEqual(credits.balance, Decimal('10'))

    def test_sse_comments_do_not_count_as_output(self):
        usage_mod, _, credits = _load_usage_module()
        with _deduct(usage_mod) as deduct:
            deduct.run(b': keep-alive\n\n')
            deduct.run(b'event: ping\ndata: [DONE]\n\n')
        self.assertTrue(deduct.is_empty_response)
        self.assertEqual(credits.settlements[0][2], Decimal('0'))

    def test_short_replies_are_not_mistaken_for_empty(self):
        usage_mod, _, credits = _load_usage_module()
        for text in ('hi', 'think'):
            with _deduct(usage_mod, stream=False) as deduct:
                deduct.run({'choices': [{'message': {'content': text}}]})
            self.assertFalse(deduct.is_empty_response, text)
        self.assertEqual([s[2] for s in credits.settlements], [Decimal('1'), Decimal('1')])

    def test_tool_call_only_reply_is_output(self):
        usage_mod, _, _ = _load_usage_module()
        with _deduct(usage_mod) as deduct:
            deduct.run(
                {'choices': [{'delta': {'tool_calls': [{'function': {'name': 'search', 'arguments': '{"q": 1}'}}]}}]}
            )
        self.assertFalse(deduct.is_empty_response)

    def test_ollama_native_replies_are_billed(self):
        usage_mod, _, credits = _load_usage_module()
        with _deduct(usage_mod, stream=False) as deduct:
            deduct.run({'message': {'content': 'An answer'}, 'done': True, 'prompt_eval_count': 20, 'eval_count': 30})
        self.assertEqual((deduct.usage.prompt_tokens, deduct.usage.completion_tokens), (20, 30))
        self.assertEqual(credits.settlements[0][2], Decimal('1'))

    def test_exempt_tasks_are_neither_held_nor_logged(self):
        usage_mod, _, credits = _load_usage_module(exempt=True)
        with _deduct(usage_mod, stream=False) as deduct:
            deduct.run({'choices': [{'message': {'content': 'A title'}}]})
        self.assertEqual((credits.holds, credits.settlements), ([], []))
        self.assertEqual(deduct.usage_with_cost['total_cost'], 0.0)

    def test_encoder_prefix_is_removed_as_a_prefix(self):
        usage_mod, _, _ = _load_usage_module()
        calc = usage_mod.Calculator()
        encoder = calc.get_encoder('openai/gpt-4o', model_prefix_to_remove='openai/')
        self.assertIn('gpt-4o', calc._encoder)
        self.assertIs(encoder, calc._encoder['gpt-4o'])
