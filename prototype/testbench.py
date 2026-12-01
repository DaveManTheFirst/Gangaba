import random
import time

import can
import sys

from can_dht import CAN_Dht
from can_pubsub import CAN_PubSub
from can_dht import can_dht_set, can_dht_get, can_dht_pop
from can_pubsub import can_pubsub_publish, can_pubsub_subscribe
from ggb_core import ggb_init_user, GGBContext
import ggb_database

def funny_func(topic: str, payload: str):
    # god i hate this fucking shit ass language
    print("funny_func called with topic:", topic, "and payload:", payload)
    r = random.randint(0, 2 ** 6)
    print(f"Random Number for the shits and giggles: {r % 17}")

def main():
    print("Hello from gangaba!")

    dht = CAN_Dht()
    pubsub = CAN_PubSub()
    ext = [dht.can_extension, pubsub.can_extension]

    can_ = None
    if sys.argv[1] == "new":
        can.CAN_IP = "127.0.0.2"
        can_ = can.can_new(2, ext)
    if sys.argv[1] == "join":
        can.CAN_IP = sys.argv[2]
        can_ = can.can_join(["127.0.0.2"], rng_seed=str(1337) + can.CAN_IP, ext=ext)

    assert can_ is not None

    import re
    set_reg = re.compile(r"^\[(?P<key>\w+)\]\s+=\s*\"(?P<value>.+)\"\s*$")
    pub_reg = re.compile(r"^\[(?P<key>\w+)\]\s+publish\(\s*\"(?P<value>\w+)\"\s*\)\s*$")
    sub_reg = re.compile(r"^\[(?P<key>\w+)\]\s+subscribe\(\)\s*$")
    get_reg = re.compile(r"^\[(?P<key>\w+)\]\s+get\(\)\s*$")
    pop_reg = re.compile(r"^\[(?P<key>\w+)\]\s+pop\(\)\s*$")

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
            can_pubsub_subscribe(pubsub, key, funny_func)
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
    can.can_leave(can_)

def test_chats():
    dht = CAN_Dht()
    pubsub = CAN_PubSub()
    ext = [dht.can_extension, pubsub.can_extension]

    ggb_database._DATABASE = f'database_files/db/test/{sys.argv[3]}.db'
    ggb_database.init()

    time.sleep(2)
    can.CAN_IP = sys.argv[2]
    can_ = can.can_join(["127.0.0.2"], rng_seed=str(1337) + can.CAN_IP, ext=ext)

    assert can_ is not None
    time.sleep(2)
    ggb_u = ggb_database.Contact(username=sys.argv[3], firstname=sys.argv[4], lastname=sys.argv[5], profile_picture="")
    ggb_c = GGBContext(dht=dht, ps=pubsub, user=ggb_u)
    ggb_init_user(ggb_c)

    time.sleep(2)
    from ggb_client import start_client
    start_client()


if __name__ == "__main__":
    if sys.argv[1] == "new":
        main()
    if sys.argv[1] == "join":
        main()
    if sys.argv[1] == "client":
        test_chats()