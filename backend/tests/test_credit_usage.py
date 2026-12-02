import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest import TestCase
from unittest.mock import patch

import tiktoken


def _load_usage_module():
    credit_dir = Path(__file__).parents[1] / 'open_webui' / 'utils' / 'credit'

    models_spec = importlib.util.spec_from_file_location('open_webui.utils.credit.models', credit_dir / 'models.py')
    models_mod = importlib.util.module_from_spec(models_spec)
    models_spec.loader.exec_module(models_mod)

    config_mod = ModuleType('open_webui.config')
    for attr in (
        'CREDIT_NO_CHARGE_EMPTY_RESPONSE',
        'USAGE_CALCULATE_MODEL_PREFIX_TO_REMOVE',
        'USAGE_DEFAULT_ENCODING_MODEL',
        'USAGE_CALCULATE_MINIMUM_COST',
        'USAGE_CUSTOM_PRICE_CONFIG',
    ):
        setattr(config_mod, attr, '')

    env_mod = ModuleType('open_webui.env')
    env_mod.GLOBAL_LOG_LEVEL = 'INFO'

    credits_mod = ModuleType('open_webui.models.credits')
    credits_mod.AddCreditForm = object
    credits_mod.Credits = object
    credits_mod.SetCreditFormDetail = object

    models_pkg_mod = ModuleType('open_webui.models.models')
    models_pkg_mod.Models = object

    users_mod = ModuleType('open_webui.models.users')
    users_mod.UserModel = object

    utils_mod = ModuleType('open_webui.utils.credit.utils')
    utils_mod.get_model_price = lambda *a, **kw: None
    utils_mod.get_feature_price = lambda *a, **kw: None
    utils_mod.calculate_image_token = lambda *a, **kw: 0
    utils_mod.credit_config = lambda key, default=None: default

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
    return usage_mod, models_mod


class CreditUsageTests(TestCase):
    def test_calculate_usage_skips_none_and_empty_content_messages(self):
        usage_mod, models_mod = _load_usage_module()
        calc = usage_mod.Calculator()
        # Avoid network lookup if tiktoken doesn't cache; preload cl100k_base/o200k_base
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
        chunk = models_mod.ChatCompletionChunk.model_validate(
            {'choices': [{'delta': {'content': 'ok'}}]}
        )
        cached = models_mod.CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)

        is_official, result = calc.calculate_usage(
            cached_usage=cached,
            model_id='gpt-4o',
            messages=messages,
            response=chunk,
        )

        self.assertFalse(is_official)
        expected_prompt = len(calc._encoder['gpt-4o'].encode('hello')) + len(
            calc._encoder['gpt-4o'].encode('world')
        )
        expected_completion = len(calc._encoder['gpt-4o'].encode('ok'))
        self.assertEqual(result.prompt_tokens, expected_prompt)
        self.assertEqual(result.completion_tokens, expected_completion)
        self.assertEqual(result.total_tokens, expected_prompt + expected_completion)

    def test_message_item_accepts_none_content(self):
        _, models_mod = _load_usage_module()
        item = models_mod.MessageItem.model_validate({'role': 'assistant', 'content': None})
        self.assertIsNone(item.content)
