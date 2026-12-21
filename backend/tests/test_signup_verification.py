import os
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault('WEBUI_SECRET_KEY', 'test-secret-key')

from fastapi import HTTPException
from open_webui.internal.db import Base
from open_webui.models import email_verifications
from open_webui.models.auths import SigninForm, SignupForm
from open_webui.models.email_verifications import EmailVerification, EmailVerificationTable
from open_webui.routers import auths
from open_webui.utils import auth as auth_utils
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def config_get(values: dict):
    async def get(key, default=None):
        return values.get(key, default)

    return AsyncMock(side_effect=get)


class FakeTurnstileResponse:
    def __init__(self, payload):
        self.payload = payload

    async def json(self, content_type=None):
        return self.payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeTurnstileSession:
    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = payload
        self.error = error
        self.posts = []

    def __call__(self, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, url, data=None, ssl=None):
        self.posts.append((url, data))
        if self.error:
            raise self.error
        return FakeTurnstileResponse(self.payload)


TURNSTILE_ON = {'auth.cf_turnstile.enabled': True, 'auth.cf_turnstile.secret_key': 'turnstile-secret'}


class TurnstileVerificationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = SimpleNamespace(client=SimpleNamespace(host='203.0.113.9'))

    async def verify(self, config: dict, token: str | None, session: FakeTurnstileSession):
        with (
            patch.object(auths.Config, 'get_many', AsyncMock(return_value=config)),
            patch.object(auths, 'ClientSession', session),
        ):
            await auths.verify_cf_turnstile(self.request, token)

    async def test_disabled_turnstile_never_calls_cloudflare(self):
        session = FakeTurnstileSession(error=AssertionError('Cloudflare must not be called'))

        await self.verify({'auth.cf_turnstile.enabled': False}, None, session)

        self.assertEqual(session.posts, [])

    async def test_missing_token_is_rejected(self):
        session = FakeTurnstileSession({'success': True})

        with self.assertRaises(HTTPException) as raised:
            await self.verify(TURNSTILE_ON, '', session)

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, 'Please complete the Cloudflare verification.')
        self.assertEqual(session.posts, [])

    async def test_enabled_without_secret_fails_closed(self):
        session = FakeTurnstileSession({'success': True})

        with self.assertRaises(HTTPException) as raised:
            await self.verify(
                {'auth.cf_turnstile.enabled': True, 'auth.cf_turnstile.secret_key': ' '}, 'token', session
            )

        self.assertEqual(raised.exception.detail, 'Cloudflare Turnstile verification failed.')
        self.assertEqual(session.posts, [])

    async def test_token_cloudflare_rejects_is_refused(self):
        session = FakeTurnstileSession({'success': False, 'error-codes': ['invalid-input-response']})

        with self.assertRaises(HTTPException) as raised:
            await self.verify(TURNSTILE_ON, 'token', session)

        self.assertEqual(raised.exception.detail, 'Cloudflare Turnstile verification failed.')

    async def test_unreachable_cloudflare_is_refused(self):
        session = FakeTurnstileSession(error=OSError('network down'))

        with self.assertRaises(HTTPException) as raised:
            await self.verify(TURNSTILE_ON, 'token', session)

        self.assertEqual(raised.exception.detail, 'Cloudflare Turnstile verification failed.')

    async def test_accepted_token_sends_secret_token_and_client_ip(self):
        session = FakeTurnstileSession({'success': True})

        await self.verify(TURNSTILE_ON, 'token', session)

        url, data = session.posts[0]
        self.assertEqual(url, auths.CF_TURNSTILE_VERIFY_URL)
        self.assertEqual(data, {'secret': 'turnstile-secret', 'response': 'token', 'remoteip': '203.0.113.9'})


