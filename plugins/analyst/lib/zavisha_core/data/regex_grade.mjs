// Deterministic regex grader with real JavaScript RegExp semantics.
// stdin : JSON [{id, pattern, flags, match, text}] or [{..., json}] (json is matched as JSON.stringify(json),
//         the native runner's tool_used input_match rule)
// stdout: JSON [{id, passed, explanation, error?}]
import { readFileSync } from "node:fs";

function grade(item) {
  const match = item.match ?? "contains";
  let flags = item.flags ?? "";
  let re;
  try {
    if (match.startsWith("count:") && !flags.includes("g")) flags += "g";
    re = new RegExp(item.pattern, flags);
  } catch (e) {
    return { id: item.id, passed: false, explanation: `invalid regex: ${e.message}`, error: true };
  }
  const text = "json" in item ? JSON.stringify(item.json) : String(item.text ?? "");
  if (match === "contains") {
    const ok = new RegExp(item.pattern, flags).test(text);
    return { id: item.id, passed: ok, explanation: ok ? `matched ${item.pattern}` : `pattern not found: ${item.pattern}` };
  }
  if (match === "not_contains") {
    const found = new RegExp(item.pattern, flags).test(text);
    return { id: item.id, passed: !found, explanation: found ? `pattern present: ${item.pattern}` : "pattern absent as expected" };
  }
  const m = /^count:(\d+)$/.exec(match);
  if (m) {
    const want = Number(m[1]);
    const got = [...text.matchAll(re)].length;
    return { id: item.id, passed: got === want, explanation: `found ${got} match(es), expected ${want}` };
  }
  return { id: item.id, passed: false, explanation: `unsupported match mode: ${match}`, error: true };
}

const items = JSON.parse(readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(items.map(grade)));
