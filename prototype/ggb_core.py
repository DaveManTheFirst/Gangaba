import ast
import random
from dataclasses import dataclass
import datetime
from typing import Callable

from can import CAN_KEY_BITS
import can_dht, can_pubsub
from ggb_database import ggb_set_message, ggb_load_contact, ChatMessage, Contact, ggb_create_contact, ggb_create_chat
from result import ERR_BAD_REQUEST, err, ok, Result

# Some Notes:
#  - Contact of user should be stored inside the DB
#    Solution: App could be only started via terminal command
#    --> CLI:
#        ggb init <user_name> <first_name> <last_name> <path/to/profile_picture> [path/to/db=~/.config/gangaba/<user_name>.db]
#        ggb client <ip> --> starts tkinter GUI
#        ggb server new / <ip> --> only starts CAN with services without DB or GUI (shutdown with Ctrl+C)
#        ggb test-server --> functionality of current testbench
#  - some parts are probably missing error handling (sending messages, writing to DB, ...)
#  - closing the client does not terminate the program

@dataclass
class GGBContext:
    dht: can_dht.CAN_Dht
    ps: can_pubsub.CAN_PubSub
    user: Contact

GGB_NEW_MESSAGE = 100
GGB_CONTACT_CARD = 101

def get_new_message(key: str, sender: str):
    return str({
        "type": GGB_NEW_MESSAGE,
        "key": key,
        "username": sender,
        "timestamp": str(datetime.datetime.now()),
    })

def get_contact_card(contact: Contact):
    return str({
        "type": GGB_CONTACT_CARD,
        "username": contact.username,
        "firstname": contact.firstname,
        "lastname": contact.lastname,
        "profile_picture": contact.profile_picture,
    })

def check_contact_card(card: str) -> Result[Contact]:
    payload = ast.literal_eval(card)

    if not payload.__contains__("type"):
        return err(ERR_BAD_REQUEST)
    if not payload["type"] == GGB_CONTACT_CARD:
        return err(ERR_BAD_REQUEST)
    if not payload.__contains__("username"):
        return err(ERR_BAD_REQUEST)
    if not payload.__contains__("firstname"):
        return err(ERR_BAD_REQUEST)
    if not payload.__contains__("lastname"):
        return err(ERR_BAD_REQUEST)
    if not payload.__contains__("profile_picture"):
        return err(ERR_BAD_REQUEST)

    return ok(Contact(username=payload["username"], firstname=payload["firstname"], lastname=payload["lastname"], profile_picture=payload["profile_picture"]))



def ggb_send_message(message: str, target: Contact):
    """
    Function to send a message to a ggb
    :param message: The message to send
    :param target: Username of target
    :return: None
    """
    # set message
    chat_message =  ChatMessage(sender=GGB_CONTEXT.user.username, content=message, timestamp=datetime.datetime.now())

    key = str(random.randint(0, 2**CAN_KEY_BITS))

    can_dht.can_dht_set(GGB_CONTEXT.dht, key, message)

    # send notification of new message
    can_pubsub.can_pubsub_publish(GGB_CONTEXT.ps, target.username, get_new_message(key, GGB_CONTEXT.user.username))

    # now write it into the database
    ggb_set_message(target, chat_message)
    return chat_message


def recv(_: str, payload: str):
    payload = ast.literal_eval(payload)

    if not payload.__contains__("type"):
        return

    if payload["type"] == GGB_NEW_MESSAGE:
        if not payload.__contains__("key"):
            return
        if not payload.__contains__("username"):
            return
        if not payload.__contains__("timestamp"):
            return
        # write message into db and notify upper layer of new message
        mg = can_dht.can_dht_pop(GGB_CONTEXT.dht, payload["key"])

        if not mg:
            return

        contact = Contact(username=payload["username"], firstname="", lastname="", profile_picture="")
        message = ChatMessage(sender=payload["username"], content=mg, timestamp=datetime.datetime.fromisoformat(payload["timestamp"]))
        ggb_set_message(contact, message)
        if new_message_func:
            c = ggb_load_contact(contact.username)
            if not c.is_faulty() and c.return_value:
                new_message_func(c.return_value, message)


new_message_func:Callable[[Contact, ChatMessage], None] = lambda c, m: None
def ggb_set_new_message_handler(func: Callable[[Contact, ChatMessage], None]):
    global new_message_func
    new_message_func = func


ME = Contact("","","","")
GGB_CONTEXT = None
def ggb_init_user(c: GGBContext):
    global ME
    ME = c.user
    # this is - for now, just a entry at the position at our username
    # TODO: Make this work sensibly. For example, make it so that we do not overwrite this here
    card = get_contact_card(c.user)

    can_dht.can_dht_set(c.dht, c.user.username, card)
    can_pubsub.can_pubsub_subscribe(c.ps, c.user.username, recv)

    global GGB_CONTEXT
    GGB_CONTEXT = c

def ggb_add_contact(username: str) -> Result[Contact]:
    # first check if this user exists in the dht
    c = can_dht.can_dht_get(GGB_CONTEXT.dht, username)

    if c is None:
        return err(ERR_BAD_REQUEST)

    res = check_contact_card(c)

    if res.is_faulty():
        return res

    if not ggb_create_contact(res.return_value).success:
        return err(ERR_BAD_REQUEST)

    if not ggb_create_chat(res.return_value).success:
        return err(ERR_BAD_REQUEST)

    return res

