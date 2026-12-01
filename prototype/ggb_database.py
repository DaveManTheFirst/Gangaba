import sqlite3
from dataclasses import dataclass
from time import sleep
from typing import List
import datetime
from pathlib import Path

from result import Result, err, ok

_DATABASE = 'database_files/db/ggb_sqlite.db'

@dataclass
class Contact:
    username: str
    firstname: str
    lastname: str
    profile_picture: str

@dataclass
class ChatMessage:
    sender: str
    content: str
    timestamp: datetime.datetime

@dataclass
class Chat:
    partner: Contact
    messages: List[ChatMessage]
    create_date: datetime.datetime


def init():
    db_path = Path(_DATABASE)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()

        with open("database_files/ggb_schema.sql", "r") as file:
            sql_script = file.read()
        cur.executescript(sql_script)

def ggb_create_contact(contact: Contact) -> Result:
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()
        res = cur.execute("SELECT * FROM CONTACTS WHERE CO_USERNAME = ?", (contact.username,))
        if res.fetchone() is not None:
            return err("Username already exists")

        conn.execute("""
                       INSERT INTO CONTACTS (CO_USERNAME, CO_FIRSTNAME, CO_LASTNAME, CO_IMG)
                       VALUES (?, ?, ?, ?)
                       """, (contact.username, contact.firstname, contact.lastname, contact.profile_picture))
        conn.commit()
    return ok()

def ggb_create_chat(contact: Contact) -> Result:
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")
        cur = conn.cursor()
        res = cur.execute("SELECT CO_ID FROM CONTACTS WHERE CO_USERNAME = ?", (contact.username,))
        co_id = res.fetchone()[0]
        if co_id is None:
            return err("Username does not exist")

        conn.execute("""
                INSERT INTO CHATS (CA_STARTED_AT, CA_PARTNER)
                VALUES (DATETIME('now'), ?)
                """, (co_id, ))

    return ok()

def get_chat_from_username(username: str):
    return ggb_load_chat(Contact(username=username, firstname="", lastname="", profile_picture=""))

def ggb_load_contacts() -> List[Contact]:
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()
        res = cur.execute("SELECT CO_USERNAME, CO_FIRSTNAME, CO_LASTNAME, CO_IMG FROM CONTACTS").fetchall()

        contacts = []

        for c in res:
            contacts.append(Contact(username=c[0], firstname=c[1], lastname=c[2], profile_picture=c[3]))

        return contacts

def ggb_load_contact(username: str) -> Result[Contact]:
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()
        res = cur.execute("SELECT CO_USERNAME, CO_FIRSTNAME, CO_LASTNAME, CO_IMG FROM CONTACTS WHERE CO_USERNAME = ?", (username,)).fetchone()
        if res is None:
            return err("Contact does not exist")

        return ok(Contact(username=res[0], firstname=res[1], lastname=res[2], profile_picture=res[3]))

def ggb_load_chat(contact: Contact) -> Chat:
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")
        cur = conn.cursor()
        res = cur.execute("""
                SELECT CO_USERNAME, CO_FIRSTNAME, CO_LASTNAME, CO_IMG
                FROM CONTACTS
                WHERE CO_USERNAME = ?
                    """, (contact.username,))
        (u, f ,l, p) = res.fetchone()
        c = Contact(username=u, firstname=f, lastname=l, profile_picture=p)
        res = cur.execute("""
                SELECT CA_STARTED_AT
                FROM CHATS
                INNER JOIN CONTACTS ON CHATS.CA_PARTNER = CONTACTS.CO_ID
                WHERE CONTACTS.CO_USERNAME = ?
                """, (contact.username,))
        s = res.fetchone()[0]
        res = cur.execute("""
                SELECT ME_SENDER, ME_TEXT, ME_SENT_AT
                FROM MESSAGES
                INNER JOIN CHATS ON CHATS.CA_ID = MESSAGES.ME_CHAT
                INNER JOIN CONTACTS ON CHATS.CA_PARTNER = CONTACTS.CO_ID
                WHERE CONTACTS.CO_USERNAME = ?
                """, (contact.username,))
        m = res.fetchall()
        msg = []
        for x in m:
            me = ChatMessage(sender=x[0], content=x[1], timestamp=x[2])
            msg.append(me)
        return Chat(partner=c, messages=msg, create_date=s)

def ggb_set_message(contact: Contact, message: ChatMessage):
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()
        res = cur.execute("""
                SELECT CHATS.CA_ID
                FROM CHATS
                INNER JOIN CONTACTS ON CHATS.CA_PARTNER = CONTACTS.CO_ID
                WHERE CONTACTS.CO_USERNAME = ?
                """, (contact.username,))

        ch = res.fetchone()[0]

        conn.execute("""
        INSERT INTO MESSAGES (ME_TEXT, ME_SENT_AT, ME_SENDER, ME_CHAT)
        VALUES (?, ?, ?, ?)
                """, (message.content, message.timestamp, message.sender, ch))

def do_stuff():
    init()
    dn = "daveman"
    pn = "somelink"
    mn = "t0bsen"
    d = Contact(username=dn, firstname="david", lastname="ger", profile_picture="")
    p = Contact(username=pn, firstname="paul", lastname="fro", profile_picture="")
    ggb_create_contact(d)
    ggb_create_chat(d)
    ggb_create_contact(p)
    ggb_create_chat(p)
    ggb_set_message(d, ChatMessage(dn, "Hallo T0bsen!", datetime.datetime.now()))
    sleep(1)
    ggb_set_message(d, ChatMessage(mn, "Hallo Daveman!", datetime.datetime.now()))
    sleep(1)
    ggb_set_message(p, ChatMessage(pn, "Hallo somelink!", datetime.datetime.now()))
    sleep(1)
    ggb_set_message(d, ChatMessage(dn, "Wie gehts", datetime.datetime.now()))
    sleep(1)
    ggb_set_message(p, ChatMessage(mn, "Hallo tobi", datetime.datetime.now()))

    ch = [ggb_load_chat(d), ggb_load_chat(p)]

    for c in ch:
        print(f"Printing Chat with {c.partner.firstname} {c.partner.lastname} aka {c.partner.username}")
        c.messages.sort(key=lambda me: me.timestamp)

        for m in c.messages:
            print(f"[{m.timestamp}] -> {m.sender}: {m.content}")

# do_stuff()