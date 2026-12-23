import csv
import datetime
from pathlib import Path

today = datetime.date.today().isoformat()
with open("in/records.csv") as loans, open("out/overdue.csv", "w") as out:
    sheet = csv.writer(out)
    sheet.writerow(["Borrower", "Due"])
    for loan in csv.DictReader(loans):
        if loan["due"] and not loan["returned"] and loan["due"] < today:
            sheet.writerow([loan["borrower"], loan["due"]])
Path("out/overdue.types.csv").write_text("name,dtype\nBorrower,string\nDue,date\n")
