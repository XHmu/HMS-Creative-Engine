// Run: node --experimental-strip-types tests/test_lossless_json.mjs
// Validates frontend/src/losslessJson.ts round-trips big integers, nested JSON
// strings and nested structures exactly, fails loudly on malformed input, and
// leaves safe integers as plain numbers (so existing equality logic is intact).
import assert from 'node:assert/strict';
import {parseLossless, stringifyLossless} from '../frontend/src/losslessJson.ts';

const BIG = 9007199254740993n;
const BIG2 = 9223372036854775807n; // 2^63-1

function roundtrip(value, indent) {
  return parseLossless(stringifyLossless(value, indent));
}

// 1. big integer scalar survives parse and re-serialize with exact digits.
const src1 = '{"long_id":' + BIG + ',"nested":{"code":' + BIG2 + '},"list":[' + BIG + ',' + (BIG + 1n) + ']}';
const parsed1 = parseLossless(src1);
assert.equal(parsed1.long_id, BIG);
assert.equal(parsed1.nested.code, BIG2);
assert.deepEqual(parsed1.list, [BIG, BIG + 1n]);
assert.equal(stringifyLossless(parsed1), src1);
assert.equal(typeof parsed1.long_id, 'bigint');

// 2. safe integers stay plain numbers (not BigInt), so existing behavior holds.
const parsed2 = parseLossless('{"a":1,"b":-5,"c":9007199254740991}');
assert.equal(typeof parsed2.a, 'number');
assert.equal(typeof parsed2.c, 'number'); // exactly MAX_SAFE_INTEGER
assert.equal(parsed2.c, 9007199254740991);

// 3. nested JSON string value stays a string on round-trip (no re-parse).
const withJsonString = {json_string: '{"a":1,"b":[2,3]}', obj: {a: {b: [1, {c: 'x'}]}}};
const rt3 = roundtrip(withJsonString, 2);
assert.equal(typeof rt3.json_string, 'string');
assert.equal(rt3.json_string, '{"a":1,"b":[2,3]}');
assert.deepEqual(rt3.obj, {a: {b: [1, {c: 'x'}]}});

// 4. mixed array with bigint + nested JSON string.
const mixed = [{x: BIG}, '{"y":2}', BIG];
assert.deepEqual(roundtrip(mixed), mixed);

// 5. unicode and escapes are preserved.
const unicode = {label: '嵌套「JSON」字符串', esc: 'a"b\\c'};
assert.equal(parseLossless(stringifyLossless(unicode)).label, unicode.label);
assert.equal(parseLossless(stringifyLossless(unicode)).esc, 'a"b\\c');

// 6. fail loud on malformed JSON instead of silently producing partial data.
assert.throws(() => parseLossless('{"a":1, broken}'), SyntaxError);
assert.throws(() => parseLossless('{'), SyntaxError);

// 7. bigint inside a string literal must NOT be converted (digits in strings untouched).
const parsed7 = parseLossless('{"text":"' + BIG + '","num":' + BIG + '}');
assert.equal(typeof parsed7.text, 'string');
assert.equal(parsed7.text, BIG.toString());
assert.equal(typeof parsed7.num, 'bigint');
assert.equal(parsed7.num, BIG);

// 8. float literals beyond precision are left as native numbers (only integers protected).
const parsed8 = parseLossless('{"f":1.5,"e":1e20}');
assert.equal(typeof parsed8.f, 'number');
assert.equal(typeof parsed8.e, 'number');

console.log('losslessJson tests: all passed');
