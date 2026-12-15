import importlib.util
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker


class CreditBalanceTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name, 'credits.db').as_posix()
        self.engine = create_engine(
            f'sqlite:///{database_path}',
            connect_args={'check_same_thread': False, 'timeout': 10},
        )
        sessions = sessionmaker(bind=self.engine)

        @contextmanager
        def get_db():
            with sessions() as db:
                yield db

        db_module = ModuleType('open_webui.internal.db')
        db_module.Base = declarative_base()
        db_module.get_db = get_db

        self.config_module = ModuleType('open_webui.models.config')
        self.config_module.Config = type('Config', (), {'get_sync': staticmethod(lambda key, default: default)})

        module_name = '_credit_balance_under_test'
        module_path = Path(__file__).parents[1] / 'open_webui' / 'models' / 'credits.py'
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        self.credits = importlib.util.module_from_spec(spec)
        with patch.dict(
            sys.modules,
            {
                module_name: self.credits,
                'open_webui.internal.db': db_module,
                'open_webui.models.config': self.config_module,
            },
        ):
            spec.loader.exec_module(self.credits)

        db_module.Base.metadata.create_all(self.engine)
        with get_db() as db:
            now = int(time.time())
            db.add(
                self.credits.Credit(id='balance', user_id='user', credit=Decimal('1'), created_at=now, updated_at=now)
            )
            db.commit()
        self.get_db = get_db

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_concurrent_debits_never_overdraw_or_log_stale_balances(self):
        credits = self.credits.CreditsTable()
        ready = threading.Barrier(2)
        initialize = credits.init_credit_by_user_id

        def start_together(user_id):
            result = initialize(user_id)
            ready.wait(timeout=10)
            return result

        credits.init_credit_by_user_id = start_together
        debit = self.credits.AddCreditForm(
            user_id='user',
            amount=Decimal('-1'),
            detail=self.credits.SetCreditFormDetail(desc='test debit'),
        )

        def charge():
            try:
                credits.add_credit_by_user_id(debit)
                return 200
            except HTTPException as error:
                return error.status_code

        with patch.dict(sys.modules, {'open_webui.models.config': self.config_module}):
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: charge(), range(2)))

        self.assertCountEqual(results, [200, 403])
        with self.get_db() as db:
            balance = db.query(self.credits.Credit.credit).filter_by(user_id='user').scalar()
            logs = db.query(self.credits.CreditLog).all()
        self.assertEqual(balance, Decimal('0'))
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].credit, balance)

    def test_init_retries_after_another_request_created_the_credit_row(self):
        credits = self.credits.CreditsTable()
        original_get = credits.get_credit_by_user_id
        lookups = 0

        def concurrent_lookup(user_id):
            nonlocal lookups
            lookups += 1
            return None if lookups == 1 else original_get(user_id)

        credits.get_credit_by_user_id = concurrent_lookup
        credits.insert_new_credit = lambda user_id: None

        result = credits.init_credit_by_user_id('user')

        self.assertEqual(result.credit, Decimal('1'))
        self.assertEqual(lookups, 2)

    def _balance(self):
        with self.get_db() as db:
            return db.query(self.credits.Credit.credit).filter_by(user_id='user').scalar()

    def _logs(self):
        credits_module = self.credits
        with self.get_db() as db:
            rows = db.query(credits_module.CreditLog).order_by(credits_module.CreditLog.seq.asc()).all()
            return [(row.credit, row.detail) for row in rows]

    def _detail(self, **kwargs):
        return self.credits.SetCreditFormDetail(**kwargs)

    def test_hold_is_kept_when_the_call_succeeds(self):
        credits = self.credits.CreditsTable()
        log_id = credits.reserve_credit('user', Decimal('0.4'), self._detail(kind='usage'))

        self.assertEqual(self._balance(), Decimal('0.6'))
        self.assertTrue(self._logs()[0][1]['pending'])

        credits.settle_credit('user', log_id, Decimal('0.4'), Decimal('0.4'), self._detail(kind='usage'))

        self.assertEqual(self._balance(), Decimal('0.6'))
        logs = self._logs()
        self.assertEqual(len(logs), 1)
        self.assertFalse(logs[0][1]['pending'])
        self.assertEqual(logs[0][1]['amount'], -0.4)

    def test_charges_are_listed_per_message(self):
        credits = self.credits.CreditsTable()
        for message_id, amount in (('m1', '0.2'), ('m2', '0.3'), ('m1', '0.1')):
            detail = self._detail(kind='usage', api_params={'message_id': message_id, 'chat_id': 'c'})
            log_id = credits.reserve_credit('user', Decimal(amount), detail)
            credits.settle_credit('user', log_id, Decimal(amount), Decimal(amount), detail)
        credits.add_credit_by_user_id(
            self.credits.AddCreditForm(user_id='user', amount=Decimal(1), detail=self._detail(kind='admin_add'))
        )

        logs = self.credits.CreditLogTable().get_logs_by_message('user', 'm1')

        self.assertEqual([float(log.detail.amount) for log in logs], [-0.2, -0.1])
        self.assertEqual({log.detail.api_params.message_id for log in logs}, {'m1'})
        self.assertEqual(self.credits.CreditLogTable().get_logs_by_message('someone-else', 'm1'), [])

    def test_hold_is_refunded_when_the_call_is_free(self):
        credits = self.credits.CreditsTable()
        log_id = credits.reserve_credit('user', Decimal('0.4'), self._detail(kind='usage'))
        credits.settle_credit('user', log_id, Decimal('0.4'), Decimal('0'), self._detail(kind='usage'))

        self.assertEqual(self._balance(), Decimal('1'))
        ((credit, detail),) = self._logs()
        self.assertEqual(credit, Decimal('1'))
        self.assertTrue(detail['refunded'])
        self.assertEqual(detail['amount'], 0.0)

    def test_concurrent_holds_never_overdraw(self):
        credits = self.credits.CreditsTable()
        ready = threading.Barrier(4)

        def hold():
            ready.wait(timeout=10)
            try:
                credits.reserve_credit('user', Decimal('0.6'), self._detail(kind='usage'))
                return 200
            except HTTPException as error:
                return error.status_code

        with patch.dict(sys.modules, {'open_webui.models.config': self.config_module}):
            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(executor.map(lambda _: hold(), range(4)))

        self.assertEqual(sorted(results), [200, 403, 403, 403])
        self.assertEqual(self._balance(), Decimal('0.4'))

    def test_admin_set_logs_the_signed_change(self):
        credits = self.credits.CreditsTable()
        credits.set_credit_by_user_id(
            self.credits.SetCreditForm(user_id='user', credit=Decimal('3'), detail=self._detail(desc='updated by a'))
        )
        ((credit, detail),) = self._logs()
        self.assertEqual(credit, Decimal('3'))
        self.assertEqual(detail['amount'], 2.0)
        self.assertEqual(detail['kind'], 'admin_set')

    def test_entries_within_one_second_keep_their_order(self):
        credits = self.credits.CreditsTable()
        for amount in ('1', '2', '3'):
            credits.add_credit_by_user_id(
                self.credits.AddCreditForm(user_id='user', amount=Decimal(amount), detail=self._detail())
            )
        page = self.credits.CreditLogTable().get_credit_log_by_page(user_ids=['user'])
        self.assertEqual([log.credit for log in page], [Decimal('7'), Decimal('4'), Decimal('2')])

    def test_daily_reset_topup_keeps_higher_balances(self):
        credits = self.credits.CreditsTable()
        with self.get_db() as db:
            now = int(time.time())
            db.add(self.credits.Credit(id='rich', user_id='rich', credit=Decimal('50'), created_at=now, updated_at=now))
            db.commit()

        changed = credits.reset_all_credits(Decimal('3'), mode='topup')

        self.assertEqual(changed, 1)
        self.assertEqual(self._balance(), Decimal('3'))
        with self.get_db() as db:
            rich = db.query(self.credits.Credit.credit).filter_by(user_id='rich').scalar()
        self.assertEqual(rich, Decimal('50'))
        ((credit, detail),) = self._logs()
        self.assertEqual(detail['kind'], 'daily_reset')
        self.assertEqual(detail['amount'], 2.0)

    def test_daily_reset_set_overwrites_every_balance(self):
        credits = self.credits.CreditsTable()
        with self.get_db() as db:
            now = int(time.time())
            db.add(self.credits.Credit(id='rich', user_id='rich', credit=Decimal('50'), created_at=now, updated_at=now))
            db.commit()

        self.assertEqual(credits.reset_all_credits(Decimal('3'), mode='set'), 2)
        with self.get_db() as db:
            rich = db.query(self.credits.Credit.credit).filter_by(user_id='rich').scalar()
        self.assertEqual(rich, Decimal('3'))

    def test_format_credit_has_no_exponent_or_trailing_zeros(self):
        format_credit = self.credits.format_credit
        self.assertEqual(format_credit(Decimal('0E-12')), '0')
        self.assertEqual(format_credit(Decimal('12.000000000000')), '12')
        self.assertEqual(format_credit(Decimal('9.500000000000')), '9.5')
        self.assertEqual(format_credit(None), '0')
