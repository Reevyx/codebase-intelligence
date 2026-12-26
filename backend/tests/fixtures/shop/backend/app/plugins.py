import importlib


def load(name):
    return importlib.import_module(name)


def load_known():
    return importlib.import_module("app.db")


def run(handler, name):
    handler()
    getattr(handler, name)()


def slugify(text):
    text = text.strip()
    text = text.lower()
    text = text.replace(" ", "-")
    text = text.replace("_", "-")
    return text
