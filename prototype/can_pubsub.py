import os
import select
from dataclasses import dataclass
from threading import Thread
from typing import Callable
import time

import numpy as np

import socket_handling, bson, json
import can_utils

import can_core
from can_types import CAN_Extension, CAN_ThreadInfo, CAN_EXT_HANDLED, CAN_EXT_UNKNOWN, CAN_Node, CAN_Message
from can_config import CAN_TCP_PORT, CAN_KEY_BITS, CAN_KEY_DIM
from result import FAILURE

from result import ok, Result

PUB_SUB_TCP_PORT = CAN_TCP_PORT + 1

CAN_PUB = 20
CAN_SUB = 21
CAN_SUB_LEAVE = 22

@dataclass
class CAN_Subscription:
    topic: str
    callback: Callable[[str, str], None]


@dataclass
class CAN_Subscriber:
    topic: str
    addr: str
    active: bool
    pending_messages: list[dict]

    def to_dict(self) -> dict:
        return {
            "topic": self.topic,
            "addr": self.addr,
            "active": self.active,
            "pending": self.pending_messages,
        }

    @classmethod
    def from_dict(cls, data: dict) -> CAN_Subscriber:
        return cls(
            data["topic"],
            data["addr"],
            data["active"],
            data["pending"],
        )


class CAN_PubSub:
    def __init__(self):
        self.can: CAN_Node | None = None
        self.thread: Thread | None = None
        self.thread_info: CAN_ThreadInfo | None = None
        self.subscribers: list[CAN_Subscriber] = []
        self.subscribed: list[CAN_Subscription] = []
        self.can_extension = CAN_Extension(
            "pub_sub",
            self,
            on_recv_fn=on_recv,
            on_join_fn=on_join,
            on_neighbor_join_fn=on_neighbor_join,
            on_leave_fn=on_leave,
            on_neighbor_leave_fn=on_neighbor_leave,
        )

def on_recv(pub_sub: CAN_PubSub, msg: CAN_Message) -> Result[int]:
    if type(msg.can_addr) == int:
        return FAILURE

    assert type(msg.can_addr) is str

    print("Subscribers:", pub_sub.subscribers)

    if msg.type == CAN_SUB:
        subscriber: CAN_Subscriber | None = None
        for sub in pub_sub.subscribers:
            if sub.topic == msg.can_addr and sub.active == False:
                sub.active = True
                sub.addr = msg.from_
                subscriber = sub

        if subscriber is None:
            sub = CAN_Subscriber(msg.can_addr, msg.from_, True, [])
            pub_sub.subscribers.append(sub)
            print("New subscriber: {}".format(sub))
            subscriber = sub

        assert subscriber is not None
        if len(subscriber.pending_messages) > 0:
            message = bson.dumps({ "messages": subscriber.pending_messages })
            socket_handling.sock_tcp_clt_write(subscriber.addr, PUB_SUB_TCP_PORT, message)

        return ok(CAN_EXT_HANDLED)

    if msg.type == CAN_PUB:
        print("PUB: {}".format(msg))
        msg_bytes = socket_handling.sock_tcp_clt_read(msg.from_, CAN_TCP_PORT)
        message = bson.loads(msg_bytes)
        for sub in pub_sub.subscribers:
            if sub.topic == msg.can_addr and sub.active:
                socket_handling.sock_tcp_clt_write(sub.addr, PUB_SUB_TCP_PORT, bson.dumps({ "messages": [message] }))
            else:
                sub.pending_messages.append(message)

        return ok(CAN_EXT_HANDLED)

    if msg.type == CAN_SUB_LEAVE:
        print("Got leave message:", msg)
        for sub in pub_sub.subscribers:
            if sub.addr == msg.from_ and sub.topic == msg.can_addr:
                sub.active = False
                print("Leaving Subscriber:", sub)

        return ok(CAN_EXT_HANDLED)

    return ok(CAN_EXT_UNKNOWN)


