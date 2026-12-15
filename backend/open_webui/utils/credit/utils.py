import base64
import hmac
import json
import logging
import math
import secrets
from decimal import Decimal
from io import BytesIO
from typing import Optional, Union, Tuple

from jsonpath_ng import parse as jsonpath_parse
from PIL import Image
from pydantic import BaseModel

from open_webui.config import (
    USAGE_CALCULATE_MINIMUM_COST,
    USAGE_CALCULATE_FEATURE_IMAGE_GEN_PRICE,
    USAGE_CALCULATE_FEATURE_CODE_EXECUTE_PRICE,
    USAGE_CALCULATE_FEATURE_WEB_SEARCH_PRICE,
    USAGE_CALCULATE_FEATURE_TOOL_SERVER_PRICE,
    USAGE_CUSTOM_PRICE_CONFIG,
    CREDIT_NO_CREDIT_MSG,
)
from open_webui.constants import TASKS
from open_webui.models.config import Config
from open_webui.models.credits import (
    AddCreditForm,
    Credits,
    InsufficientCreditError,
    SetCreditFormDetail,
    to_decimal,
)
from open_webui.models.models import Models, ModelModel

log = logging.getLogger(__name__)

# Set by the server on chat requests (main.py). Internal follow-up work of such a
# request (title, tags, follow-ups, search queries, memory, compaction...) is not
# billed to the user. The value is a per-process secret: raw provider routes such as
# /openai/chat/completions take the request body from the client as-is, so a constant
# would let a client mark its own calls as free.
CREDIT_TASK_EXEMPT_KEY = 'credit_task_exempt'
_TASK_EXEMPT_TOKEN = secrets.token_hex(16)


def task_exempt_token() -> str:
    return _TASK_EXEMPT_TOKEN


# Tasks that produce the answer itself are always billed.
BILLED_TASKS = {str(TASKS.MOA_RESPONSE_GENERATION)}

FEATURE_PRICE_KEYS = {
    'image_generation': ('credit.calculate.feature.image_gen_price', USAGE_CALCULATE_FEATURE_IMAGE_GEN_PRICE),
    'code_interpreter': ('credit.calculate.feature.code_execute_price', USAGE_CALCULATE_FEATURE_CODE_EXECUTE_PRICE),
    'web_search': ('credit.calculate.feature.web_search_price', USAGE_CALCULATE_FEATURE_WEB_SEARCH_PRICE),
    'direct_tool_servers': ('credit.calculate.feature.tool_server_price', USAGE_CALCULATE_FEATURE_TOOL_SERVER_PRICE),
}

# Feature and custom prices are configured per 1M uses.
PER_MILLION = Decimal(1_000_000)


def credit_config(key: str, default):
    value = Config.get_sync(key, default)
    return default if value is None else value


def no_credit_message() -> str:
    return credit_config('credit.no_credit_msg', CREDIT_NO_CREDIT_MSG) or CREDIT_NO_CREDIT_MSG


def is_exempt_task(metadata) -> bool:
    """True for internal background tasks of a chat request, which users are not billed for."""
    if not isinstance(metadata, dict):
        return False
    task = metadata.get('task')
    token = metadata.get(CREDIT_TASK_EXEMPT_KEY)
    return (
        bool(task)
        and isinstance(token, str)
        and hmac.compare_digest(token, _TASK_EXEMPT_TOKEN)
        and str(task) not in BILLED_TASKS
    )


def get_model_call_price(model: Optional[ModelModel] = None, _seen: Optional[set] = None) -> Tuple[Decimal, Decimal]:
    """Return (price per successful call, minimum balance required) for a model.

    Models without saved pricing are free. A preset model always uses its base model's price.
    """
    if not model or not isinstance(model, ModelModel):
        return Decimal(0), Decimal(0)
    seen = _seen or set()
    seen.add(model.id)
    if model.base_model_id and model.base_model_id not in seen:
        base_model = Models.get_model_by_id_sync(model.base_model_id)
        if base_model:
            return get_model_call_price(base_model, seen)
    price = model.price or {}
    if isinstance(price, BaseModel):
        price = price.model_dump()
    call_price = to_decimal(price.get('call_price'))
    minimum_credit = to_decimal(price.get('minimum_credit'))
    return max(call_price, Decimal(0)), max(minimum_credit, Decimal(0))


