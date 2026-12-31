import csv
from pathlib import Path

from PIL import Image

Path("out/pictures").mkdir()
with open("in/records.csv") as books, open("out/thumbnails.csv", "w") as out:
    table = csv.writer(out)
    table.writerow(["id", "thumbnail"])
    for book in csv.DictReader(books):
        if not book["cover"]:
            continue
        picture = Image.open(Path("in/files", book["cover"]))
        picture.thumbnail((200, 200))
        name = f"{book['id']}.png"
        picture.save(Path("out/pictures", name))
        table.writerow([book["id"], name])
Path("out/thumbnails.types.csv").write_text("name,dtype\nid,string\nthumbnail,file\n")
