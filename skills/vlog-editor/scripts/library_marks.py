import json
import unicodedata

PICTURE = ("people", "subject", "shot_scale", "lens", "sharpness")
RATING = ("highlight", "reason")
MARKS = PICTURE + RATING
LABELS = ("relative_path", "tags", "events", "quality", "place", "uncertainty")
CHANNELS = ("visual", "sound", "transcript")


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def index_text(row):
    fields = LABELS + CHANNELS + MARKS
    return normalize(" ".join(json.dumps(row[k], ensure_ascii=False) for k in fields if k in row))


def channel(row):
    if "start" not in row:
        return "photo"
    return "+".join(k for k in CHANNELS if k in row)
