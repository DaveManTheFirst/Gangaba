import binascii
import datetime
from typing import Callable

import PIL
from PIL import ImageTk, Image
from tkinter import ttk, simpledialog, messagebox
import tkinter as tk
from io import BytesIO
import base64

from ggb_database import Contact, Chat, ChatMessage, ggb_load_chat, ggb_load_contacts
from ggb_core import ggb_send_message, ggb_set_new_message_handler, ME, ggb_add_contact

root = tk.Tk()
root.title(f"Gangaba Messenger - {ME.username}")
root.geometry("800x600")

img = Image.open("user.png")
img = img.resize((32, 32), Image.Resampling.LANCZOS)
default_img = ImageTk.PhotoImage(img)

style = ttk.Style()
style.configure("Contacts.TButton", borderwidth=1, relief=tk.RAISED, anchor=tk.W, font=("", 12))
style.configure("Contacts.Active.TButton", borderwidth=1, relief=tk.SUNKEN, anchor=tk.W, font=("", 12), background="#CACACA")
style.map("Contacts.Active.TButton", background=[(tk.ACTIVE, "#CACACA")])


class VisualContact:
    def __init__(self, parent: ttk.Frame, contact: Contact):
        try:
            img_bytes = base64.b64decode(contact.profile_picture)
            pil_img = Image.open(BytesIO(img_bytes)).resize((32, 32), Image.Resampling.LANCZOS)
            self.image = ImageTk.PhotoImage(pil_img)
        except (PIL.UnidentifiedImageError, OSError, ValueError):
            print("Error: PIL.UnidentifiedImageError.")
            self.image = default_img
        except binascii.Error:
            print("Error: decoded invalid base64 string.")
            self.image = default_img

        name = f"{contact.firstname} {contact.lastname}"
        self.btn = ttk.Button(
            parent,
            text=name,
            image=self.image,
            compound=tk.LEFT,
            style="Contacts.TButton",
            takefocus=False,
        )
        self.contact = contact


class VisualContacts:
    def __init__(self, parent: ttk.Frame, contacts: list[Contact]):
        self.contacts: list[VisualContact] = []
        self.parent = parent
        self.active_contact: Contact | None = None
        self.func: Callable[[Contact], None] = lambda c: None
        for contact in contacts:
            self.add_contact(contact)

    def switch_contact(self, contact: Contact):
        assert contact in [ vc.contact for vc in self.contacts ], "Name not present in Contacts list"

        if self.active_contact == contact:
            return
        self.active_contact = contact

        for vc in self.contacts:
                vc.btn.configure(
                    style="Contacts.Active.TButton"
                    if vc.contact == contact
                    else "Contacts.TButton"
                )

        self.func(contact)

    def get_active_contact(self) -> Contact | None:
        return self.active_contact

    def add_contact(self, contact: Contact):
        visual_contact = VisualContact(self.parent, contact)
        visual_contact.btn.configure(command=lambda c=contact: self.switch_contact(c))
        visual_contact.btn.pack(fill="x", padx="2", pady="0 2")
        self.contacts.append(visual_contact)

    def set_handler(self, func: Callable[[Contact | None], None]):
        self.func = func


def new_chat(vc: VisualContacts):
    user_name = simpledialog.askstring("Start new Chat.", "Enter a valid username:")
    if not user_name:
        return

    user_name = user_name.strip()
    if not user_name:
        return

    contact_res = ggb_add_contact(user_name if user_name else "error") # TODO: "error" is only the test string for a wrong user_name, not actual error handling!
    if contact_res.is_faulty():
        messagebox.showerror("Error", "Please enter a valid username!")
        return

    vc.add_contact(contact_res.return_value)


def create_sidebar(frame: ttk.Frame, contacts: list[Contact]) -> VisualContacts:
    ttk.Label(frame, text="Contacts", font=("", 15)).pack(anchor="ne", padx="10", pady="5", fill="x")
    visual_contacts = VisualContacts(frame, contacts)

    ttk.Button(frame, text="Start new Chat ...", padding="10 5",
               command=lambda vc=visual_contacts: new_chat(vc)).pack(side="bottom", fill="x", padx="5", pady="5")
    ttk.Separator(frame, orient="horizontal").pack(side="bottom", fill="x")

    return visual_contacts

