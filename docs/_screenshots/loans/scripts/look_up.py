import json
import os
import subprocess
import urllib.request

for line in open(os.environ["CIVEX_RECORDS"]):
    book = json.loads(line)
    isbn = book["fields"].get("isbn")
    if not isbn:
        continue
    url = f"https://openlibrary.org/isbn/{isbn}.json"
    with urllib.request.urlopen(url, timeout=20) as answer:
        found = json.load(answer)
    subprocess.run(
        [
            "civex",
            "records",
            "set",
            book["id"],
            f"publisher={(found.get('publishers') or [''])[0]}",
            f"year={found.get('publish_date', '')[-4:]}",
        ],
        check=True,
    )
