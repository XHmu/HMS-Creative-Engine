// Lossless JSON parse/serialize: integer literals beyond Number.MAX_SAFE_INTEGER
// are preserved as BigInt on parse and re-emitted as bare number literals on
// serialize. Everything else behaves exactly like the native JSON functions, so
// safe integers stay plain numbers and nested structures/strings are untouched.
// Used by the candidate editor and import path so save→read never silently
// corrupts long IDs or numeric codes, and nested JSON strings are not re-parsed.

const MARK = '\uFFFE\u200BLOSSLESS_INT:';
const MARK_HEAD = MARK.length;
const MARK_MATCHER = new RegExp(
  '"' + MARK.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(-?\\d+)"',
  'g',
);

function isDigit(ch: string): boolean {
  return ch >= '0' && ch <= '9';
}

function reviveBigInt(value: unknown): unknown {
  if (typeof value === 'string') {
    if (value.length > MARK_HEAD && value.slice(0, MARK_HEAD) === MARK) {
      const digits = value.slice(MARK_HEAD);
      if (/^-?\d+$/.test(digits)) return BigInt(digits);
    }
    return value;
  }
  if (Array.isArray(value)) return value.map(reviveBigInt);
  if (value !== null && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(obj)) out[key] = reviveBigInt(obj[key]);
    return out;
  }
  return value;
}

export function parseLossless(text: string): any {
  const out: string[] = [];
  let i = 0;
  const n = text.length;
  let inStr = false;
  let esc = false;
  while (i < n) {
    const ch = text[i];
    if (inStr) {
      out.push(ch);
      if (esc) esc = false;
      else if (ch === '\\') esc = true;
      else if (ch === '"') inStr = false;
      i++;
      continue;
    }
    if (ch === '"') {
      inStr = true;
      out.push(ch);
      i++;
      continue;
    }
    if (ch === '-' || isDigit(ch)) {
      let j = i;
      if (text[j] === '-') j++;
      let hasDigits = false;
      while (j < n && isDigit(text[j])) {
        j++;
        hasDigits = true;
      }
      if (hasDigits && (j >= n || (text[j] !== '.' && text[j] !== 'e' && text[j] !== 'E'))) {
        const token = text.slice(i, j);
        if (!Number.isSafeInteger(Number(token))) {
          out.push('"' + MARK + token + '"');
          i = j;
          continue;
        }
      }
      out.push(text.slice(i, j));
      i = j;
      continue;
    }
    out.push(ch);
    i++;
  }
  return reviveBigInt(JSON.parse(out.join('')));
}

type Replacer = (this: unknown, key: string, value: unknown) => unknown;

const bigintReplacer: Replacer = function (_key, value) {
  return typeof value === 'bigint' ? MARK + value.toString() : value;
};

export function stringifyLossless(value: unknown, replacer?: unknown, space?: number): string {
  const indent = typeof replacer === 'number' ? replacer : space;
  const json = JSON.stringify(value, bigintReplacer, indent);
  if (typeof json !== 'string') return json;
  return json.replace(MARK_MATCHER, '$1');
}
