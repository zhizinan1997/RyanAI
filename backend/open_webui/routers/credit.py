import datetime
import logging
from collections import defaultdict
from decimal import Decimal
from typing import Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from open_webui.env import GLOBAL_LOG_LEVEL
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.credits import (
    Credits,
    CreditLogSimpleModel,
    CreditLogs,
    format_credit,
)
from open_webui.models.models import ModelForm, Models, ModelPriceForm
from open_webui.models.users import UserModel, Users
from open_webui.utils.auth import get_verified_user, get_admin_user
from open_webui.utils.models import get_all_models

log = logging.getLogger(__name__)
log.setLevel(GLOBAL_LOG_LEVEL)

router = APIRouter()

PAGE_ITEM_COUNT = 30


ADMIN_LOG_KINDS = {'admin_set', 'admin_add'}


def _is_admin_adjustment(log_item: CreditLogSimpleModel) -> bool:
    detail = log_item.detail
    if detail.kind:
        return detail.kind in ADMIN_LOG_KINDS
    # Rows written before kinds existed: an admin change has no usage and names the admin.
    return detail.usage.total_price is None and detail.desc.startswith('updated by ') and 'Credit' not in detail.desc


@router.get('/logs', response_model=list[CreditLogSimpleModel])
async def list_credit_logs(
    page: Optional[int] = None, user: UserModel = Depends(get_verified_user)
) -> list[CreditLogSimpleModel]:
    if page:
        limit = PAGE_ITEM_COUNT
        offset = (page - 1) * limit
        logs = CreditLogs.get_credit_log_by_page(user_ids=[user.id], offset=offset, limit=limit)
    else:
        logs = CreditLogs.get_credit_log_by_page(user_ids=[user.id], offset=0, limit=10)
    for log_item in logs:
        # Users see that an administrator changed the balance, not which one.
        if _is_admin_adjustment(log_item):
            log_item.detail.desc = 'admin'
            log_item.detail.kind = log_item.detail.kind or 'admin_set'
    return logs


class MessageCreditResponse(BaseModel):
    # Charges billed for the message: each model call and each feature use, oldest first.
    logs: list[CreditLogSimpleModel]
    # The user's balance now.
    balance: str


@router.get('/logs/message/{message_id}', response_model=MessageCreditResponse)
async def get_message_credit_logs(message_id: str, user: UserModel = Depends(get_verified_user)):
    logs = CreditLogs.get_logs_by_message(user.id, message_id)
    credit = Credits.init_credit_by_user_id(user.id)
    return MessageCreditResponse(logs=logs, balance=format_credit(credit.credit if credit else 0))


class DeleteLogsForm(BaseModel):
    timestamp: int = Field(gt=0)


class DeleteLogsResponse(BaseModel):
    affect_rows: int


@router.delete('/logs')
async def delete_credit_logs(form_data: DeleteLogsForm, _: UserModel = Depends(get_admin_user)) -> DeleteLogsResponse:
    return DeleteLogsResponse(affect_rows=CreditLogs.delete_log_by_timestamp(form_data.timestamp))


@router.get('/all_logs')
async def get_all_logs(
    query: Optional[str] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    _: UserModel = Depends(get_admin_user),
):
    # init params
    page = page or 1
    limit = limit or PAGE_ITEM_COUNT
    offset = (page - 1) * limit
    # query users
    users = await Users.get_users(filter={'query': query})
    user_map = {user.id: user.name for user in users['users']}
    if query and not user_map:
        return {'total': 0, 'results': []}
    # query db
    user_ids = list(user_map.keys()) if query else None
    results = CreditLogs.get_credit_log_by_page(user_ids=user_ids, offset=offset, limit=limit)
    total = CreditLogs.count_credit_log(user_ids=user_ids)
    # add username to results
    for result in results:
        setattr(result, 'username', user_map.get(result.user_id, ''))
    return {'total': total, 'results': results}


@router.get('/models/price')
async def get_model_price(request: Request, user: UserModel = Depends(get_admin_user)):
    # no info means not saved in db, which cannot be updated
    # preset model is always using base model's price
    return {
        model['id']: model.get('info', {}).get('price') or {}
        for model in await get_all_models(request, user)
        if model.get('info') and not model.get('info', {}).get('base_model_id')
    }


@router.put('/models/price')
async def update_model_price(form_data: dict[str, dict], _: UserModel = Depends(get_admin_user)):
    for model_id, price in form_data.items():
        model = await Models.get_model_by_id(id=model_id)
        if not model:
            continue
        model_data = model.model_dump()
        model_data['price'] = ModelPriceForm.model_validate(price).model_dump() if price else None
        await Models.update_model_by_id(id=model_id, model=ModelForm.model_validate(model_data))
    return f'success update price for {len(form_data)} models'


class StatisticRequest(BaseModel):
    start_time: int
    end_time: int
    query: Optional[str] = None


