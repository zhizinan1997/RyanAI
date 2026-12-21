import { afterEach, describe, expect, it, vi } from 'vitest';

import { resendSignupVerification, verifySignupEmail } from './index';

describe('signup email verification API', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('submits the email and six-digit verification code', async () => {
		const fetchMock = vi.fn().mockResolvedValue({
			ok: true,
			json: async () => ({ status: true, role: 'user' })
		});
		vi.stubGlobal('fetch', fetchMock);

		const result = await verifySignupEmail('', 'user@example.com', '123456');

		expect(result).toMatchObject({ status: true, role: 'user' });
		expect(fetchMock).toHaveBeenCalledOnce();
		const [url, options] = fetchMock.mock.calls[0];
		expect(String(url)).toMatch(/\/auths\/signup_verify$/);
		expect(options.method).toBe('POST');
		expect(JSON.parse(options.body)).toEqual({ email: 'user@example.com', code: '123456' });
		// Browser sessions live in cookies, so no empty bearer header is sent.
		expect(options.headers.Authorization).toBeUndefined();
		expect(options.credentials).toBe('include');
	});

	it('sends the bearer token of native sessions when verifying', async () => {
		const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: true }) });
		vi.stubGlobal('fetch', fetchMock);

		await verifySignupEmail('native-token', 'user@example.com', '123456');

		const [, options] = fetchMock.mock.calls[0];
		expect(options.headers.Authorization).toBe('Bearer native-token');
	});

	it('uses the current token when resending a verification code', async () => {
		const fetchMock = vi.fn().mockResolvedValue({
			ok: true,
			json: async () => ({ status: true })
		});
		vi.stubGlobal('fetch', fetchMock);

		await resendSignupVerification('pending-token');

		const [url, options] = fetchMock.mock.calls[0];
		expect(String(url)).toMatch(/\/auths\/signup_verify\/resend$/);
		expect(options.headers.Authorization).toBe('Bearer pending-token');
	});
});
