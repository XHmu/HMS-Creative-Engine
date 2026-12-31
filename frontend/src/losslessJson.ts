// Lossless JSON parse/serialize: integer literals beyond Number.MAX_SAFE_INTEGER
// are preserved as BigInt on parse and re-emitted as bare number literals on
// serialize. Everything else behaves exactly like the native JSON functions, so
// safe integers stay plain numbers and nested structures/strings are untouched.
// Used by the candidate editor and import path so save→read never silently
// corrupts long IDs or numeric codes, and nested JSON strings are not re-parsed.
//
// Robustness notes (HMS-WORKFLOW-003):
// - parseLossless is a hand-written recursive-descent parser over the source
//   text. It never injects sentinel strings and never runs a regex over
//   serialized output, so user data that happens to resemble an internal
//   marker is never rewritten, and keys / string contents are never touched.
// - Integer literals outside the safe-integer range become BigInt; float
//   literals stay numbers (matching native JSON). A float literal that
//   overflows to Infinity cannot be represented losslessly, so we fail loud.
// - stringifyLossless walks the value tree and emits BigInt as bare digits;
//   per-token string/number escaping is delegated to native JSON.stringify so
//   escaping rules stay identical to the platform.

const JSON_NUMBER_RE = /^-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?$/;
const FLOAT_CHARS_RE = /[.eE]/;

/** A JSON number whose exact spelling cannot be represented by JavaScript Number. */
export class LosslessNumber {
  readonly raw: string;
  constructor(raw: string) { this.raw = raw; }
  valueOf(): number { return Number(this.raw); }
  toString(): string { return this.raw; }
}

class JsonParser {
  private pos = 0;
  private readonly src: string;
  constructor(src: string) {
    this.src = src;
  }

  private eof(): boolean {
    return this.pos >= this.src.length;
  }

  private peek(): string {
    return this.src[this.pos];
  }

  private skipWs(): void {
    while (!this.eof()) {
      const ch = this.src[this.pos];
      if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r') this.pos++;
      else break;
    }
  }

  parse(): unknown {
    this.skipWs();
    const value = this.parseValue();
    this.skipWs();
    if (!this.eof()) throw new SyntaxError('Unexpected trailing characters in JSON');
    return value;
  }

  private parseValue(): unknown {
    this.skipWs();
    if (this.eof()) throw new SyntaxError('Unexpected end of JSON input');
    const ch = this.src[this.pos];
    if (ch === '{') return this.parseObject();
    if (ch === '[') return this.parseArray();
    if (ch === '"') return this.parseString();
    if (ch === '-' || (ch >= '0' && ch <= '9')) return this.parseNumber();
    if (this.src.startsWith('true', this.pos)) { this.pos += 4; return true; }
    if (this.src.startsWith('false', this.pos)) { this.pos += 5; return false; }
    if (this.src.startsWith('null', this.pos)) { this.pos += 4; return null; }
    throw new SyntaxError(`Unexpected token ${JSON.stringify(ch)} in JSON`);
  }

  private parseObject(): Record<string, unknown> {
    this.pos++; // '{'
    const out: Record<string, unknown> = {};
    this.skipWs();
    if (this.peek() === '}') { this.pos++; return out; }
    for (;;) {
      this.skipWs();
      if (this.peek() !== '"') throw new SyntaxError("Expected string key in JSON object");
      const key = this.parseString();
      if (Object.prototype.hasOwnProperty.call(out, key)) {
        throw new SyntaxError(`Duplicate JSON object key: ${key}`);
      }
      this.skipWs();
      if (this.peek() !== ':') throw new SyntaxError("Expected ':' after property name in JSON");
      this.pos++;
      out[key] = this.parseValue();
      this.skipWs();
      const ch = this.peek();
      if (ch === ',') { this.pos++; continue; }
      if (ch === '}') { this.pos++; return out; }
      throw new SyntaxError("Expected ',' or '}' in JSON object");
    }
  }

  private parseArray(): unknown[] {
    this.pos++; // '['
    const out: unknown[] = [];
    this.skipWs();
    if (this.peek() === ']') { this.pos++; return out; }
    for (;;) {
      out.push(this.parseValue());
      this.skipWs();
      const ch = this.peek();
      if (ch === ',') { this.pos++; continue; }
      if (ch === ']') { this.pos++; return out; }
      throw new SyntaxError("Expected ',' or ']' in JSON array");
    }
  }

  private parseString(): string {
    const start = this.pos;
    this.pos++; // opening quote
    while (!this.eof()) {
      const ch = this.src[this.pos];
      if (ch === '\\') { this.pos += 2; continue; }
      this.pos++;
      if (ch === '"') {
        // Native parse of the quoted token gives correct escape handling.
        return JSON.parse(this.src.slice(start, this.pos)) as string;
      }
    }
    throw new SyntaxError('Unterminated string in JSON');
  }

