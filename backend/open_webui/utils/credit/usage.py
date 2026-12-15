import asyncio
import json
import logging
import time
from decimal import Decimal
from typing import Iterator, List, Union, Tuple

import tiktoken
from tiktoken import Encoding

from open_webui.config import (
    CREDIT_NO_CHARGE_EMPTY_RESPONSE,
    USAGE_CALCULATE_MODEL_PREFIX_TO_REMOVE,
    USAGE_DEFAULT_ENCODING_MODEL,
)
from open_webui.env import GLOBAL_LOG_LEVEL
from open_webui.models.credits import Credits, InsufficientCreditError, SetCreditFormDetail
from open_webui.models.models import Models
from open_webui.models.users import UserModel
from open_webui.utils.credit.models import (
    MessageContent,
    CompletionUsage,
    ChatCompletion,
    ChatCompletionChunk,
    MessageItem,
)
from open_webui.utils.credit.utils import (
    build_custom_fees,
    calculate_image_token,
    credit_config,
    credit_log_link,
    expected_call_cost,
    is_exempt_task,
)

logger = logging.getLogger(__name__)
logger.setLevel(GLOBAL_LOG_LEVEL)

SSE_FIELD_PREFIXES = ('event:', 'id:', 'retry:')


def _choice_output_text(choice, is_chunk: bool) -> str:
    """Everything a choice generated: answer text, reasoning and tool calls."""
    message = choice.delta if is_chunk else choice.message
    if message is None:
        return ''
    data = message.model_dump()
    parts = [message.content or '']
    for key in ('reasoning_content', 'reasoning'):
        value = data.get(key)
        if isinstance(value, str):
            parts.append(value)
    for call in data.get('tool_calls') or []:
        function = (call or {}).get('function') or {}
        parts.append(str(function.get('name') or ''))
        parts.append(str(function.get('arguments') or ''))
    return ''.join(parts).removeprefix('<think>')


class Calculator:
    """
    Usage Calculator
    """

    def __init__(self) -> None:
        self._encoder = {}

    def get_encoder(
        self,
        model_id: str,
        model_prefix_to_remove: str = '',
        default_model_for_encoding: str = 'gpt-4o',
    ) -> Encoding:
        model_id_ops = model_id.removeprefix(model_prefix_to_remove) if model_prefix_to_remove else model_id
        if model_id_ops in self._encoder:
            return self._encoder[model_id_ops]
        try:
            encoder = tiktoken.encoding_for_model(model_id_ops)
        except KeyError:
            if model_id_ops == default_model_for_encoding:
                encoder = tiktoken.get_encoding('o200k_base')
            else:
                encoder = self.get_encoder(default_model_for_encoding, default_model_for_encoding='gpt-4o')
        self._encoder[model_id_ops] = encoder
        return encoder

    def calculate_usage(
        self,
        cached_usage: CompletionUsage,
        model_id: str,
        messages: List[dict],
        response: Union[ChatCompletion, ChatCompletionChunk],
        model_prefix_to_remove: str = '',
        default_model_for_encoding: str = 'gpt-4o',
    ) -> Tuple[bool, CompletionUsage]:
        try:
            # use provider usage
            if response.usage is not None:
                return True, response.usage

            # init
            usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
            encoder = self.get_encoder(
                model_id=model_id,
                model_prefix_to_remove=model_prefix_to_remove,
                default_model_for_encoding=default_model_for_encoding,
            )

            # prompt tokens
            # only calculate once
            if cached_usage.prompt_tokens:
                usage.prompt_tokens = cached_usage.prompt_tokens
            else:
                for raw_message in messages:
                    if isinstance(raw_message, dict) and not raw_message.get('content'):
                        continue
                    message = MessageItem.model_validate(raw_message)
                    if isinstance(message.content, str):
                        usage.prompt_tokens += len(encoder.encode(message.content or ''))
                    elif isinstance(message.content, list):
                        for item in message.content:
                            item: MessageContent
                            if item.type == 'text':
                                usage.prompt_tokens += len(encoder.encode(item.text or ''))
                            elif item.type == 'image_url':
                                usage.prompt_tokens += calculate_image_token(model_id, item.image_url)

            # completion tokens
            if response.choices:
                text = _choice_output_text(response.choices[0], isinstance(response, ChatCompletionChunk))
                usage.completion_tokens = len(encoder.encode(text))

            # total tokens
            usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
            return False, usage
        except Exception as err:
            logger.exception('[calculate_usage] failed: %s', err)
            raise err


calculator = Calculator()


def credit_stream_error(detail: str, ndjson: bool = False) -> str:
    """An error frame for a stream that is refused before any output was sent."""
    if ndjson:
        return json.dumps({'error': detail}, ensure_ascii=False) + '\n'
    return f'data: {json.dumps({"error": {"message": detail}}, ensure_ascii=False)}\n\ndata: [DONE]\n\n'


