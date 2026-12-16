from pathlib import Path

import yaml

DATA = Path(__file__).parent / "mockdata"


def propose(line: dict, variance: float, round: int, note: str | None) -> dict:
    canned = yaml.safe_load((DATA / "triage.yaml").read_text())
    # The first code that isn't the routine contractual adjustment drives the answer.
    code = next((c for c in line["reason_codes"] if c != "CO-45"), "default")
    answers = canned.get(code, canned["default"])
    answer = answers[min(round - 1, len(answers) - 1)]  # a rejection moves to the next idea
    fields = {**line, "shortfall": -variance}
    rationale = answer["rationale"].format(**fields)
    if note:
        rationale += f" (Revised after reviewer note: \"{note}\")"
    return {"rationale": rationale, "letter": answer["letter"].format(**fields)}