def on_join(pub_sub: CAN_PubSub, data: str) -> Result:
    data: list[dict] = json.loads(data)
    for d in data:
        pub_sub.subscribers.append(CAN_Subscriber.from_dict(d))
    return ok()


def on_neighbor_join(pub_sub: CAN_PubSub, zone: tuple[np.ndarray, np.ndarray]) -> Result[str]:
    entries_to_send: list[dict] = []
    for subscriber in pub_sub.subscribers:
        res = can_utils.get_coordinates(subscriber.topic, CAN_KEY_BITS, CAN_KEY_DIM)
        if res.is_faulty():
            return FAILURE
        coords = res.unwrap()
        if can_utils.contained_in_hyperrectangle(coords, zone):
            entries_to_send.append(subscriber.to_dict())

    return ok(json.dumps(entries_to_send))


def on_leave(pub_sub: CAN_PubSub) -> Result[str]:
    assert pub_sub.can is not None, "can_pubsub_publish: can is None"

    if pub_sub.thread is not None:
        os.close(pub_sub.thread_info.stop_write_fd)
        pub_sub.thread.join()

    for subscription in pub_sub.subscribed:
        can_core.can_route(pub_sub.can, CAN_SUB_LEAVE, subscription.topic)


    return ok(json.dumps([ s.to_dict() for s in pub_sub.subscribers ]))

def on_neighbor_leave(pub_sub: CAN_PubSub, data: str) -> Result:
    return on_join(pub_sub, data) # same process


def can_pubsub_publish(pub_sub: CAN_PubSub, topic: str, payload: str):
    assert pub_sub.can is not None, "can_pubsub_publish: can is None"

    tcp_sock = socket_handling.sock_tcp_srv_create(pub_sub.can.ctx.address, CAN_TCP_PORT)
    can_core.can_route(pub_sub.can, CAN_PUB, topic)

    conn, _ = tcp_sock.accept()
    tcp_message = bson.dumps({
        "topic": topic,
        "payload": payload,
    })

    socket_handling.sock_tcp_write(conn, tcp_message)
    socket_handling.sock_close(tcp_sock)


def can_pubsub_thread(pub_sub: CAN_PubSub):
    sock = socket_handling.sock_tcp_srv_create(pub_sub.can.ctx.address, PUB_SUB_TCP_PORT)

    po = select.poll()
    po.register(sock, select.POLLIN)
    po.register(pub_sub.thread_info.stop_read_fd, select.POLLIN)

    while True:
        fdev = po.poll()

        if not fdev:
            continue

        # message through pipe received
        if any(fd == pub_sub.thread_info.stop_read_fd for fd, _ in fdev):
            break
        # poll returned empty list
        if any(fd == sock.fileno() for fd, _ in fdev):
            conn, _ = sock.accept()

            with conn:
                msg_bytes = socket_handling.sock_tcp_read(conn)
                data: list[dict] = bson.loads(msg_bytes)["messages"]

            for m in data:
                topic = m["topic"]
                payload = m["payload"]

                for sub in pub_sub.subscribed:
                    if sub.topic == topic:
                        sub.callback(topic, payload)
                        break

    socket_handling.sock_close(sock)

def can_pubsub_subscribe(pub_sub: CAN_PubSub, topic: str, callback: Callable[[str, str], None]):
    assert pub_sub.can is not None, "can_pubsub_subscribe: can is None"

    for sub in pub_sub.subscribed:
        if sub.topic == topic:
            pub_sub.subscribed.remove(sub)
            break

    sub = CAN_Subscription(topic, callback)
    pub_sub.subscribed.append(sub)

    # Thread already running
    if pub_sub.thread is not None:
        return

    read, write = os.pipe()
    pub_sub.thread_info = CAN_ThreadInfo(read, write)
    pub_sub.thread = Thread(target=can_pubsub_thread, args=(pub_sub,))
    pub_sub.thread.start()

    time.sleep(2)

    can_core.can_route(pub_sub.can, CAN_SUB, topic)