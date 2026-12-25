"""
Everything that talks to Claude is in this file. Claude explains results; it never computes them.

Three ways to get the explanation:
  1. API    - set ANTHROPIC_API_KEY (Claude Console) and run normally.
  2. Paste  - no key needed: --prompt-out writes a prompt to paste into claude.ai, --reply reads the answer back.
  3. Offline - built-in wording from analyzer/offline.py, so the tool always works.
"""
import json
import os
import re
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-6")   # current names: docs.claude.com
MAX_FLAGS = 15


def parse_json(text):
    """Read JSON even if it comes wrapped in ``` fences or with a sentence before it."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("The reply did not contain JSON.")
    return json.loads(text[start:end + 1])


def ask(system, payload, max_tokens=8000):
    import anthropic
    client = anthropic.Anthropic()                            # reads ANTHROPIC_API_KEY
    reply = client.messages.create(model=MODEL, max_tokens=max_tokens, system=system,
                                   messages=[{"role": "user", "content": json.dumps(payload, indent=1)}])
    if reply.stop_reason == "max_tokens":
        raise ValueError("The reply was cut off. Raise max_tokens or lower MAX_FLAGS in llm.py.")
    return parse_json("".join(block.text for block in reply.content if block.type == "text"))


def build_payload(statement, result):
    """Only flags and ratios are sent, never the full spreadsheet."""
    ratios = {name: {int(y): round(float(v), 3) for y, v in row.items() if v == v}
              for name, row in result["ratios"].iterrows()}
    return {"COMPANY": statement.name, "YEARS": [int(y) for y in statement.years], "UNIT": f"USD {statement.unit_name}",
            "FLAGS": [{k: f[k] for k in ("id", "type", "severity", "year", "message")} for f in result["flags"][:MAX_FLAGS]],
            "DIAGNOSIS": [d["message"] for d in result["diagnosis"]], "RATIOS": ratios, "NOTES": result["notes"]}


def interpret(statement, result):
    payload = build_payload(statement, result)
    return check_reply(ask((PROMPTS / "flag_interpretation.md").read_text(encoding="utf-8"), payload), payload)


def write_prompt(statement, result, path):
    """For people without an API key: one file to paste into claude.ai."""
    system = (PROMPTS / "flag_interpretation.md").read_text(encoding="utf-8")
    Path(path).write_text(system + "\n\nINPUT\n" + json.dumps(build_payload(statement, result), indent=1), encoding="utf-8")


# ------------------------------------------------------------ guardrails
def numbers_in(text):
    """All figures in a text, ignoring flag ids like F03 and quarter names."""
    text = re.sub(r"\b[FQ]\d+\b", " ", text)
    return [m.replace(",", "") for m in re.findall(r"\d[\d,]*\.?\d*", text)]


def invented_numbers(reply, payload):
    """Every figure Claude writes must exist in the input. Returns the ones that do not."""
    allowed = {float(n.rstrip(".")) for n in numbers_in(json.dumps(payload)) if n.rstrip(".")}
    bad = []
    for n in numbers_in(json.dumps(reply)):
        n = n.rstrip(".")
        value, places = float(n), len(n.split(".")[1]) if "." in n else 0
        if value <= 10 and places == 0:                       # counts such as "2 years"
            continue
        # Accept a rounded copy of an input figure, or a ratio written as a percentage
        if not any(round(a, places) == value or round(a * 100, places) == value for a in allowed):
            bad.append(n)
    return sorted(set(bad))


def check_reply(reply, payload):
    """Refuse a reply with the wrong shape. Record unknown flags and invented numbers as warnings."""
    for key in ("flags", "overall_assessment", "top_3_priorities"):
        if key not in reply:
            raise ValueError(f"The reply has no '{key}'.")
    known = {f["id"]: f for f in payload["FLAGS"]}
    warnings = []
    unknown = [f.get("flag_ref") for f in reply["flags"] if f.get("flag_ref") not in known]
    if unknown:
        warnings.append(f"Refers to flags that do not exist: {unknown}")
    reply["flags"] = [f for f in reply["flags"] if f.get("flag_ref") in known]
    bad = invented_numbers({k: reply[k] for k in ("flags", "overall_assessment", "top_3_priorities")}, payload)
    if bad:
        warnings.append(f"Contains numbers that are not in the input: {', '.join(bad)}")
    reply["warnings"] = warnings
    return reply


# --------------------------------------------------------- label fallback
def map_labels(lines):
    """Ask Claude about labels the rules could not place. It may only pick a name from the same statement."""
    from analyzer.taxonomy import FOOTING, STATEMENT
    if not lines:
        return
    names = {k: s for k, s in STATEMENT.items() if k not in FOOTING}
    payload = {"STANDARD_NAMES": names,
               "LINES": [{"id": str(i), "statement": l.statement, "label": l.label, "current": l.key} for i, l in enumerate(lines)]}
    answer = ask((PROMPTS / "label_mapping.md").read_text(encoding="utf-8"), payload, 4000)
    for i, line in enumerate(lines):
        choice = answer.get(str(i))
        if choice in names and names[choice] == line.statement and choice != line.key and same_section(choice, line.key):
            line.key, line.how = choice, "claude"


def same_section(a, b):
    """A line may move only within its own section, so a wrong answer can never break a total."""
    from analyzer.taxonomy import FOOTING
    return any(a in parts and b in parts and parts[a] == parts[b] for parts in FOOTING.values())
