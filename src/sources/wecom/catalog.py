"""Subscription operations are isolated from the generic record transport."""

import json

from utils.filesystem import encode, write

from . import contacts

CONTACTS = "@contacts"


class ContactCatalog:
    def __init__(self, path):
        self.path = path

    def load(self):
        return contacts.load(self.path)

    def save(self, book):
        write(self.path, encode(book))

    def record_path(self, key):
        return contacts.record_path(key)

    def decode(self, raw, body):
        item = contacts.check(json.loads(body))
        user = item["userid"]
        if raw != self.record_path(user):
            raise ValueError("联系人路径异常")
        return user, item

    def apply(self, book, edit, updates):
        original = {key: encode(item) for key, item in book.items()}
        edit(book)
        for user in original.keys() - book.keys():
            updates.delete(self.record_path(user))
        for user, item in book.items():
            payload = encode(contacts.check(item))
            if item["userid"] != user:
                raise ValueError("联系人路径异常")
            if original.get(user) != payload:
                updates.put(self.record_path(user), payload)
