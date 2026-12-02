import json
import os
import subprocess

from PIL import Image

for line in open(os.environ["CIVEX_RECORDS"]):
    book = json.loads(line)["id"]
    subprocess.run(["civex", "file", "get", book, "cover", "--to", "cover"], check=True)
    picture = Image.open("cover")
    picture.thumbnail((200, 200))
    picture.save("thumbnail.png")
    subprocess.run(
        ["civex", "file", "put", book, "thumbnail", "thumbnail.png"], check=True
    )
