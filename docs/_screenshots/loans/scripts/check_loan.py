import csv
import datetime

today = datetime.date.today().isoformat()
with open("in/records.csv") as loans, open("out/warnings.txt", "w") as warnings:
    for loan in csv.DictReader(loans):
        if loan["returned"] and not loan["due"]:
            print(
                loan["borrower"], "returned it, but it has no due date", file=warnings
            )
        elif loan["due"] and not loan["returned"] and loan["due"] < today:
            print(loan["borrower"], "is overdue since", loan["due"], file=warnings)