def get_feature_price(features: Union[set, list]) -> Decimal:
    price = Decimal(0)
    for feature in features or ():
        key = FEATURE_PRICE_KEYS.get(feature)
        if key:
            price += max(to_decimal(credit_config(*key)), Decimal(0)) / PER_MILLION
    return price


def build_custom_fees(body: dict) -> dict[str, Decimal]:
    """Fees from the JSONPath rules in the custom price config, in credits, keyed by rule name."""
    fees: dict[str, Decimal] = {}
    if not isinstance(body, dict):
        return fees
    raw = credit_config('credit.calculate.custom_price_config', USAGE_CUSTOM_PRICE_CONFIG)
    if not raw or raw == '[]':
        return fees
    try:
        rules = json.loads(raw) if isinstance(raw, str) else raw
    except Exception as e:
        log.warning('[credit] custom price config is not valid JSON: %s', e)
        return fees
    if not isinstance(rules, list):
        log.warning('[credit] custom price config is not a list')
        return fees

    for rule in rules:
        if not isinstance(rule, dict):
            continue
        try:
            path = rule.get('path')
            cost = to_decimal(rule.get('cost'))
            if not path or cost <= 0:
                continue
            matches = jsonpath_parse(path).find(body)
            if not matches:
                continue
            if rule.get('exists') or any(match.value == rule.get('value') for match in matches):
                name = str(rule.get('name') or path)
                fees[name] = fees.get(name, Decimal(0)) + cost / PER_MILLION
        except Exception as e:
            log.warning('[credit] skipped custom price rule %r: %s', rule, e)
    return fees


def get_custom_price(body: dict) -> Decimal:
    return sum(build_custom_fees(body).values(), Decimal(0))


def expected_call_cost(model: Optional[ModelModel], body: dict) -> Tuple[Decimal, Decimal]:
    """Return (cost of one successful call, minimum balance required) before the call is made.

    Free calls (no model price and no custom fee) cost nothing; the minimum cost per
    request only applies to paid calls.
    """
    call_price, minimum_credit = get_model_call_price(model)
    cost = call_price + get_custom_price(body)
    if cost <= 0:
        return Decimal(0), minimum_credit
    minimum_cost = max(to_decimal(credit_config('credit.calculate.minimum_cost', USAGE_CALCULATE_MINIMUM_COST)), 0)
    return max(cost, minimum_cost), minimum_credit


def _write_no_credit_error(form_data: dict, message: str) -> None:
    metadata = form_data.get('metadata') if isinstance(form_data.get('metadata'), dict) else form_data
    chat_id = metadata.get('chat_id')
    message_id = metadata.get('message_id') or metadata.get('id')
    if chat_id and message_id:
        from open_webui.models.chats import Chats

        Chats.upsert_message_to_chat_by_id_and_message_id(chat_id, message_id, {'error': {'content': message}})


def check_credit_by_user_id(user_id: str, form_data: dict, is_embedding: bool = False) -> None:
    """Refuse a call early when the balance cannot pay for it. The debit itself happens in CreditDeduct."""
    metadata = form_data.get('metadata') if isinstance(form_data.get('metadata'), dict) else {}
    if is_exempt_task(metadata):
        return
    model_id = form_data.get('model') or form_data.get('model_id') or ''
    model = Models.get_model_by_id_sync(model_id) if model_id else None
    cost, minimum_credit = expected_call_cost(model, form_data)
    if cost <= 0:
        return
    credit = Credits.init_credit_by_user_id(user_id=user_id)
    if credit is None or to_decimal(credit.credit) < max(minimum_credit, cost):
        message = no_credit_message()
        _write_no_credit_error(form_data, message)
        raise InsufficientCreditError(message)


