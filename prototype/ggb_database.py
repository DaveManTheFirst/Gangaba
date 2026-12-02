import sqlite3
from dataclasses import dataclass
from typing import List
import datetime
from pathlib import Path

import ggb_core
from result import Result, err, ok

_DATABASE = 'database_files/db/ggb_sqlite.db'
GGB_DATABASE_EXTENSION = "_sqlite.db"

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


def ggb_db_init(me: Contact | None = None) -> bool:
    """
    If me is a Contact, first time initialization
    If me is None, database must have been initialized before, used for any other than first initialization
    :param me: Contact of my self
    :return:
    """
    db_path = Path(_DATABASE)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Initializing Database: {_DATABASE}")
    with  sqlite3.connect(_DATABASE) as conn:
        conn.execute("PRAGMA foreign_keys = 1")

        cur=conn.cursor()

        with open("database_files/ggb_schema.sql", "r") as file:
            sql_script = file.read()
        cur.executescript(sql_script)

        if me is not None:
            print(f"First time setup on {_DATABASE}")
            cur.execute("DELETE FROM ME_USER WHERE 1 = 1",)
            conn.commit()
            conn.execute("""
                            INSERT INTO ME_USER (MU_USERNAME, MU_FIRSTNAME, MU_LASTNAME, MU_IMG)
                            VALUES (?, ?, ?, ?)
                            """,
                         (me.username, me.firstname, me.lastname, me.profile_picture))
            conn.commit()
            ggb_core.ME = me

        else:
            res = cur.execute("""
                              SELECT MU_USERNAME, MU_FIRSTNAME, MU_LASTNAME, MU_IMG
                              FROM ME_USER""")
            me_res = res.fetchone()

            if me_res is None:
                print("Please initialize database with ggb init <username> <firstname> <lastname> <profile_picture>")
                return False
            ggb_core.ME = Contact(*me_res)
        return True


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