def _normalize_ollama(payload: dict) -> dict:
    """Map an Ollama native response or chunk onto the OpenAI shape this module reads."""
    message = payload.get('message') if isinstance(payload.get('message'), dict) else {}
    content = message.get('content')
    if content is None and isinstance(payload.get('response'), str):
        content = payload['response']
    delta = {'content': content or ''}
    if message.get('thinking') or payload.get('thinking'):
        delta['reasoning_content'] = message.get('thinking') or payload.get('thinking')
    if message.get('tool_calls'):
        delta['tool_calls'] = [
            {
                'function': {
                    'name': (call.get('function') or {}).get('name'),
                    'arguments': json.dumps((call.get('function') or {}).get('arguments')),
                }
            }
            for call in message['tool_calls']
            if isinstance(call, dict)
        ]
    normalized = {'choices': [{'message': delta, 'delta': delta}]}
    if 'prompt_eval_count' in payload or 'eval_count' in payload:
        prompt_tokens = int(payload.get('prompt_eval_count') or 0)
        completion_tokens = int(payload.get('eval_count') or 0)
        normalized['usage'] = {
            'prompt_tokens': prompt_tokens,
            'completion_tokens': completion_tokens,
            'total_tokens': prompt_tokens + completion_tokens,
        }
    return normalized


def _is_ollama_payload(payload: dict) -> bool:
    return 'choices' not in payload and (
        'done' in payload or 'eval_count' in payload or 'prompt_eval_count' in payload or 'embeddings' in payload
    )


