import sqlite3

SCHEMA = "CREATE TABLE orders (id INTEGER PRIMARY KEY)"


class Database:
    def __init__(self, url):
        self.url = url
        self.connection = None

    def connect(self):
        self.connection = sqlite3.connect(self.url)

    def query(self, sql, *args):
        return self.connection.execute(sql, args)


def get_db():
    return Database("app.db")
