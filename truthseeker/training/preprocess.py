"""
Text cleaning shared by training and inference.

Both sides must clean text in exactly the same way, so there is one function and
both import it.

News datasets are full of clues that reveal the source of an article instead of
what it says: Reuters datelines, "- Breitbart" at the end of a title, photo
credits, or apostrophes that one scraper removed and another kept. A model that
learns those clues scores very well on its own test set and fails elsewhere, so
they are removed here.
"""

import re
import unicodedata

# "WASHINGTON (Reuters) - ", "PARIS, France (AFP) - "
_WIRE_DATELINE = re.compile(
    r"^.{0,80}?\((?:reuters|ap|afp|upi)\)\s*[-\u2013\u2014:]*\s*", re.I | re.S)
# "WASHINGTON  -  Text starts here"
_CAPS_DATELINE = re.compile(r"^\s*[A-Z][A-Z .,/'()]{2,50}\s+[-\u2013\u2014]{1,2}\s+(?=\S)")
# "Some headline - The New York Times"
_TITLE_SUFFIX = re.compile(
    r"\s[-\u2013\u2014|]\s*(?:the new york times|breitbart(?: news)?|reuters|cnn|the guardian|"
    r"the washington post|washington post|fox news|infowars|the onion)\b\.?", re.I)
# Names of publishers and image agencies anywhere in the text
_OUTLETS = re.compile(
    r"\b(?:thomson reuters|reuters|breitbart(?: news)?|(?:the )?new york times|nytimes(?:\.com)?|"
    r"associated press|agence france[- ]presse|21st century wire|21wire|infowars|zero ?hedge|"
    r"getty images|getty|shutterstock|wikimedia commons|flickr|daily caller|the onion)\b", re.I)
# "Featured image via ...", "(VIDEO)", "[WATCH]"
_FEATURED = re.compile(
    r"\bfeatured? (?:image|photo)\b[^\n]{0,90}"
    r"|\b(?:image|photo|screenshot)s?\s+(?:via|by|courtesy(?: of)?|credit)\b[^.\n]{0,80}", re.I)
_MEDIA_TAG = re.compile(r"[\(\[]\s*(?:video|videos|image|images|photo|photos|tweet|tweets|screenshots?|watch|details|audio|graphic)[^)\]]{0,25}[\)\]]", re.I)
_URL = re.compile(r"https?://\S+|www\.\S+|pic\.twitter\.com/\S+|\b\S+\.(?:com|org|net)/\S*", re.I)


def clean_text(text) -> str:
    """Return lowercase text without links, markup or clues about the publisher."""
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _URL.sub(" ", text)
    text = _WIRE_DATELINE.sub("", text)
    text = _CAPS_DATELINE.sub("", text)
    text = _TITLE_SUFFIX.sub(" ", text)
    text = _FEATURED.sub(" ", text)
    text = _MEDIA_TAG.sub(" ", text)
    text = _OUTLETS.sub(" ", text)
    text = re.sub(r"[@#](\w+)", r"\1", text)
    # Quotes, apostrophes and dashes differ between scrapers, so keep only . , ! ?
    text = re.sub(r"[^\w\s.,!?]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def join_title_body(title, body) -> str:
    """Clean the title and body separately so a dateline is found at the start of the body."""
    return f"{clean_text(title)} {clean_text(body)}".strip()


def article_key(text, length: int = 200) -> str:
    """A key that is equal for copies of the same article in different datasets."""
    return re.sub(r"[^a-z0-9]", "", clean_text(text))[:length]