class CreditDeduct:
    """
    Bill one upstream model call.

    Must be used as a context manager so the call is settled however it ends:

    with CreditDeduct(xxx) as credit_deduct:
        credit_deduct.run(xxx)

    Entering holds the expected price (raising InsufficientCreditError before any
    output is passed on). Leaving keeps the hold when output was produced -
    including when the user stops or disconnects mid-stream - and refunds it for
    errors and, when configured, empty responses.
    """

    def __init__(
        self,
        user: UserModel,
        model_id: str,
        body: dict,
        is_stream: bool,
        is_embedding: bool = False,
    ) -> None:
        self.is_error = False
        self.empty_no_cost = not is_embedding and credit_config(
            'credit.no_charge_empty_response',
            CREDIT_NO_CHARGE_EMPTY_RESPONSE,
        )
        self.remote_id = ''
        self.user = user
        self.model_id = model_id
        self.model = Models.get_model_by_id_sync(self.model_id)
        self.body = body if isinstance(body, dict) else {}
        self.is_stream = is_stream
        self.is_embedding = is_embedding
        self.usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
        metadata = self.body.get('metadata')
        self.is_exempt = is_exempt_task(metadata if isinstance(metadata, dict) else {})
        self.custom_fees = build_custom_fees(self.body)
        self.expected_price, _ = expected_call_cost(self.model, self.body)
        self.call_price = self.expected_price - sum(self.custom_fees.values(), Decimal(0))
        self.is_official_usage = False
        self.has_output = False
        self.reserved = Decimal(0)
        self.log_id = None

    def __enter__(self):
        if self.is_exempt or self.expected_price <= 0:
            return self
        self.log_id = Credits.reserve_credit(
            user_id=self.user.id,
            amount=self.expected_price,
            detail=self._detail(pending=True),
        )
        self.reserved = self.expected_price
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.is_exempt:
            return False
        stopped = exc_type is not None and issubclass(exc_type, (GeneratorExit, asyncio.CancelledError))
        if exc_type is not None and not stopped:
            # The call broke on our side or upstream; the user is not billed for it.
            self.is_error = True
        final = self.total_price
        try:
            Credits.settle_credit(
                user_id=self.user.id,
                log_id=self.log_id,
                reserved=self.reserved,
                final=final,
                detail=self._detail(),
            )
        except Exception as e:
            logger.exception('[credit_deduct] settling failed for user %s: %s', self.user.id, e)
        logger.info(
            '[credit_deduct] user: %s; model: %s; tokens: %d %d; held: %s; cost: %s%s',
            self.user.id,
            self.model_id,
            self.usage.prompt_tokens,
            self.usage.completion_tokens,
            self.reserved,
            final,
            ' (stopped)' if stopped else '',
        )
        return False

    def _detail(self, pending: bool = False) -> SetCreditFormDetail:
        model = {'id': self.model.id, 'name': self.model.name} if self.model else {'id': self.model_id}
        return SetCreditFormDetail(
            kind='usage',
            usage={
                # A pending row shows the held amount until the call is settled.
                'total_price': float(self.expected_price if pending else self.total_price),
                'call_price': float(self.call_price),
                'custom_fee': float(self.custom_price),
                'custom_fee_detail': {k: float(v) for k, v in self.custom_fees.items()},
                'is_calculate': not self.is_official_usage,
                'is_empty_response': self.is_empty_response,
                'empty_no_cost': self.empty_no_cost,
                **self.usage.model_dump(exclude_unset=True, exclude_none=True),
            },
            api_params={'model': model, 'is_stream': self.is_stream, **credit_log_link(self.body.get('metadata'))},
            desc=f'updated by {self.__class__.__name__}',
        )

    @property
    def is_empty_response(self) -> bool:
        return self.usage.completion_tokens <= 0 and not self.has_output

    @property
    def is_free(self) -> bool:
        return self.is_error or (self.is_empty_response and self.empty_no_cost)

    @property
    def request_price(self) -> Decimal:
        return Decimal(0) if self.is_free else self.call_price

    @property
    def custom_price(self) -> Decimal:
        return Decimal(0) if self.is_free else sum(self.custom_fees.values(), Decimal(0))

    @property
    def total_price(self) -> Decimal:
        if self.is_exempt or self.is_free:
            return Decimal(0)
        return self.expected_price

    def add_usage_to_resp(self, response: dict) -> dict:
        if not isinstance(response, dict):
            return response
        response['usage'] = self.usage_with_cost
        return response

    @property
    def usage_with_cost(self) -> dict:
        return {
            'total_cost': float(self.total_price),
            'cost_detail': {
                'prompt_price': 0.0,
                'completion_price': 0.0,
                'request_price': float(self.request_price),
                'feature_price': 0.0,
                'features': [],
                'custom_fee': float(self.custom_price),
                'custom_fee_detail': {k: float(v) for k, v in self.custom_fees.items()},
                'is_calculate': not self.is_official_usage,
                'is_error': self.is_error,
                'is_empty_response': self.is_empty_response,
                'empty_no_cost': self.empty_no_cost,
                'is_exempt': self.is_exempt,
            },
            **self.usage.model_dump(exclude_unset=True, exclude_none=True),
        }

    @property
    def usage_message(self) -> str:
        return 'data: %s\n\n' % json.dumps(
            {
                'id': self.remote_id,
                'created': int(time.time()),
                'model': self.model_id,
                'choices': [],
                'object': ('chat.completion.chunk' if self.is_stream else 'chat.completion'),
                'usage': self.usage_with_cost,
            }
        )

    def run(self, response: Union[dict, bytes, str]) -> None:
        try:
            for payload in self._payloads(response):
                self._run(payload)
        except Exception as e:
            logger.warning('[credit_deduct_failed] unknown error %s', e)

    def _payloads(self, response: Union[dict, bytes, str]) -> Iterator[dict]:
        """Split a raw chunk into JSON payloads, skipping SSE comments and control fields."""
        if isinstance(response, dict):
            yield response
            return
        if isinstance(response, bytes):
            text = response.decode('utf-8', errors='replace')
        elif isinstance(response, str):
            text = response
        else:
            logger.warning('[credit_deduct] response is type of %s', type(response))
            return
        try:
            whole = json.loads(text)
        except json.JSONDecodeError:
            whole = None
        if isinstance(whole, dict):
            yield whole
            return
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(':') or line.startswith(SSE_FIELD_PREFIXES):
                continue
            if line.startswith('data:'):
                line = line[len('data:') :].strip()
            if not line or line.startswith('[DONE]'):
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                yield payload
            else:
                # Plain text from a pipe function is answer text.
                key = 'delta' if self.is_stream else 'message'
                yield {'choices': [{key: {'content': line}}]}

    def _run(self, payload: dict) -> None:
        # check for error
        if payload.get('error'):
            self.is_error = True
            return

        if _is_ollama_payload(payload):
            payload = _normalize_ollama(payload)

        response = (ChatCompletionChunk if self.is_stream else ChatCompletion).model_validate(payload)
        self.remote_id = getattr(response, 'id', '') or self.remote_id
        if response.choices and _choice_output_text(response.choices[0], self.is_stream):
            self.has_output = True

        messages = self.body.get('messages') or []

        # calculate
        is_official_usage, usage = calculator.calculate_usage(
            cached_usage=self.usage,
            model_id=self.model_id,
            messages=messages,
            response=response,
            model_prefix_to_remove=credit_config(
                'credit.calculate.model_prefix_to_remove',
                USAGE_CALCULATE_MODEL_PREFIX_TO_REMOVE,
            ),
            default_model_for_encoding=credit_config(
                'credit.calculate.encoding.default_model',
                USAGE_DEFAULT_ENCODING_MODEL,
            ),
        )

        # use official usage
        if is_official_usage:
            self.is_official_usage = True
            self.usage = usage
            return
        if self.is_official_usage:
            return

        # use calculated usage
        if self.is_stream:
            self.usage.prompt_tokens = usage.prompt_tokens
            self.usage.completion_tokens += usage.completion_tokens
            self.usage.total_tokens = self.usage.prompt_tokens + self.usage.completion_tokens
            return
        self.usage = usage


__all__ = ['CreditDeduct', 'Calculator', 'calculator', 'credit_stream_error', 'InsufficientCreditError']
