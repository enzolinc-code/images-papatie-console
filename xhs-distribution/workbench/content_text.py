"""Normalize plain note text and separate trailing Xiaohongshu topic tags."""
import html
import re

BREAK_RE = re.compile(r"<br\s*/?>", re.I)
PARAGRAPH_RE = re.compile(r"</?(?:p|div)\b[^>]*>", re.I)
INLINE_HTML_RE = re.compile(r"</?(?:span|strong|em|u|ul|ol|li)\b[^>]*>", re.I)
TRAILING_TAGS_RE = re.compile(r"(?:\s*#([^\s#]+))+\s*$")


def normalize(value):
    text = str(value or "")
    text = BREAK_RE.sub("\n", text)
    text = PARAGRAPH_RE.sub("\n", text)
    text = INLINE_HTML_RE.sub("", text)
    text = html.unescape(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def split_trailing_tags(value):
    text = normalize(value)
    match = TRAILING_TAGS_RE.search(text)
    if not match:
        return text, []
    tag_block = match.group(0)
    tags = []
    for raw in re.findall(r"#([^\s#]+)", tag_block):
        tag = raw.strip("，。！？、,.!?;；:：")
        if tag and tag not in tags:
            tags.append(tag)
    body = text[: match.start()].rstrip()
    return body, tags[:10]
