import { describe, expect, it } from 'vitest';

import {
	creditLogAmount,
	describeCharge,
	describeCreditLog,
	formatCredit,
	formatCreditAmount,
	messageCreditCost,
	messageTokens
} from './credit';

const t = (key: string) => key;

describe('formatCredit', () => {
	it('drops trailing zeros and exponent forms', () => {
		expect(formatCredit('12.000000000000')).toBe('12');
		expect(formatCredit('0E-12')).toBe('0');
		expect(formatCredit('9.500000000000')).toBe('9.5');
		expect(formatCredit(0.1 + 0.2)).toBe('0.3');
		expect(formatCredit(-0)).toBe('0');
		expect(formatCredit('1234567.1234567')).toBe('1234567.123457');
	});
});

describe('creditLogAmount', () => {
	it('uses the recorded signed amount', () => {
		expect(creditLogAmount({ id: '1', credit: 5, created_at: 0, detail: { amount: 2 } })).toBe(2);
	});

	it('falls back to the price of older usage rows', () => {
		const log = { id: '1', credit: 5, created_at: 0, detail: { usage: { total_price: 1 } } };
		expect(creditLogAmount(log)).toBe(-1);
		expect(formatCreditAmount(creditLogAmount(log))).toBe('-1');
	});

	it('shows a plus sign for credits and no sign for zero', () => {
		expect(formatCreditAmount(3)).toBe('+3');
		expect(formatCreditAmount(0)).toBe('0');
		expect(formatCreditAmount(null)).toBe('- -');
	});
});

describe('describeCreditLog', () => {
	it('labels each kind of entry', () => {
		const base = { id: '1', credit: 0, created_at: 0 };
		expect(describeCreditLog({ ...base, detail: { kind: 'checkin' } }, t)).toBe('Daily Check-in');
		expect(describeCreditLog({ ...base, detail: { kind: 'admin_add' } }, t)).toBe(
			'Adjusted by administrator'
		);
		expect(
			describeCreditLog(
				{ ...base, detail: { kind: 'usage', refunded: true, usage: { is_empty_response: true } } },
				t
			)
		).toBe('Empty response, not charged');
		expect(
			describeCreditLog(
				{ ...base, detail: { kind: 'feature', usage: { features: ['web_search'] } } },
				t
			)
		).toBe('Web Search');
		expect(
			describeCreditLog({ ...base, detail: { kind: 'feature', usage: { features: ['other'] } } }, t)
		).toBe('Feature');
	});

	it('never shows an administrator name for older admin rows', () => {
		const log = {
			id: '1',
			credit: 10,
			created_at: 0,
			detail: { desc: 'updated by Alice', usage: {} }
		};
		expect(describeCreditLog(log, t)).toBe('Set by administrator');
	});
});

describe('messageTokens', () => {
	it('prefers the totals over all calls of a reply and reads cache and reasoning counts', () => {
		const tokens = messageTokens({
			input_tokens: 1200,
			output_tokens: 300,
			prompt_tokens: 700,
			completion_tokens: 100,
			total_tokens: 1500,
			prompt_tokens_details: { cached_tokens: 512 },
			completion_tokens_details: { reasoning_tokens: 64 },
			cost_detail: { is_calculate: false }
		});
		expect(tokens).toEqual({
			input: 1200,
			output: 300,
			total: 1500,
			cached: 512,
			cacheWrite: null,
			reasoning: 64,
			estimated: false
		});
	});

	it('adds up a missing total and flags estimated counts', () => {
		const tokens = messageTokens({
			prompt_tokens: 11,
			completion_tokens: 7,
			cache_read_input_tokens: 4,
			cache_creation_input_tokens: 2,
			cost_detail: { is_calculate: true }
		});
		expect([tokens.total, tokens.cached, tokens.cacheWrite, tokens.estimated]).toEqual([
			18,
			4,
			2,
			true
		]);
		expect(messageTokens(undefined).total).toBeNull();
	});
});

describe('messageCreditCost', () => {
	it('reads the recorded cost and is null when billing recorded none', () => {
		expect(messageCreditCost({ total_cost: 1.5 })).toBe(1.5);
		expect(messageCreditCost({ total_cost: 0 })).toBe(0);
		expect(messageCreditCost({ prompt_tokens: 3 })).toBeNull();
	});
});

describe('describeCharge', () => {
	const base = { id: '1', credit: 0, created_at: 0 };

	it('explains a model call by its call price and custom fees', () => {
		const line = describeCharge(
			{
				...base,
				detail: {
					kind: 'usage',
					amount: -1.2,
					api_params: { model: { id: 'gpt', name: 'GPT' } },
					usage: { call_price: 1, custom_fee_detail: { vision: 0.2 } }
				}
			},
			t
		);
		expect(line).toEqual({
			label: 'GPT',
			amount: 1.2,
			notes: ['Per call {{price}}', 'vision +0.2']
		});
	});

	it('shows refunds and feature charges', () => {
		const refunded = describeCharge(
			{
				...base,
				detail: { kind: 'usage', amount: 0, refunded: true, usage: { is_empty_response: true } }
			},
			t
		);
		expect(refunded).toEqual({
			label: 'Model call',
			amount: 0,
			notes: ['Empty response, not charged']
		});
		const feature = describeCharge(
			{ ...base, detail: { kind: 'feature', amount: -0.5, usage: { features: ['web_search'] } } },
			t
		);
		expect([feature.label, feature.amount]).toEqual(['Web Search', 0.5]);
	});
});
