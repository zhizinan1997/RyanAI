import { describe, expect, it } from 'vitest';
import {
	applyResponseStreamEvent,
	buildOutputDisplayItems,
	type OutputItem
} from './structuredOutput';

const reasoning = { id: 'reasoning-1', type: 'reasoning', status: 'in_progress', summary: [] };

function reasoningRow(output: OutputItem[]) {
	const row = buildOutputDisplayItems(output).find(
		(item) => item.type === 'detail_single' && item.token.attributes.type === 'reasoning'
	);
	if (row?.type !== 'detail_single') throw new Error('Expected an expandable reasoning row');
	return row;
}

describe('streamed reasoning summaries', () => {
	it('updates the same row only when a summary point is complete', () => {
		const initial = reasoningRow([reasoning]);
		expect(initial.token).toMatchObject({ preview: '', text: '' });

		const delta = (output: OutputItem[], text: string) =>
			applyResponseStreamEvent(output, {
				type: 'response.reasoning_summary_text.delta',
				item_id: reasoning.id,
				summary_index: 0,
				delta: text
			});
		const partial = delta([reasoning], '正在核对');
		expect(reasoningRow(partial).token.preview).toBe('');

		const continued = delta(partial, '数据。正在比较');
		expect(reasoningRow(continued)).toMatchObject({
			id: initial.id,
			token: { preview: '正在核对数据。' }
		});
		expect(reasoningRow(partial).token.preview).toBe('');
		expect(reasoningRow(delta(continued, '方案。')).token.preview).toBe('正在比较方案。');
	});

	it('reads finalized points and keeps them across incomplete provider snapshots', () => {
		const first = applyResponseStreamEvent([reasoning], {
			type: 'response.reasoning_summary_text.done',
			item_id: reasoning.id,
			summary_index: 0,
			text: '先核对边界条件'
		});
		const next = applyResponseStreamEvent(first, {
			type: 'response.reasoning_summary_part.done',
			item_id: reasoning.id,
			summary_index: 1,
			part: { type: 'summary_text', text: '再比较两种方案' }
		});
		expect(reasoningRow(next).token).toMatchObject({
			preview: '再比较两种方案',
			attributes: { done: 'false' }
		});

		const finalized = applyResponseStreamEvent(next, {
			type: 'response.output_item.done',
			output_index: 0,
			item: { id: reasoning.id, type: 'reasoning', duration: 4 }
		});
		expect(reasoningRow(finalized).token.attributes.done).toBe('true');

		const snapshot = applyResponseStreamEvent(finalized, {
			type: 'response.completed',
			response: { output: [{ ...reasoning, status: 'completed' }] }
		});
		expect(reasoningRow(snapshot).token.text).toBe('> 先核对边界条件\n> \n> 再比较两种方案');
		expect(reasoningRow(snapshot).token.attributes.duration).toBe('4');
	});

	it('keeps the provider’s explicit final summary authoritative', () => {
		const output = applyResponseStreamEvent([{ ...reasoning, summary: '先前的摘要。' }], {
			type: 'response.completed',
			response: {
				output: [{ ...reasoning, status: 'completed', summary: '最终摘要。' }]
			}
		});
		expect(reasoningRow(output).token.text).toBe('> 最终摘要。');
	});

	it('leaves the live preview empty for older providers without an explicit summary', () => {
		const row = reasoningRow([
			{ ...reasoning, content: [{ type: 'reasoning_text', text: '旧版可展开的文本。' }] }
		]);
		expect(row.token).toMatchObject({ preview: '', text: '> 旧版可展开的文本。' });
	});

	it('can render an active reasoning item with null content and no summary yet', () => {
		const output = applyResponseStreamEvent([], {
			type: 'response.output_item.added',
			output_index: 0,
			item: { ...reasoning, content: null }
		});
		expect(reasoningRow(output).token).toMatchObject({
			preview: '',
			text: '',
			attributes: { done: 'false' }
		});
	});

	it('keeps the summary active when the provider announces an empty answer item', () => {
		const output = applyResponseStreamEvent([{ ...reasoning, summary: '正在比较方案。' }], {
			type: 'response.output_item.added',
			output_index: 1,
			item: { id: 'answer-1', type: 'message', status: 'in_progress', content: [] }
		});
		expect(reasoningRow(output).token).toMatchObject({
			preview: '正在比较方案。',
			attributes: { done: 'false' }
		});

		const answer = applyResponseStreamEvent(output, {
			type: 'response.output_text.delta',
			item_id: 'answer-1',
			content_index: 0,
			delta: '这里是正文。'
		});
		expect(reasoningRow(answer).token).toMatchObject({
			preview: '',
			attributes: { done: 'true' }
		});
	});

	it('shows only one reasoning row when completion adds an empty reasoning item with a new ID', () => {
		const output = applyResponseStreamEvent([{ ...reasoning, summary: '正在核对问题。' }], {
			type: 'response.completed',
			response: {
				output: [
					{ id: 'final-reasoning', type: 'reasoning', status: 'completed', summary: [] },
					{
						id: 'answer',
						type: 'message',
						content: [{ type: 'output_text', text: '这里是正文。' }]
					}
				]
			}
		});

		expect(buildOutputDisplayItems(output)).toMatchObject([
			{
				id: reasoningRow([reasoning]).id,
				token: { text: '> 正在核对问题。', preview: '', attributes: { done: 'true' } }
			},
			{ type: 'message', text: '这里是正文。' }
		]);
	});

	it('keeps previous points visible as the next reasoning item starts, then combines summaries', () => {
		const first = { ...reasoning, status: 'completed', summary: '先核对数据。' };
		const second = { ...reasoning, id: 'reasoning-2' };

		expect(buildOutputDisplayItems([first, second])).toMatchObject([
			{ token: { preview: '先核对数据。', attributes: { done: 'false' } } }
		]);
		expect(buildOutputDisplayItems([first, { ...second, summary: '再比较方案。' }])).toMatchObject([
			{
				token: {
					preview: '再比较方案。',
					text: '> 先核对数据。\n> \n> 再比较方案。'
				}
			}
		]);
	});

	it('gives reasoning its own disclosure while keeping consecutive tool calls grouped', () => {
		const output = [
			{ id: 'tool-1', type: 'function_call', name: 'inspect' },
			{ id: 'tool-2', type: 'function_call', name: 'compare' },
			reasoning
		];
		expect(buildOutputDisplayItems(output).map((item) => item.type)).toEqual([
			'detail_group',
			'detail_single'
		]);
		expect(reasoningRow(output).id).toBe(reasoningRow([reasoning]).id);
	});
});
