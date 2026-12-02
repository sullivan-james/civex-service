import datetime
import json
import os
import subprocess

today = datetime.date.today().isoformat()
for line in open(os.environ["CIVEX_RECORDS"]):
    loan = json.loads(line)
    f = loan["fields"]
    if f.get("returned") and not f.get("due"):
        note = "Returned, but it has no due date"
    elif f.get("due") and not f.get("returned") and f["due"] < today:
        note = f"Overdue since {f['due']}"
    else:
        continue
    subprocess.run(["civex", "warn", note, "--record", loan["id"]], check=True)
