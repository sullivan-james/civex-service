import csv
import json
import urllib.request
from pathlib import Path

with open("in/records.csv") as books, open("out/found.csv", "w") as out:
    table = csv.writer(out)
    table.writerow(["id", "publisher", "year"])
    for book in csv.DictReader(books):
        if not book["isbn"]:
            continue
        url = f"https://openlibrary.org/isbn/{book['isbn']}.json"
        with urllib.request.urlopen(url, timeout=20) as answer:
            found = json.load(answer)
        publisher = (found.get("publishers") or [""])[0]
        table.writerow([book["id"], publisher, found.get("publish_date", "")[-4:]])
Path("out/found.types.csv").write_text(
    "name,dtype\nid,string\npublisher,string\nyear,string\n"
)
