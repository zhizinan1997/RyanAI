import time
import uuid
from decimal import Decimal, InvalidOperation
from typing import List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, BigInteger, Column, Numeric, String

from open_webui.internal.db import Base, get_db

####################
# User Credit DB Schema
####################


class Credit(Base):
    __tablename__ = 'credit'

    id = Column(String, primary_key=True)
    user_id = Column(String, unique=True, nullable=False)
    credit = Column(Numeric(precision=24, scale=12))

    updated_at = Column(BigInteger)
    created_at = Column(BigInteger)


class CreditLog(Base):
    __tablename__ = 'credit_log'

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    # Balance right after this entry was written.
    credit = Column(Numeric(precision=24, scale=12))
    detail = Column(JSON, nullable=True)

    created_at = Column(BigInteger, index=True)
    # Nanosecond write time; orders entries written within the same second.
    seq = Column(BigInteger, index=True)


####################
# Helpers
####################

CREDIT_DISPLAY_QUANTUM = Decimal('0.000001')


def to_decimal(value, default: Decimal = Decimal(0)) -> Decimal:
    """Parse a stored or configured amount without float rounding; bad input gives the default."""
    if value is None or value == '':
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def format_credit(value) -> str:
    """Render a balance as plain text: at most 6 decimals, no trailing zeros, never exponent form."""
    amount = to_decimal(value).quantize(CREDIT_DISPLAY_QUANTUM)
    text = f'{amount.normalize():f}'
    return '0' if text in ('-0', '') else text


####################
# Forms
####################


class CreditModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    user_id: str
    credit: Decimal = Field(default_factory=lambda: Decimal('0'))
    updated_at: int = Field(default_factory=lambda: int(time.time()))
    created_at: int = Field(default_factory=lambda: int(time.time()))


class CreditLogModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    user_id: str
    credit: Decimal = Field(default_factory=lambda: Decimal('0'))
    detail: dict = Field(default_factory=lambda: {})
    created_at: int = Field(default_factory=lambda: int(time.time()))
    seq: Optional[int] = Field(default_factory=time.time_ns)


class CreditLogUsage(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='allow')
    total_price: Optional[Decimal] = None
    prompt_unit_price: Optional[Decimal] = None
    completion_unit_price: Optional[Decimal] = None
    call_price: Optional[Decimal] = None
    feature_price: Optional[Decimal] = None
    completion_tokens: Optional[int] = None
    prompt_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class SimpleModelModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: Optional[str] = None
    name: Optional[str] = None


