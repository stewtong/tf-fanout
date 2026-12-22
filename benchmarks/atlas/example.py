"""Offline illustration with invented source files, replies and two mandatory checks."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from shared.broker import Broker, digest
from shared.paired import strict


def run():
    with TemporaryDirectory() as tmp:
        files = {}
        for name, text in [("clock.py", "delay = 3"), ("units.py", "unit = 'seconds'")]:
            key = digest(text)
            path = Path(tmp) / key[:2] / key
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(text.encode())
            files[name] = key
        b = Broker("What is the delay, including its unit?", files, Path(tmp))
        sel = b.select(lambda stage, prompt: '{"terms":["delay","unit"],"verify":[0,1]}')
        jobs = b.jobs(sel)
        findings = []
        for i, group in enumerate(sel["groups"]):
            quote = b._text(group[0])
            reply = dict(answer=quote, evidence=[dict(source="S1", quote=quote)])
            findings.append(b.audit(sel, i, json.dumps(reply)))
        if len(jobs) != 2 or any(x["finding"] is None for x in findings):
            raise RuntimeError("Expected two verified synthetic findings")
        print("Synthetic demonstration. The final replies are scripted.")
        for title, readers, reply in [("Solo", None, "3"), ("With readers", findings, "3 seconds")]:

            def ask(stage, prompt):
                if stage == "inspect":
                    return '{"terms":["delay"],"verify":[0]}'
                return reply

            answer, trace = b.answer(sel, readers, False, ask)
            checks = ["3" in answer, "seconds" in answer]
            print(f"{title}: {answer!r}, criteria {sum(checks)}/2, strict pass {strict(checks)}")


if __name__ == "__main__":
    run()