class SigninTurnstileTests(IsolatedAsyncioTestCase):
    async def signin(self, turnstile: AsyncMock, authenticate: AsyncMock):
        request = SimpleNamespace(cookies={}, headers={}, app=SimpleNamespace(state=SimpleNamespace(redis=None)))
        form = SigninForm(email='user@example.com', password='secret', cf_turnstile_token='token')
        with (
            patch.object(auths, 'ENABLE_PASSWORD_AUTH', True),
            patch.object(auths, 'WEBUI_AUTH', True),
            patch.object(auths, 'WEBUI_AUTH_TRUSTED_EMAIL_HEADER', None),
            patch.object(auths.signin_rate_limiter, 'is_limited', AsyncMock(return_value=False)),
            patch.object(auths, 'get_mfa_config', AsyncMock(return_value=SimpleNamespace(ENABLE_MFA=False))),
            patch.object(auths, 'verify_cf_turnstile', turnstile),
            patch.object(auths.Auths, 'authenticate_user', authenticate),
        ):
            await auths.signin(request, MagicMock(), form, db=None)

    async def test_password_is_not_checked_when_turnstile_fails(self):
        authenticate = AsyncMock(return_value=None)
        turnstile = AsyncMock(side_effect=HTTPException(400, 'Cloudflare Turnstile verification failed.'))

        with self.assertRaises(HTTPException) as raised:
            await self.signin(turnstile, authenticate)

        self.assertEqual(raised.exception.detail, 'Cloudflare Turnstile verification failed.')
        turnstile.assert_awaited_once()
        self.assertEqual(turnstile.await_args.args[1], 'token')
        authenticate.assert_not_awaited()

    async def test_password_is_checked_after_turnstile_passes(self):
        authenticate = AsyncMock(return_value=None)

        with self.assertRaises(HTTPException) as raised:
            await self.signin(AsyncMock(), authenticate)

        self.assertEqual(raised.exception.status_code, 400)
        authenticate.assert_awaited_once()


class SignupTests(IsolatedAsyncioTestCase):
    async def signup(self, *, turnstile=None, whitelist='', email='new@example.com', handler=None):
        handler = handler or AsyncMock(return_value=SimpleNamespace(id='user-2', email=email, role='pending'))
        values = {
            'ui.enable_signup': True,
            'ui.enable_login_form': True,
            'ui.signup.email_domain_whitelist': whitelist,
        }
        form = SignupForm(name='New', email=email, password='Secret-password-1', cf_turnstile_token='token')
        with (
            patch.object(auths, 'WEBUI_AUTH', True),
            patch.object(auths.Users, 'has_users', AsyncMock(return_value=True)),
            patch.object(auths.Users, 'get_user_by_email', AsyncMock(return_value=None)),
            patch.object(auths.Config, 'get', config_get(values)),
            patch.object(auths, 'verify_cf_turnstile', turnstile or AsyncMock()),
            patch.object(auths, 'validate_password', MagicMock()),
            patch.object(auths, 'signup_handler', handler),
            patch.object(auths, 'publish_event', AsyncMock()),
            patch.object(auths, 'create_signin_response', AsyncMock(return_value={'id': 'user-2'})),
        ):
            await auths.signup(SimpleNamespace(), MagicMock(), form, db=None)
        return handler

    async def test_no_account_is_created_when_turnstile_fails(self):
        turnstile = AsyncMock(side_effect=HTTPException(400, 'Cloudflare Turnstile verification failed.'))
        handler = AsyncMock()

        with self.assertRaises(HTTPException):
            await self.signup(turnstile=turnstile, handler=handler)

        turnstile.assert_awaited_once()
        handler.assert_not_awaited()

    async def test_email_domain_outside_whitelist_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            await self.signup(whitelist='example.org, ryan.ai', email='new@example.com')

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn('example.org', raised.exception.detail)

    async def test_whitelisted_domain_signs_up_with_email_verification(self):
        handler = await self.signup(whitelist='Example.com', email='new@example.com')

        handler.assert_awaited_once()
        self.assertTrue(handler.await_args.kwargs['verify_email'])