  private parseNumber(): number | bigint | LosslessNumber {
    const start = this.pos;
    if (this.peek() === '-') this.pos++;
    while (!this.eof()) {
      const ch = this.src[this.pos];
      if ((ch >= '0' && ch <= '9') || ch === '.' || ch === 'e' || ch === 'E' || ch === '+' || ch === '-') {
        this.pos++;
      } else break;
    }
    const token = this.src.slice(start, this.pos);
    if (!JSON_NUMBER_RE.test(token)) {
      throw new SyntaxError(`Unexpected number in JSON: ${token}`);
    }
    if (FLOAT_CHARS_RE.test(token)) {
      const asNumber = Number(token);
      if (!Number.isFinite(asNumber)) {
        throw new RangeError(`JSON number literal cannot be represented losslessly: ${token}`);
      }
      // Preserve non-zero underflow (for example 1e-400) instead of silently
      // turning it into zero. Also preserve decimal spellings of integers that
      // exceed the safe integer range, such as 9007199254740993.0.
      if (asNumber === 0 && /[1-9]/.test(token)) return new LosslessNumber(token);
      const normalized = token.replace(/[.eE][+-]?\d+$/, '').replace('.', '');
      const isIntegerValued = Number(token) % 1 === 0 && /^[+-]?\d+$/.test(normalized);
      const explicitZeroFraction = /^-?\d+\.0+$/.test(token);
      if (explicitZeroFraction && isIntegerValued && Math.abs(asNumber) > Number.MAX_SAFE_INTEGER) {
        return new LosslessNumber(token);
      }
      return asNumber;
    }
    const asNumber = Number(token);
    return Number.isSafeInteger(asNumber) ? asNumber : BigInt(token);
  }
}

export function parseLossless(text: string): any {
  return new JsonParser(text).parse();
}

function isObjectLike(value: unknown): value is object {
  return value !== null && typeof value === 'object';
}

function writeValue(
  value: unknown,
  out: string[],
  indent: string,
  depth: number,
  seen: WeakSet<object>,
): void {
  if (isObjectLike(value) && typeof (value as { toJSON?: unknown }).toJSON === 'function') {
    value = (value as { toJSON: () => unknown }).toJSON();
  }
  if (value === null) { out.push('null'); return; }
  if (value instanceof LosslessNumber) { out.push(value.raw); return; }
  const t = typeof value;
  if (t === 'bigint') { out.push((value as bigint).toString()); return; }
  if (t === 'string') { out.push(JSON.stringify(value as string)); return; }
  if (t === 'number') { out.push(JSON.stringify(value as number)); return; } // NaN/Infinity -> null, like native
  if (t === 'boolean') { out.push(value ? 'true' : 'false'); return; }
  if (t === 'undefined' || t === 'function' || t === 'symbol') { out.push('null'); return; }

  const obj = value as object;
  if (seen.has(obj)) throw new TypeError('Converting circular structure to JSON');
  seen.add(obj);
  const childDepth = indent ? depth + 1 : 0;
  const pad = indent ? '\n' + indent.repeat(childDepth) : '';
  const closePad = indent ? '\n' + indent.repeat(depth) : '';

  if (Array.isArray(value)) {
    if (value.length === 0) { out.push('[]'); seen.delete(obj); return; }
    out.push('[');
    for (let i = 0; i < value.length; i++) {
      if (i > 0) out.push(',');
      out.push(pad);
      const item = value[i];
      if (item === undefined || typeof item === 'function' || typeof item === 'symbol') {
        out.push('null');
      } else {
        writeValue(item, out, indent, childDepth, seen);
      }
    }
    out.push(closePad);
    out.push(']');
  } else {
    const keys = Object.keys(obj);
    if (keys.length === 0) { out.push('{}'); seen.delete(obj); return; }
    out.push('{');
    let first = true;
    for (const key of keys) {
      const v = (obj as Record<string, unknown>)[key];
      if (v === undefined || typeof v === 'function' || typeof v === 'symbol') continue;
      if (!first) out.push(',');
      first = false;
      out.push(pad);
      out.push(JSON.stringify(key));
      out.push(':');
      if (indent) out.push(' ');
      writeValue(v, out, indent, childDepth, seen);
    }
    out.push(closePad);
    out.push('}');
  }
  seen.delete(obj);
}

export function stringifyLossless(value: unknown, replacer?: unknown, space?: number): string {
  if (value === undefined) return undefined as unknown as string;
  const indent = typeof replacer === 'number' ? replacer : space;
  const indentStr =
    typeof indent === 'number' && indent > 0 ? ' '.repeat(Math.min(indent, 10)) : '';
  const out: string[] = [];
  writeValue(value, out, indentStr, 0, new WeakSet());
  return out.join('');
}
