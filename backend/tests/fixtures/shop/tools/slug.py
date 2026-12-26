def make_slug(text):
    text = text.strip()
    text = text.lower()
    text = text.replace(" ", "-")
    text = text.replace("_", "-")
    return text
