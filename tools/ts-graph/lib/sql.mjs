import { Node, SyntaxKind } from "ts-morph";

// Calls whose first argument (or tagged template) is SQL text: Prisma's $queryRaw family, umami's
// rawQuery, pg/mysql `query`, knex `raw`, and `sql` template tags. Only text that starts like SQL
// counts, so `query("users")` of some other API is not a row.
const SQL_CALLEES = new Set([
  "rawQuery", "query", "execute", "raw", "sql",
  "$queryRaw", "$executeRaw", "$queryRawUnsafe", "$executeRawUnsafe",
]);
const SQL_START = /^[\s(]*(select|insert|update|delete|with|merge|create|alter|drop|truncate|replace)\b/i;
const FUNCTION_KINDS = new Set(["function", "method", "constructor", "accessor", "variable"]);
const MAX_HOLE_TEXT = 200;
const MAX_CALLEE_TEXT = 120;

function name(expr) {
  if (Node.isIdentifier(expr)) return expr.getText();
  if (Node.isPropertyAccessExpression(expr)) return expr.getName();
  return null;
}

/** The literal text of a string or template, split at its `${...}` holes; null for anything else. */
function pieces(node) {
  if (!node) return null;
  if (Node.isStringLiteral(node) || Node.isNoSubstitutionTemplateLiteral(node)) {
    return { parts: [node.getLiteralValue()], holes: [] };
  }
  if (Node.isTemplateExpression(node)) {
    const spans = node.getTemplateSpans();
    return {
      parts: [node.getHead().getLiteralText(), ...spans.map((s) => s.getLiteral().getLiteralText())],
      holes: spans.map((s) => s.getExpression().getText().replace(/\s+/g, " ").slice(0, MAX_HOLE_TEXT)),
    };
  }
  return null;
}

function sqlOf(node) {
  if (Node.isCallExpression(node)) {
    const callee = node.getExpression();
    return SQL_CALLEES.has(name(callee)) ? { callee, text: pieces(node.getArguments()[0]) } : null;
  }
  if (Node.isTaggedTemplateExpression(node)) {
    const tag = node.getTag();
    return SQL_CALLEES.has(name(tag)) ? { callee: tag, text: pieces(node.getTemplate()) } : null;
  }
  return null;
}

/**
 * `sql.jsonl` rows: each SQL string a repository function passes to a known call, with the
 * innermost symbol around it. The text is not parsed here: `parts` are the literal pieces and
 * `holes` the expressions between them, as written.
 * @param {{row: object, node: import("ts-morph").Node}[]} symbols
 */
export function sqlRows(symbols) {
  const found = new Map(); // call position → {width, out}
  for (const { row, node } of symbols) {
    if (!FUNCTION_KINDS.has(row.kind)) continue;
    const width = node.getWidth();
    const candidates = [
      ...node.getDescendantsOfKind(SyntaxKind.CallExpression),
      ...node.getDescendantsOfKind(SyntaxKind.TaggedTemplateExpression),
    ];
    for (const call of candidates) {
      const sql = sqlOf(call);
      if (!sql?.text || !SQL_START.test(sql.text.parts.join(" "))) continue;
      const key = `${row.file}:${call.getStart()}`;
      const seen = found.get(key);
      if (seen && seen.width <= width) continue; // a nested function's call is its own
      found.set(key, {
        width,
        out: {
          symbol: row.id,
          file: row.file,
          line: call.getStartLineNumber(),
          callee: sql.callee.getText().replace(/\s+/g, " ").slice(0, MAX_CALLEE_TEXT),
          parts: sql.text.parts,
          holes: sql.text.holes,
        },
      });
    }
  }
  return [...found.values()].map((v) => v.out).sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line);
}