def empty_main(frame: ttk.Frame):
    for child in frame.winfo_children():
        child.destroy()

    child = ttk.Frame(frame)
    child.pack(anchor="center", expand=True)

    ttk.Label(child, text="Hello to Gangaba!", font=("", 12)).pack()
    ttk.Label(child, text="Select a contact to chat ...", font=("", 12)).pack()

def render_initial_messages(messages: ttk.Frame, chat: Chat | None):
    for child in messages.winfo_children():
        child.destroy()

    if chat is None:
        return

    for message in chat.messages:
        append_message(messages, message, chat.partner)

def append_message(messages: ttk.Frame, message: ChatMessage, contact: Contact):
    mf = ttk.Label(messages, text=message.content, background="#BBBBBB", padding="5", wraplength=500, justify=tk.LEFT)
    if message.sender == contact.username:
        mf.pack(side="top" ,anchor="sw", pady="0 5")
    else:
        mf.pack(side="top", anchor="se", pady="0 5")

    canvas: tk.Canvas = messages.master
    canvas.configure(scrollregion=canvas.bbox("all"))
    canvas.yview_moveto(1)


def send_message(messages_frame: ttk.Frame, vc: VisualContacts, message_field: tk.StringVar):
    message = message_field.get()
    if len(message) <= 0:
        return

    contact = vc.get_active_contact()
    if contact is None:
        print("Error: Trying to send message when no chat is selected.")
        return

    chat_message = ggb_send_message(message, contact) # TODO: Error Handling
    append_message(messages_frame, chat_message, contact)
    message_field.set("")

def handle_new_message(messages_frame: ttk.Frame, vc: VisualContacts, contact: Contact, message: ChatMessage):
    def update_ui():
        if contact == vc.get_active_contact():
            append_message(messages_frame, message, contact)

    root.after(0, update_ui)


def chat_main(frame: ttk.Frame, vc: VisualContacts):
    [child.destroy() for child in frame.winfo_children()]

    sendbar = ttk.Frame(frame, relief="ridge", borderwidth="2")
    sendbar.pack(side="bottom", fill="x")

    canvas = tk.Canvas(frame)
    scrollbar = tk.Scrollbar(frame, orient="vertical", command=canvas.yview)
    scrollbar.pack(side="right", fill="y", pady="0 5")
    canvas.pack(fill="both", expand=True, pady="0 5", padx="0 5")

    canvas.configure(yscrollcommand=scrollbar.set)

    messages = ttk.Frame(canvas)
    window = canvas.create_window((0, 0), window=messages, anchor="nw")

    canvas.bind(
        "<Configure>",
        lambda e: canvas.itemconfigure(window, width=e.width)
    )
    messages.bind(
        "<Configure>",
        lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
    )

    contact = vc.get_active_contact()
    render_initial_messages(messages, ggb_load_chat(contact) if contact else None)

    vc.set_handler(lambda c: render_initial_messages(messages, ggb_load_chat(c) if c else None))

    message = tk.StringVar()
    send_message_handler = lambda: send_message(messages, vc, message)
    ttk.Button(sendbar, text="Send",
               command=send_message_handler).pack(side="right", padx="5", pady="5")
    tb = ttk.Entry(sendbar, textvariable=message)
    tb.pack(fill="x", ipady="5", padx="5 0", pady="5")
    tb.bind("<Return>", lambda e: send_message_handler())

    ggb_set_new_message_handler(lambda co, ch: handle_new_message(messages, vc, co, ch))

def start_client():
    sidebar = ttk.Frame(root, width=250, borderwidth=2, relief="raised")
    sidebar.pack(side="left", fill="y", padx="5", pady="5")
    sidebar.pack_propagate(False)

    visual_contacts = create_sidebar(sidebar, ggb_load_contacts())

    main = ttk.Frame(root)
    main.pack(fill="both", expand=True, padx="0 5", pady="5")
    main.pack_propagate(False)

    empty_main(main)

    visual_contacts.set_handler(lambda c: chat_main(main, visual_contacts))

    root.mainloop()