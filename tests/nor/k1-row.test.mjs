import test from 'node:test';
import assert from 'node:assert/strict';
import { parseRow } from './k1-row.mjs';

test('accepts the expected rows (point and comma decimals)', () => {
  assert.equal(parseRow('1 kg bein', 'kg', 'bein'), 1);
  assert.equal(parseRow('1.5 kg bein', 'kg', 'bein'), 1.5);
  assert.equal(parseRow('1,5 kg bein', 'kg', 'bein'), 1.5);
  assert.equal(parseRow('4 kg kjøtt', 'kg', 'kjøtt'), 4);
});
test('wrong unit, wrong amount or missing parts do not yield the expected 1 kg', () => {
  assert.notEqual(parseRow('1 g bein', 'kg', 'bein'), 1);
  assert.ok(Number.isNaN(parseRow('1 g bein', 'kg', 'bein')));
  assert.notEqual(parseRow('2,1 kg bein', 'kg', 'bein'), 1);
  assert.equal(parseRow('2,1 kg bein', 'kg', 'bein'), 2.1);
  assert.ok(Number.isNaN(parseRow('1 bein', 'kg', 'bein')));
  assert.ok(Number.isNaN(parseRow('1 kg', 'kg', 'bein')));
});
