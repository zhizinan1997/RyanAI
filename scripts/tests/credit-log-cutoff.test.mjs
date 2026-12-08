import assert from 'node:assert/strict';
import test from 'node:test';
import { defaultCreditLogCutoff, parseCreditLogCutoff } from '../../src/lib/components/admin/Users/credit-log-cutoff.js';

// Run in separate Node processes with TZ=UTC, Asia/Shanghai and America/New_York.
test('defaults to the same local minute one calendar month ago, without mutating now', () => {
	const now = new Date(2024, 2, 31, 23, 48, 59);
	const cutoff = defaultCreditLogCutoff(now);
	assert.equal(cutoff, '2024-02-29T23:48');
	assert.equal(parseCreditLogCutoff(cutoff), new Date(2024, 1, 29, 23, 48).getTime() / 1000);
	assert.equal(now.getMonth(), 2);
	assert.equal(defaultCreditLogCutoff(new Date(2025, 2, 31, 0, 5)), '2025-02-28T00:05');
	assert.equal(defaultCreditLogCutoff(new Date(2025, 0, 1, 0, 1)), '2024-12-01T00:01');
});

test('custom cutoff uses the displayed local time and rejects normalized or invalid values', () => {
	assert.equal(parseCreditLogCutoff('2026-12-08T22:15'), new Date(2026, 11, 8, 22, 15).getTime() / 1000);
	for (const value of ['', '1960-01-01T00:05', '2025-02-29T05:06', '2024-04-31T11:05', '2024-01-01T24:00', '2024-01-01T15:45Z']) {
		assert.equal(parseCreditLogCutoff(value), null, value);
	}
});

test('rejects a non-existent spring-forward time', { skip: process.env.TZ !== 'America/New_York' }, () => {
	assert.equal(parseCreditLogCutoff('2026-03-08T02:30'), null);
	assert.equal(parseCreditLogCutoff('2026-03-08T03:30'), Date.UTC(2026, 2, 8, 7, 30) / 1000);
});