class MyUsagePeriod(BaseModel):
    start_time: int
    end_time: int
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    conversation_count: int = 0
    credit_used: float = 0


class UserLeaderboardEntry(BaseModel):
    rank: int
    display_name: str
    conversation_count: int = 0
    total_tokens: int = 0
    is_current_user: bool = False


class UserLeaderboardPeriod(BaseModel):
    top: list[UserLeaderboardEntry] = Field(default_factory=list)
    current_user: Optional[UserLeaderboardEntry] = None


class ModelLeaderboardEntry(BaseModel):
    rank: int
    model_name: str
    logo_url: str = '/favicon.png'
    call_count: int = 0


class MyUsageSummaryResponse(BaseModel):
    credit: float = 0
    periods: dict[str, MyUsagePeriod]
    user_leaderboards: dict[str, UserLeaderboardPeriod]
    model_leaderboards: dict[str, list[ModelLeaderboardEntry]]


def _mask_display_name(name: Optional[str]) -> str:
    chars = list((name or '').strip())
    if not chars:
        return '*'
    if len(chars) == 1:
        return '*'
    if len(chars) == 2:
        return f'{chars[0]}*'
    return f'{chars[0]}{"*" * (len(chars) - 2)}{chars[-1]}'


def _model_logo_url(model_id: str) -> str:
    return f'/api/v1/models/model/profile/image?id={quote(model_id, safe="")}'


async def _build_user_leaderboard(
    current_user_id: str,
    usage_by_user: dict[str, dict[str, int]],
) -> UserLeaderboardPeriod:
    user_ids = list(usage_by_user.keys())
    users = await Users.get_users_by_user_ids(user_ids) if user_ids else []
    user_map = {user.id: user for user in users}

    sorted_user_ids = sorted(
        user_ids,
        key=lambda uid: (
            -int(usage_by_user[uid].get('total_tokens') or 0),
            -int(usage_by_user[uid].get('conversation_count') or 0),
            (user_map.get(uid).name if user_map.get(uid) else uid).lower(),
            uid,
        ),
    )

    entries = []
    for rank, user_id in enumerate(sorted_user_ids, start=1):
        usage = usage_by_user[user_id]
        user = user_map.get(user_id)
        entries.append(
            UserLeaderboardEntry(
                rank=rank,
                display_name=_mask_display_name(user.name if user else user_id),
                conversation_count=int(usage.get('conversation_count') or 0),
                total_tokens=int(usage.get('total_tokens') or 0),
                is_current_user=user_id == current_user_id,
            )
        )

    current_user_entry = next((entry for entry in entries if entry.is_current_user), None)
    return UserLeaderboardPeriod(top=entries[:10], current_user=current_user_entry)


async def _build_model_leaderboard(call_counts_by_model: dict[str, int]) -> list[ModelLeaderboardEntry]:
    sorted_model_ids = sorted(
        call_counts_by_model.keys(),
        key=lambda model_id: (-int(call_counts_by_model[model_id] or 0), model_id),
    )[:5]

    models = await Models.get_models_by_ids(sorted_model_ids) if sorted_model_ids else []
    model_map = {model.id: model for model in models}

    entries = []
    for rank, model_id in enumerate(sorted_model_ids, start=1):
        model = model_map.get(model_id)
        entries.append(
            ModelLeaderboardEntry(
                rank=rank,
                model_name=model.name if model else model_id,
                logo_url=_model_logo_url(model_id),
                call_count=int(call_counts_by_model[model_id] or 0),
            )
        )

    return entries


