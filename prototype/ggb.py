import base64
import os
import shutil
import sys
import time
from io import BytesIO

from PIL import Image

import can_core
import ggb_core
import ggb_database
from can_dht import CAN_Dht, can_dht_set, can_dht_get, can_dht_pop
from can_pubsub import CAN_PubSub, can_pubsub_publish, can_pubsub_subscribe
from ggb_core import GGBContext, ggb_init_user
from ggb_database import Contact, GGB_DATABASE_EXTENSION

SERVER_NEW_IP = "192.168.0.10"

def ggb_init():
    db_path = _GGB_DEFAULT_PATH
    if len(sys.argv) < 6 or len(sys.argv) > 7:
        print(f"Usage: {_GGB_HELP_INIT}")
        return
    if len(sys.argv) == 7:
        db_path = sys.argv[6]
    if db_path[:-1] == "/":
        db_path = db_path[:-1]

    if not os.path.exists(sys.argv[5]):
        print(f"Usage: {_GGB_HELP_INIT}")
        return

    image = Image.open("user.png").resize((32, 32), Image.Resampling.LANCZOS)
    bytes_io = BytesIO()
    image.save(bytes_io, "PNG")
    convert = base64.b64encode(bytes_io.getvalue()).decode("ascii")

    ggb_database._DATABASE = db_path + f"/{sys.argv[2]}{GGB_DATABASE_EXTENSION}"
    ggb_database.ggb_db_init(Contact(username=sys.argv[2], firstname=sys.argv[3], lastname=sys.argv[4], profile_picture=convert))


def ggb_server():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print("Usage:")
        print(_GGB_HELP_SERVER)
        return
    print("Starting gangaba (backend only)!")

    dht = CAN_Dht()
    pubsub = CAN_PubSub()
    ext = [dht.can_extension, pubsub.can_extension]

    if sys.argv[2] == "new":
        can_core.CAN_IP = SERVER_NEW_IP
        can_ = can_core.can_new(2, ext)
    else:
        can_core.CAN_IP = sys.argv[2] # TODO: error handling
        can_ = can_core.can_join([SERVER_NEW_IP], ext=ext)

    import re
    set_reg = re.compile(r"^\[(?P<key>\w+)\]\s+=\s*\"(?P<value>.+)\"\s*$")
    pub_reg = re.compile(r"^\[(?P<key>\w+)\]\s+publish\(\s*\"(?P<value>\w+)\"\s*\)\s*$")
    sub_reg = re.compile(r"^\[(?P<key>\w+)\]\s+subscribe\(\)\s*$")
    get_reg = re.compile(r"^\[(?P<key>\w+)\]\s+get\(\)\s*$")
    pop_reg = re.compile(r"^\[(?P<key>\w+)\]\s+pop\(\)\s*$")

    def sub_callback(k: str, v: str):
        print(f"Received on subscription topic [{k}] value:\n {v}")

    while True:
        try:
            i = input("> ")
        except EOFError:
            break
        if i == "exit":
            break

        sr = set_reg.fullmatch(i)
        if sr is not None:
            key = sr.group("key")
            value = sr.group("value")
            can_dht_set(dht, key, value)
            continue

        pr = pub_reg.fullmatch(i)
        if pr is not None:
            key = pr.group("key")
            value = pr.group("value")
            can_pubsub_publish(pubsub, key, value)
            continue

        sur = sub_reg.fullmatch(i)
        if sur is not None:
            key = sur.group("key")
            can_pubsub_subscribe(pubsub, key, sub_callback)
            continue

        gr = get_reg.fullmatch(i)
        if gr is not None:
            key = gr.group("key")
            value = can_dht_get(dht, key)
            if value is not None:
                print("[{}] = {}".format(key, value))
            continue

        pr = pop_reg.fullmatch(i)
        if pr is not None:
            key = pr.group("key")
            value = can_dht_pop(dht, key)
            if value is not None:
                print("[{}] = {}".format(key, value))

    print("\nShutting down...")
    can_core.can_leave(can_)

def ggb_client():
    db_path = _GGB_DEFAULT_PATH
    if len(sys.argv) < 4 or len(sys.argv) > 5:
        print(f"Usage: {_GGB_HELP_CLIENT}")
        return
    if len(sys.argv) == 5:
        db_path = sys.argv[4]
    if db_path[:-1] == "/":
        db_path = db_path[:-1]
    ggb_database._DATABASE = db_path + f"/{sys.argv[3]}{GGB_DATABASE_EXTENSION}"
    if not ggb_database.ggb_db_init():
        return

    dht = CAN_Dht()
    pubsub = CAN_PubSub()
    ext = [dht.can_extension, pubsub.can_extension]

    time.sleep(2)
    can_core.CAN_IP = sys.argv[2]
    can_ = can_core.can_join([SERVER_NEW_IP], ext=ext)

    assert can_ is not None
    time.sleep(2)
    ggb_u = ggb_core.ME
    ggb_c = GGBContext(dht=dht, ps=pubsub, user=ggb_u)
    ggb_init_user(ggb_c)

    time.sleep(2)
    from ggb_client import start_client
    start_client()
    print("\nShutting down...")
    can_core.can_leave(can_)

def ggb_test_server():
    print("?NO IMPL?")
    pass

def ggb_cleanup():
    path = _GGB_DEFAULT_PATH
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print(f"Usage: {_GGB_HELP_CLEANUP}")
        return
    if len(sys.argv) == 3:
        path = sys.argv[2]

    print(f"Do you really want to remove {path}?")
    print("This is irreversible, please type 'yes' to confirm")
    if input() != "yes":
        print("Cleanup aborted!")
        return

    shutil.rmtree(path, ignore_errors=True)
    print("Cleanup complete!")

GGB_ARG_INIT = "init"
GGB_ARG_SERVER = "server"
GGB_ARG_CLIENT = "client"
GGB_ARG_TEST_SERVER = "test-server"
GGB_ARG_CLEANUP = "cleanup"

_GGB_DEFAULT_PATH = f"{os.getenv("HOME")}/.config/gangaba"
_GGB_HELP_INIT = "ggb init <username> <firstname> <lastname> <profile_picture> [path/to/db=~/.config/gangaba]"
_GGB_HELP_CLIENT = "ggb client <ip> <user_name> [path/to/db=~/.config/gangaba]"
_GGB_HELP_SERVER = "ggb server [new | <ip>]"
_GGB_HELP_CLEANUP = "ggb cleanup [path/to/db=~/.config/gangaba]"

def usage():
    print("Usage:")
    print(_GGB_HELP_INIT)
    print(_GGB_HELP_CLIENT)
    print(_GGB_HELP_SERVER)
    print(_GGB_HELP_CLIENT)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        exit(0)

    if sys.argv[1] == GGB_ARG_INIT:
        ggb_init()
    elif sys.argv[1] == GGB_ARG_SERVER:
        ggb_server()
    elif sys.argv[1] == GGB_ARG_CLIENT:
        ggb_client()
    elif sys.argv[1] == GGB_ARG_TEST_SERVER:
        ggb_test_server()
    elif sys.argv[1] == GGB_ARG_CLEANUP:
        ggb_cleanup()
    else:
        usage()