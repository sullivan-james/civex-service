import csv
import datetime
import json
import os
import subprocess

today = datetime.date.today().isoformat()
with open("overdue.csv", "w", newline="") as out:
    sheet = csv.writer(out)
    sheet.writerow(["Borrower", "Due"])
    for line in open(os.environ["CIVEX_RECORDS"]):
        f = json.loads(line)["fields"]
        if f.get("due") and not f.get("returned") and f["due"] < today:
            sheet.writerow([f.get("borrower"), f["due"]])
subprocess.run(["civex", "artifact", "upload", "overdue", "overdue.csv"], check=True)
