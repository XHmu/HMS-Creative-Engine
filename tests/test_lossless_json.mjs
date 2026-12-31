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

// Decimal precision and tiny non-zero values must not be rounded or flushed to zero.
const preciseDecimal = parseLossless('{"x":9007199254740993.0,"tiny":1e-400}');
assert.equal(preciseDecimal.x.raw, '9007199254740993.0');
assert.equal(preciseDecimal.tiny.raw, '1e-400');
assert.equal(stringifyLossless(preciseDecimal), '{"x":9007199254740993.0,"tiny":1e-400}');
assert.throws(() => parseLossless('{"x":1,"x":2}'), /Duplicate JSON object key/);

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

// ---- HMS-WORKFLOW-003 robustness regressions ----
const MARK = '\uFFFE\u200BLOSSLESS_INT:';

// 9. decimals and scientific notation round-trip with values preserved.
//    Literals carrying an exponent/decimal parse as numbers; an integer-valued
//    float beyond the safe range (e.g. 1e20) stringifies as bare digits and
//    re-parses as BigInt -- numerically identical, matching the old behavior.
const floats = {a: 1.5, b: 0.1, c: 1e3, d: 1.23e-4, e: -0.5, f: 1e20, g: -1.23E-4};
{
  const s = stringifyLossless(floats);
  const back = parseLossless(s);
  for (const k of Object.keys(floats)) {
    assert.ok(back[k] == floats[k], 'value mismatch for ' + k); // numeric equality
    assert.ok(typeof back[k] === 'number' || typeof back[k] === 'bigint');
  }
  assert.equal(parseLossless('1.23E-4'), 1.23e-4); // exponent literal stays a number
  assert.equal(typeof parseLossless('1e20'), 'number');
}

// 10. overflow float literals fail loud instead of silently becoming Infinity.
for (const bad of ['1e309', '-1e400', '1e400', '1E400']) {
  assert.throws(() => parseLossless('{"x":' + bad + '}'));
  assert.throws(() => parseLossless(bad));
}
// sanity: a finite-but-large float near the boundary still parses as a number.
assert.equal(typeof parseLossless('1.7e308'), 'number');
assert.ok(Number.isFinite(parseLossless('1.7e308')));

// 11. malformed number tokens fail loud (consistent with native JSON.parse).
for (const bad of ['1.', '.5', '1e', '+1', '01', '1..2', '1e+-2', '--1']) {
  assert.throws(() => parseLossless(bad), 'expected throw for: ' + bad);
}

// 12. huge integers (well beyond safe range) survive as BigInt, exact digits.
{
  const hugeTok = '1' + '0'.repeat(400); // 10^400
  const huge = parseLossless('{"x":' + hugeTok + '}');
  assert.equal(typeof huge.x, 'bigint');
  assert.equal(huge.x.toString(), hugeTok);
  assert.equal(stringifyLossless(huge), '{"x":' + hugeTok + '}');
  const negHuge = '-' + '9'.repeat(300);
  assert.equal(parseLossless(negHuge).toString(), negHuge);
  // exactly MAX_SAFE_INTEGER + 1 must be BigInt, not a rounded number.
  assert.equal(typeof parseLossless('9007199254740993'), 'bigint');
  assert.equal(parseLossless('9007199254740993').toString(), '9007199254740993');
}

// 13. -0 stays a plain number (not coerced to BigInt), preserving sign bit on parse.
{
  const z = parseLossless('{"x":-0}');
  assert.equal(typeof z.x, 'number');
  assert.ok(Object.is(z.x, -0));
}

// 14. string values that resemble the old internal marker are preserved verbatim
//     (must NOT be revived into BigInt) and survive a full round-trip.
{
  const text = '{"x":"' + MARK + '123","y":"' + MARK + '-456","num":789}';
  const parsed = parseLossless(text);
  assert.equal(typeof parsed.x, 'string');
  assert.equal(parsed.x, MARK + '123');
  assert.equal(typeof parsed.y, 'string');
  assert.equal(parsed.y, MARK + '-456');
  assert.equal(typeof parsed.num, 'number');
  assert.equal(stringifyLossless(parsed), text);
}

// 15. special field names (quote, backslash, unicode, mark-like key) survive.
{
  const specialKeys = ['a"b', 'a\\b', '键名', '名\t字', 'emoji\u{1F600}', MARK + '789'];
  for (const k of specialKeys) {
    const obj = {};
    obj[k] = 1;
    const s = stringifyLossless(obj);
    JSON.parse(s); // must remain valid JSON (the old regex corrupted mark-like keys)
    const back = parseLossless(s);
    assert.equal(Object.keys(back).length, 1, 'key preserved for: ' + k);
    assert.equal(Object.keys(back)[0], k);
    assert.equal(back[k], 1);
  }
  // parse raw escaped text directly, not only our own serializer output.
  const raw = '{"a\\"b":1,"a\\\\b":2,"\\u952e":3}';
  const parsed = parseLossless(raw);
  assert.equal(parsed['a"b'], 1);
  assert.equal(parsed['a\\b'], 2);
  assert.equal(parsed['键'], 3);
}

// 16. the custom serializer matches native JSON.stringify for non-BigInt data,
//     including indentation passed either as the 2nd or 3rd argument.
{
  const sample = {a: 1, b: [2, {c: 3}], d: 'x', e: null, f: true, empty: {}, list: []};
  const nativeCompact = JSON.stringify(sample);
  const nativeIndent = JSON.stringify(sample, null, 2);
  assert.equal(stringifyLossless(sample), nativeCompact);
  assert.equal(stringifyLossless(sample, null, 2), nativeIndent);
  assert.equal(stringifyLossless(sample, 2), nativeIndent); // back-compat: indent as 2nd arg
  // BigInt values interleave with native output without breaking JSON validity.
  const big = 9007199254740993n;
  const mixed = {id: big, list: [big, 2, 'x'], nested: {code: -12345678901234567890n}};
  const s = stringifyLossless(mixed, null, 2);
  const back = parseLossless(s);
  assert.deepEqual(back, mixed);
  JSON.parse(s); // native parser accepts the emitted text (bare bigint literals)
}

console.log('losslessJson tests: all passed');