class CreditLogSimpleDetailAPIParams(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    model: Optional[SimpleModelModel] = None
    # The chat message a model call or feature use was billed for.
    chat_id: Optional[str] = None
    message_id: Optional[str] = None


class CreditLogSimpleDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    desc: str = Field(default_factory=lambda: '')
    api_params: CreditLogSimpleDetailAPIParams = Field(default_factory=CreditLogSimpleDetailAPIParams)
    usage: CreditLogUsage = Field(default_factory=CreditLogUsage)
    # usage | feature | admin_set | admin_add | checkin | daily_reset; empty on rows written before kinds existed.
    kind: str = ''
    # Signed balance change of this entry.
    amount: Optional[Decimal] = None
    pending: bool = False
    refunded: bool = False


class CreditLogSimpleModel(CreditLogModel):
    model_config = ConfigDict(from_attributes=True)
    detail: CreditLogSimpleDetail
    username: Optional[str] = Field(default='')


class SetCreditFormDetail(BaseModel):
    api_path: str = Field(default='')
    api_params: dict = Field(default_factory=lambda: {})
    desc: str = Field(default='')
    usage: dict = Field(default_factory=lambda: {})
    kind: str = Field(default='')
    # JSON columns cannot hold Decimal; the store fills this in from the real change.
    amount: Optional[float] = None
    pending: bool = False
    refunded: bool = False


class AddCreditForm(BaseModel):
    user_id: str
    amount: Decimal
    detail: SetCreditFormDetail


class SetCreditForm(BaseModel):
    user_id: str
    credit: Decimal
    detail: SetCreditFormDetail


class InsufficientCreditError(HTTPException):
    """A debit was refused because the balance cannot cover it."""

    def __init__(self, detail: Optional[str] = None):
        if detail is None:
            from open_webui.models.config import Config

            detail = (
                Config.get_sync('credit.no_credit_msg', '余额不足，请联系管理员充值') or '余额不足，请联系管理员充值'
            )
        super().__init__(status_code=403, detail=detail)


####################
# Tables
####################


def _detail_dict(detail: SetCreditFormDetail, amount: Decimal) -> dict:
    data = detail.model_dump()
    data['amount'] = float(amount) + 0.0  # never store -0.0
    return data


class CreditsTable:
    def insert_new_credit(self, user_id: str) -> Optional[CreditModel]:
        from open_webui.models.config import Config

        try:
            default_credit = Config.get_sync('credit.default_credit', '0')
            credit_model = CreditModel(user_id=user_id, credit=to_decimal(default_credit))
            with get_db() as db:
                result = Credit(**credit_model.model_dump())
                db.add(result)
                db.commit()
                db.refresh(result)
                if credit_model:
                    return credit_model
                return None
        except Exception:
            return None

    def init_credit_by_user_id(self, user_id: str) -> CreditModel:
        credit_model = (
            self.get_credit_by_user_id(user_id=user_id)
            or self.insert_new_credit(user_id=user_id)
            or self.get_credit_by_user_id(user_id=user_id)
        )
        if credit_model is not None:
            return credit_model
        raise HTTPException(status_code=500, detail='credit initialize failed')

    def get_credit_by_user_id(self, user_id: str) -> Optional[CreditModel]:
        try:
            with get_db() as db:
                credit = db.query(Credit).filter(Credit.user_id == user_id).first()
                return CreditModel.model_validate(credit)
        except Exception:
            return None

    def list_credits_by_user_id(self, user_ids: List[str]) -> List[CreditModel]:
        try:
            with get_db() as db:
                credits = db.query(Credit).filter(Credit.user_id.in_(user_ids)).all()
                return [CreditModel.model_validate(credit) for credit in credits]
        except Exception:
            return []

    @staticmethod
    def _balance(db, user_id: str) -> Decimal:
        return to_decimal(db.query(Credit.credit).filter(Credit.user_id == user_id).scalar())

    @staticmethod
    def _apply_delta(db, user_id: str, amount: Decimal, require_sufficient: bool) -> Optional[Decimal]:
        """Change one balance in SQL so concurrent writers cannot overwrite each other.

        Returns the new balance, or None when a guarded debit would overdraw. Does not commit.
        """
        query = db.query(Credit).filter(Credit.user_id == user_id)
        if require_sufficient and amount < 0:
            query = query.filter(Credit.credit >= -amount)
        updated = query.update(
            {'credit': Credit.credit + amount, 'updated_at': int(time.time())},
            synchronize_session=False,
        )
        if updated != 1:
            return None
        return CreditsTable._balance(db, user_id)

    def apply_delta_in_session(self, db, user_id: str, amount: Decimal, detail: SetCreditFormDetail) -> Decimal:
        """Credit or debit inside a caller's transaction and log it; the caller commits."""
        balance = self._apply_delta(db, user_id, amount, require_sufficient=False)
        if balance is None:
            raise HTTPException(status_code=500, detail='credit row missing')
        db.add(
            CreditLog(
                **CreditLogModel(user_id=user_id, credit=balance, detail=_detail_dict(detail, amount)).model_dump()
            )
        )
        return balance

    def set_credit_by_user_id(self, form_data: SetCreditForm) -> CreditModel:
        self.init_credit_by_user_id(user_id=form_data.user_id)
        with get_db() as db:
            previous = self._balance(db, form_data.user_id)
            db.query(Credit).filter(Credit.user_id == form_data.user_id).update(
                {'credit': form_data.credit, 'updated_at': int(time.time())},
                synchronize_session=False,
            )
            detail = form_data.detail
            if not detail.kind:
                detail = detail.model_copy(update={'kind': 'admin_set'})
            log = CreditLogModel(
                user_id=form_data.user_id,
                credit=form_data.credit,
                detail=_detail_dict(detail, form_data.credit - previous),
            )
            db.add(CreditLog(**log.model_dump()))
            db.commit()
        return self.get_credit_by_user_id(user_id=form_data.user_id)

    def add_credit_by_user_id(self, form_data: AddCreditForm, allow_negative: bool = False) -> Optional[CreditModel]:
        self.init_credit_by_user_id(user_id=form_data.user_id)
        with get_db() as db:
            balance = self._apply_delta(db, form_data.user_id, form_data.amount, require_sufficient=not allow_negative)
            if balance is None:
                db.rollback()
                raise InsufficientCreditError()
            log = CreditLogModel(
                user_id=form_data.user_id,
                credit=balance,
                detail=_detail_dict(form_data.detail, form_data.amount),
            )
            db.add(CreditLog(**log.model_dump()))
            db.commit()
        return self.get_credit_by_user_id(form_data.user_id)

    def reserve_credit(self, user_id: str, amount: Decimal, detail: SetCreditFormDetail) -> str:
        """Hold the price of a call before its output reaches the user.

        The hold is a real debit plus a pending log row, so a crash never loses the
        record. settle_credit() turns it into the final charge or refunds it.
        Raises InsufficientCreditError when the balance cannot cover the hold.
        """
        self.init_credit_by_user_id(user_id=user_id)
        with get_db() as db:
            balance = self._apply_delta(db, user_id, -amount, require_sufficient=True)
            if balance is None:
                db.rollback()
                raise InsufficientCreditError()
            pending = detail.model_copy(update={'pending': True})
            log = CreditLogModel(user_id=user_id, credit=balance, detail=_detail_dict(pending, -amount))
            db.add(CreditLog(**log.model_dump()))
            db.commit()
            return log.id

    def settle_credit(
        self,
        user_id: str,
        log_id: Optional[str],
        reserved: Decimal,
        final: Decimal,
        detail: SetCreditFormDetail,
    ) -> None:
        """Finish a call: keep, refund or top up the hold and record the final detail."""
        difference = reserved - final
        with get_db() as db:
            balance = None
            if difference != 0:
                # A charge above the hold is only possible when the output was already
                # delivered, so it may take the balance below zero.
                balance = self._apply_delta(db, user_id, difference, require_sufficient=False)
            if balance is None:
                balance = self._balance(db, user_id)
            final_detail = detail.model_copy(update={'pending': False, 'refunded': reserved > 0 and final <= 0})
            data = _detail_dict(final_detail, -final)
            row = db.query(CreditLog).filter(CreditLog.id == log_id).first() if log_id else None
            if row is not None:
                row.detail = data
                if difference != 0:
                    row.credit = balance
            else:
                db.add(CreditLog(**CreditLogModel(user_id=user_id, credit=balance, detail=data).model_dump()))
            db.commit()

    def reset_all_credits(self, value: Decimal, mode: str = 'topup') -> int:
        """Daily reset. 'topup' raises balances below value up to it; 'set' overwrites every balance.

        Each changed balance gets a log row so users can see where the change came from.
        Returns the number of balances changed.
        """
        now = int(time.time())
        with get_db() as db:
            query = db.query(Credit.user_id, Credit.credit)
            if mode != 'set':
                query = query.filter((Credit.credit < value) | (Credit.credit.is_(None)))
            rows = [(user_id, to_decimal(credit)) for user_id, credit in query.all()]
            changed = [(user_id, credit) for user_id, credit in rows if credit != value]
            if not changed:
                return 0

            update = db.query(Credit).filter(Credit.user_id.in_([user_id for user_id, _ in changed]))
            if mode != 'set':
                update = update.filter((Credit.credit < value) | (Credit.credit.is_(None)))
            update.update({'credit': value, 'updated_at': now}, synchronize_session=False)

            detail = SetCreditFormDetail(desc='daily reset', kind='daily_reset', api_params={'mode': mode})
            db.add_all(
                [
                    CreditLog(
                        **CreditLogModel(
                            user_id=user_id,
                            credit=value,
                            detail=_detail_dict(detail, value - previous),
                            created_at=now,
                        ).model_dump()
                    )
                    for user_id, previous in changed
                ]
            )
            db.commit()
        return len(changed)


Credits = CreditsTable()


def _log_order(query, descending: bool = True):
    if descending:
        return query.order_by(CreditLog.seq.desc(), CreditLog.created_at.desc())
    return query.order_by(CreditLog.seq.asc(), CreditLog.created_at.asc())


class CreditLogTable:
    def count_credit_log(self, user_ids: list[str] = None) -> int:
        with get_db() as db:
            query = db.query(CreditLog)
            if user_ids:
                query = query.filter(CreditLog.user_id.in_(user_ids))
            return query.count()

    def get_credit_log_by_page(
        self,
        user_ids: list[str] = None,
        offset: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> list[CreditLogSimpleModel]:
        with get_db() as db:
            query = db.query(CreditLog)
            if user_ids:
                query = query.filter(CreditLog.user_id.in_(user_ids))
            query = _log_order(query)
            if offset:
                query = query.offset(offset)
            if limit:
                query = query.limit(limit)
            all_logs = query.all()
            return [CreditLogSimpleModel.model_validate(log) for log in all_logs]

    def get_logs_by_message(self, user_id: str, message_id: str) -> list[CreditLogSimpleModel]:
        """One user's charges for one chat message, oldest first."""
        with get_db() as db:
            query = (
                db.query(CreditLog)
                .filter(CreditLog.user_id == user_id)
                .filter(CreditLog.detail['api_params']['message_id'].as_string() == message_id)
            )
            return [CreditLogSimpleModel.model_validate(log) for log in _log_order(query, descending=False)]

    def get_log_by_time(
        self, start_time: int, end_time: int, user_ids: Optional[List[str]] = None
    ) -> list[CreditLogSimpleModel]:
        try:
            with get_db() as db:
                logs = (
                    db.query(CreditLog)
                    .filter(CreditLog.created_at >= start_time)
                    .filter(CreditLog.created_at < end_time)
                )
                if user_ids:
                    logs = logs.filter(CreditLog.user_id.in_(user_ids))
                logs = _log_order(logs, descending=False)
                return [CreditLogSimpleModel.model_validate(log) for log in logs]
        except Exception:
            return []

    def delete_log_by_timestamp(self, timestamp: int) -> int:
        try:
            with get_db() as db:
                query = db.query(CreditLog).filter(CreditLog.created_at < timestamp)
                total = query.count()
                query.delete()
                db.commit()
                return total
        except Exception as err:
            raise HTTPException(status_code=500, detail=str(err))


CreditLogs = CreditLogTable()
