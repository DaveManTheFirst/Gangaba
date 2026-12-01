import datetime
from dataclasses import dataclass
from typing import Callable


@dataclass
class Contact:
    user_name: str
    first_name: str
    last_name: str
    thumbnail_base64: str

ME = Contact("", "", "", "")

@dataclass
class ChatMessage:
    content: str
    from_: Contact
    time: datetime.datetime = datetime.datetime.now()

contacts = [
    Contact("daveman", "David", "Gerhardinger", ""),
    Contact("marlhb", "Marlene", "", ""),
    Contact("somelink", "Paul", "Fröhlich", ""),
]

Chat = list[ChatMessage]

chats: dict[str, Chat] = {
    contacts[0].user_name: [ # TODO: Clarify order --> assuming for now that oldest messages first
        ChatMessage("Hi, how are you?", contacts[0]),
        ChatMessage("I'm fine, thank you!", ME),
    ]
}

# TODO: design process for first use
# This should include announcing the user in the CAN / DHT / PUBSUB
def ggb_init_user_contact(contact: Contact):
    pass

# TODO: optional feature for changing editable infos (everything except user_name)
def ggb_edit_user_contact():
    pass

def ggb_load_contacts() -> list[Contact]:
    return contacts

def ggb_load_chat(contact: Contact) -> Chat:
    return chats.get(contact.user_name, [])

def ggb_load_and_add_contact(user_name: str) -> Contact | None:
    if user_name == "error":
        return None # also in case if the username is not present in the DHT

    # ONLY FOR TESTING
    # TODO: Remove in final version
    chat_message = ChatMessage(f"Hi, {user_name}!", contacts[2])
    new_message_func(contacts[2], chat_message)
    chat = chats.get(contacts[2].user_name, [])
    chat.append(chat_message)
    chats[contacts[2].user_name] = chat

    new_contact = Contact(user_name, user_name, "", "")
    contacts.append(new_contact)
    return new_contact

def ggb_send_message(message: ChatMessage, contact: Contact):
    messages = ggb_load_chat(contact)
    messages.append(message)
    chats[contact.user_name] = messages

new_message_func: Callable[[Contact, ChatMessage], None] = lambda ch, co: None

def ggb_set_new_message_handler(func: Callable[[Contact, ChatMessage], None]):
    global new_message_func
    new_message_func = func