def check_feature_credit_by_user_id(user_id: str, feature: str, model_id: str | None = None) -> None:
    """Refuse a feature use (web search, image generation, code execution) the balance cannot pay for."""
    price = get_feature_price({feature})
    if price <= 0:
        return
    credit = Credits.init_credit_by_user_id(user_id=user_id)
    if credit is None or to_decimal(credit.credit) < price:
        raise InsufficientCreditError(no_credit_message())


def credit_log_link(metadata) -> dict:
    """The chat and message a charge belongs to, so a reply can list its own charges."""
    if not isinstance(metadata, dict):
        return {}
    return {key: value for key in ('chat_id', 'message_id') if isinstance(value := metadata.get(key), str) and value}


def charge_feature_by_user_id(
    user_id: str,
    feature: str,
    model_id: str | None = None,
    metadata: dict | None = None,
) -> Decimal:
    """Charge one feature use that already happened and log it.

    The work is done by now, so a concurrent drain may take the balance below zero
    rather than letting the use go unbilled. metadata links the charge to the chat
    message that used the feature.
    """
    amount = get_feature_price({feature})
    if amount <= 0:
        return Decimal(0)

    Credits.add_credit_by_user_id(
        AddCreditForm(
            user_id=user_id,
            amount=-amount,
            detail=SetCreditFormDetail(
                desc=f'feature {feature}',
                kind='feature',
                api_params={
                    'model': {'id': model_id or feature, 'name': model_id or feature},
                    **credit_log_link(metadata),
                },
                usage={
                    'total_price': float(amount),
                    'feature_price': float(amount),
                    'features': [feature],
                    'is_calculate': True,
                },
            ),
        ),
        allow_negative=True,
    )
    return amount


class ImageURL(BaseModel):
    url: str
    detail: str


# Token estimate for a high-detail image whose size is unknown (a 1024x1024 image).
REMOTE_IMAGE_TOKENS = 765


def calculate_image_token(model_id: str, image: ImageURL) -> int:
    """Estimate prompt tokens of an image. Only used when the provider returns no usage."""
    if not image or not image.url:
        return 0

    base_tokens = 85

    if image.detail == 'low':
        return 85

    tile_tokens = 170

    if model_id.find('gpt-4o-mini') != -1:
        tile_tokens = 5667
        base_tokens = 2833

    if model_id.find('gemini') != -1 or model_id.find('claude') != -1:
        return 3 * base_tokens

    # Never fetch remote URLs from user messages just to count tokens.
    if image.url.startswith('http'):
        return REMOTE_IMAGE_TOKENS

    try:
        if ',' in image.url:
            image_data = image.url.split(',', 1)[1]
        else:
            from open_webui.utils.files import get_image_base64_from_url

            image_data = get_image_base64_from_url(image.url) or image.url
        width, height = Image.open(BytesIO(base64.b64decode(image_data.encode('utf-8')))).size
    except Exception:
        return REMOTE_IMAGE_TOKENS

    short_side, other_side = (width, height) if width <= height else (height, width)
    scale = 1.0
    if short_side > 768:
        scale = short_side / 768
        short_side = 768
    other_side = math.ceil(other_side / scale)

    tiles = math.ceil(short_side / 512) * math.ceil(other_side / 512)
    return tiles * tile_tokens + base_tokens


def check_amount(amount: float, amount_control: str) -> bool:
    if not amount_control:
        return True
    checks = amount_control.split(',')
    for check in checks:
        values = check.strip().split('-')
        if len(values) == 2:
            if float(values[0].strip()) <= amount <= float(values[1].strip()):
                return True
        if len(values) == 1:
            if float(values[0].strip()) == amount:
                return True
    return False