def _get_usage_timezone(timezone: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(timezone or 'Asia/Shanghai')
    except ZoneInfoNotFoundError:
        return ZoneInfo('Asia/Shanghai')


def _to_epoch(dt: datetime.datetime) -> int:
    return int(dt.astimezone(datetime.timezone.utc).timestamp())


def _usage_period_ranges(timezone: Optional[str]) -> dict[str, tuple[int, int]]:
    tz = _get_usage_timezone(timezone)
    now = datetime.datetime.now(tz)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = day_start - datetime.timedelta(days=day_start.weekday())
    month_start = day_start.replace(day=1)

    if month_start.month == 12:
        next_month_start = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month_start = month_start.replace(month=month_start.month + 1)

    ranges = {
        'day': (day_start, day_start + datetime.timedelta(days=1)),
        'week': (week_start, week_start + datetime.timedelta(days=7)),
        'month': (month_start, next_month_start),
    }
    return {key: (_to_epoch(start), _to_epoch(end)) for key, (start, end) in ranges.items()}


def _credit_used_for_period(user_id: str, start_time: int, end_time: int) -> float:
    """Credits spent in a period: model calls and feature uses, net of refunds."""
    credit_used = Decimal('0')
    for log_item in CreditLogs.get_log_by_time(start_time, end_time, [user_id]):
        usage = _usage_from_credit_log_detail(log_item.detail)
        total_price = _decimal_usage_value(usage, 'total_price', 'total_cost')
        if total_price is not None:
            credit_used += total_price
    return float(credit_used)


def _usage_from_credit_log_detail(detail) -> dict:
    if not detail:
        return {}

    if isinstance(detail, dict):
        usage = detail.get('usage') or {}
    else:
        usage = getattr(detail, 'usage', None) or {}

    if hasattr(usage, 'model_dump'):
        return usage.model_dump()
    return usage if isinstance(usage, dict) else {}


def _decimal_usage_value(usage: dict, *keys: str) -> Optional[Decimal]:
    for key in keys:
        value = usage.get(key)
        if value is not None:
            return Decimal(str(value))
    return None


@router.get('/my/usage-summary', response_model=MyUsageSummaryResponse)
async def get_my_usage_summary(user: UserModel = Depends(get_verified_user)):
    credit = Credits.init_credit_by_user_id(user.id)
    periods: dict[str, MyUsagePeriod] = {}
    user_leaderboards: dict[str, UserLeaderboardPeriod] = {}
    model_leaderboards: dict[str, list[ModelLeaderboardEntry]] = {}

    for period_key, (start_time, end_time) in _usage_period_ranges(user.timezone).items():
        # Tokens and conversations come from chat messages, the same source as the
        # leaderboard; credit used comes from the billing log, which covers every charge.
        token_usage = await ChatMessages.get_usage_summary_by_user(user.id, start_time, end_time)

        periods[period_key] = MyUsagePeriod(
            start_time=start_time,
            end_time=end_time,
            input_tokens=token_usage['input_tokens'],
            output_tokens=token_usage['output_tokens'],
            total_tokens=token_usage['total_tokens'],
            conversation_count=token_usage['conversation_count'],
            credit_used=_credit_used_for_period(user.id, start_time, end_time),
        )

        usage_by_user = await ChatMessages.get_usage_leaderboard_by_user(start_time, end_time)
        user_leaderboards[period_key] = await _build_user_leaderboard(user.id, usage_by_user)

        model_call_counts = await ChatMessages.get_model_call_count_leaderboard(start_time, end_time)
        model_leaderboards[period_key] = await _build_model_leaderboard(model_call_counts)

    return MyUsageSummaryResponse(
        credit=float(credit.credit or 0),
        periods=periods,
        user_leaderboards=user_leaderboards,
        model_leaderboards=model_leaderboards,
    )


@router.post('/statistics')
async def get_statistics(form_data: StatisticRequest, _: UserModel = Depends(get_admin_user)):
    # query user id
    user_ids = []
    if form_data.query:
        users = (await Users.get_users(filter={'query': form_data.query}))['users']
        user_map = {user.id: user.name for user in users}
        user_ids = list(user_map.keys())
        if not user_ids:
            return {
                'total_tokens': 0,
                'total_credit': 0,
                'model_cost_pie': [],
                'model_token_pie': [],
                'user_cost_pie': [],
                'user_token_pie': [],
            }
    else:
        users = (await Users.get_users())['users']
        user_map = {user.id: user.name for user in users}

    # load credit data
    logs = CreditLogs.get_log_by_time(form_data.start_time, form_data.end_time, user_ids)

    # build graph data
    total_tokens = 0
    total_credit = 0
    model_cost_pie = defaultdict(int)
    model_token_pie = defaultdict(int)
    user_cost_pie = defaultdict(int)
    user_token_pie = defaultdict(int)
    for log in logs:
        usage = log.detail.usage
        if not usage or usage.total_price is None:
            continue

        model = log.detail.api_params.model
        if not model or not model.id:
            continue

        # Feature charges (web search, images, code) carry a price but no tokens.
        price = usage.total_price or 0
        tokens = usage.total_tokens or ((usage.prompt_tokens or 0) + (usage.completion_tokens or 0))

        total_tokens += tokens
        total_credit += price

        model_key = model.name or model.id
        model_cost_pie[model_key] += price
        model_token_pie[model_key] += tokens

        user_key = f'{log.user_id}:{user_map.get(log.user_id, log.user_id)}'
        user_cost_pie[user_key] += price
        user_token_pie[user_key] += tokens

    # response
    return {
        'total_tokens': total_tokens,
        'total_credit': total_credit,
        'model_cost_pie': [{'name': model, 'value': total} for model, total in model_cost_pie.items()],
        'model_token_pie': [{'name': model, 'value': total} for model, total in model_token_pie.items()],
        'user_cost_pie': [{'name': user.split(':', 1)[1], 'value': total} for user, total in user_cost_pie.items()],
        'user_token_pie': [{'name': user.split(':', 1)[1], 'value': total} for user, total in user_token_pie.items()],
    }