class SignupHandlerTests(IsolatedAsyncioTestCase):
    async def handle(self, *, verify_email: bool, signup_verify_enabled: bool = True, send=None):
        insert = AsyncMock(return_value=SimpleNamespace(id='user-2', email='new@example.com', role='pending'))
        send = send or AsyncMock()
        values = {'ui.signup_verify.enabled': signup_verify_enabled, 'ui.default_user_role': 'user'}
        with (
            patch.object(auths, 'get_password_hash', AsyncMock(return_value='hash')),
            patch.object(auths.Users, 'has_users', AsyncMock(return_value=True)),
            patch.object(auths.Users, 'get_num_users', AsyncMock(return_value=2)),
            patch.object(auths.Config, 'get', config_get(values)),
            patch.object(auths.Auths, 'insert_new_auth', insert),
            patch.object(auths, 'send_verify_email', send),
            patch.object(auths, 'apply_default_group_assignment', AsyncMock()),
            patch.object(auths, 'publish_event', AsyncMock()),
        ):
            user = await auths.signup_handler(
                SimpleNamespace(), 'new@example.com', 'pw', 'New', db=None, verify_email=verify_email
            )
        return user, insert, send

    async def test_sign_up_with_verification_creates_a_pending_account_and_sends_a_code(self):
        user, insert, send = await self.handle(verify_email=True)

        self.assertEqual(insert.await_args.kwargs['role'], 'pending')
        send.assert_awaited_once()
        self.assertEqual(send.await_args.kwargs['email'], 'new@example.com')

    async def test_other_registrations_keep_the_default_role(self):
        _, insert, send = await self.handle(verify_email=False)

        self.assertEqual(insert.await_args.kwargs['role'], 'user')
        send.assert_not_awaited()

    async def test_verification_off_keeps_the_default_role(self):
        _, insert, send = await self.handle(verify_email=True, signup_verify_enabled=False)

        self.assertEqual(insert.await_args.kwargs['role'], 'user')
        send.assert_not_awaited()

    async def test_mail_failure_still_returns_the_pending_account(self):
        user, _, send = await self.handle(verify_email=True, send=AsyncMock(side_effect=OSError('smtp down')))

        self.assertEqual(user.id, 'user-2')
        send.assert_awaited_once()


class SignupVerifyEndpointTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))
        self.pending = SimpleNamespace(id='user-2', email='new@example.com', role='pending')

    async def verify(self, code: str, *, user=None, consumed='new@example.com', limited=False, default_role='user'):
        consume = AsyncMock(return_value=consumed)
        update = AsyncMock(return_value=SimpleNamespace(id='user-2', role=default_role))
        with (
            patch.object(auths.signup_verify_rate_limiter, 'is_limited', AsyncMock(return_value=limited)),
            patch.object(auths, 'verify_email_by_code', consume),
            patch.object(auths.Config, 'get', AsyncMock(return_value=default_role)),
            patch.object(auths.Users, 'update_user_role_by_id', update),
            patch.object(auths, 'publish_event', AsyncMock()),
        ):
            form = auths.SignupVerifyForm(email='someone-else@example.com', code=code)
            result = await auths.signup_verify(self.request, form, user=user or self.pending, db=None)
        return result, consume, update

    async def test_correct_code_activates_the_signed_in_account(self):
        result, consume, update = await self.verify('123456')

        self.assertEqual(result, {'status': True, 'role': 'user'})
        # The code is matched to the session's account, never to an e-mail the client names.
        self.assertEqual(consume.await_args.kwargs['email'], 'new@example.com')
        update.assert_awaited_once_with('user-2', 'user', db=None)

    async def test_pending_default_role_still_activates_as_user(self):
        _, _, update = await self.verify('123456', default_role='pending')

        self.assertEqual(update.await_args.args[1], 'user')

    async def test_wrong_or_expired_code_leaves_the_account_pending(self):
        with self.assertRaises(HTTPException) as raised:
            await self.verify('123456', consumed=None)

        self.assertEqual(raised.exception.detail, 'Invalid or expired verification code.')

    async def test_malformed_code_is_rejected_before_any_lookup(self):
        with self.assertRaises(HTTPException) as raised:
            await self.verify('12ab56')

        self.assertEqual(raised.exception.detail, 'Please enter a valid 6-digit verification code.')

    async def test_too_many_attempts_are_throttled(self):
        with self.assertRaises(HTTPException) as raised:
            await self.verify('123456', limited=True)

        self.assertEqual(raised.exception.status_code, 429)

    async def test_active_accounts_need_no_code(self):
        active = SimpleNamespace(id='user-2', email='new@example.com', role='user')

        result, consume, update = await self.verify('', user=active)

        self.assertEqual(result, {'status': True, 'role': 'user'})
        consume.assert_not_awaited()
        update.assert_not_awaited()


class ResendVerificationEndpointTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)))
        self.pending = SimpleNamespace(id='user-2', email='new@example.com', role='pending')

    async def resend(self, *, user=None, has_code=True, limited=False, send=None):
        send = send or AsyncMock()
        with (
            patch.object(auths, 'has_unconsumed_email_verification', AsyncMock(return_value=has_code)),
            patch.object(auths.signup_verify_resend_rate_limiter, 'is_limited', AsyncMock(return_value=limited)),
            patch.object(auths, 'send_verify_email', send),
        ):
            result = await auths.resend_signup_verification(self.request, user=user or self.pending, db=None)
        return result, send

    async def test_pending_account_with_a_code_gets_a_new_one(self):
        result, send = await self.resend()

        self.assertEqual(result, {'status': True})
        send.assert_awaited_once_with(email='new@example.com', db=None)

    async def test_accounts_awaiting_admin_approval_cannot_request_codes(self):
        with self.assertRaises(HTTPException) as raised:
            await self.resend(has_code=False)

        self.assertEqual(raised.exception.status_code, 403)

    async def test_resends_are_throttled(self):
        with self.assertRaises(HTTPException) as raised:
            await self.resend(limited=True)

        self.assertEqual(raised.exception.status_code, 429)

    async def test_mail_failure_is_reported(self):
        with self.assertRaises(HTTPException) as raised:
            await self.resend(send=AsyncMock(side_effect=OSError('smtp down')))

        self.assertEqual(raised.exception.detail, 'Unable to send a new verification code.')

    async def test_active_accounts_are_not_sent_codes(self):
        result, send = await self.resend(user=SimpleNamespace(id='user-2', email='new@example.com', role='user'))

        self.assertEqual(result, {'status': True})
        send.assert_not_awaited()


class SendVerifyEmailTests(IsolatedAsyncioTestCase):
    async def test_mail_is_sent_off_the_event_loop_thread(self):
        loop_thread = threading.get_ident()
        sent = {}

        def send_email(receiver, subject, body):
            sent.update(receiver=receiver, thread=threading.get_ident(), body=body)

        with (
            patch.object(auth_utils.EmailVerifications, 'create_verification', AsyncMock(return_value=object())),
            patch.object(auth_utils, 'send_email', send_email),
        ):
            await auth_utils.send_verify_email('new@example.com')

        self.assertEqual(sent['receiver'], 'new@example.com')
        self.assertNotEqual(sent['thread'], loop_thread)


class EmailVerificationTableTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name, 'email-verification.db').as_posix()
        self.engine = create_async_engine(f'sqlite+aiosqlite:///{database_path}')
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(sync_connection, tables=[EmailVerification.__table__])
            )

        @asynccontextmanager
        async def test_db_context(db=None):
            if isinstance(db, AsyncSession):
                yield db
            else:
                async with self.sessions() as session:
                    yield session

        self.context_patcher = patch.object(email_verifications, 'get_async_db_context', test_db_context)
        self.context_patcher.start()
        self.table = EmailVerificationTable()

    async def asyncTearDown(self):
        self.context_patcher.stop()
        await self.engine.dispose()
        self.temp_dir.cleanup()

    async def test_an_expired_code_fails_but_still_allows_a_resend(self):
        await self.table.create_verification('new@example.com', 'a' * 64, expires_at=int(time.time()) - 1)

        self.assertIsNone(await self.table.consume_code('a' * 64, email='new@example.com'))
        self.assertTrue(await self.table.has_unconsumed_verification('new@example.com'))

    async def test_a_code_works_once_and_only_for_its_email(self):
        await self.table.create_verification('new@example.com', 'b' * 64, expires_at=int(time.time()) + 600)

        self.assertIsNone(await self.table.consume_code('b' * 64, email='other@example.com'))
        self.assertEqual(await self.table.consume_code('b' * 64, email='new@example.com'), 'new@example.com')
        self.assertIsNone(await self.table.consume_code('b' * 64, email='new@example.com'))
        self.assertFalse(await self.table.has_unconsumed_verification('new@example.com'))

    async def test_a_new_code_replaces_the_previous_one(self):
        await self.table.create_verification('new@example.com', 'c' * 64, expires_at=int(time.time()) - 1)
        await self.table.create_verification('new@example.com', 'd' * 64, expires_at=int(time.time()) + 600)

        self.assertIsNone(await self.table.consume_code('c' * 64, email='new@example.com'))
        self.assertEqual(await self.table.consume_code('d' * 64, email='new@example.com'), 'new@example.com')
