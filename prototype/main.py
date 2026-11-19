import random
import sys
import math
from collections.abc import Callable
from dataclasses import dataclass
import threading
import signal
import select
import os

import messages
import socket_handling
import socket as sk
from messages import *
from utils import BITS_TEST

# Constants
DHT_UDP_PORT = 37342
DHT_TCP_PORT = DHT_UDP_PORT + 1
DHT_IP       = "0.0.0.0"
DHT_KEY_BITS = BITS_TEST
DHT_KEY_DIM  = 2
DHT_MSG_LEN  = 1024
DHT_VIZ      = True
DHT_VIZ_IP = '127.0.0.69'

# Maybe rework this into Dht, Dht_Context, Dht_Node, Dht_Neighbor

@dataclass
class Dht_ThreadInfo:
    sock: sk.socket
    stop_read_fd: int
    stop_write_fd: int

@dataclass
class Dht_Subscription:
    topic: str
    callback: Callable[str, str]

@dataclass
class Dht_Subscriber:
    topic: str
    addr: str
    active: bool

@dataclass
class Dht_Neighbor:
    coords: tuple[np.ndarray, np.ndarray]
    ip: str

    def to_dict(self) -> dict:
        return {
            "coords": [a.tolist() for a in self.coords],
            "ip": self.ip
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Dht_Neighbor":
        return cls(
            ip=data["ip"],
            coords=tuple(
                np.asarray(cord, dtype=np.float64)
                for cord in data["coords"]
            )
        )

class Dht_Context:
    def __init__(
            self,
            # dims of keyspace
            ks_dim: int,
            # upperleft coordinates of the keyspace
            ks_ul: np.ndarray,
            # lowerright coordinates of the keyspace
            ks_lr: np.ndarray,
            ht: dict[int | str, str],
            neighbors: list[Dht_Neighbor] = [],
            subscribers: list[Dht_Subscriber] = [],
            subscribed: list[Dht_Subscription] = [],
    ):
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.ht = ht
        self.neighbors = neighbors
        self.subscribers = subscribers
        self.subscribed = subscribed
        self.address = DHT_IP

class Dht:
    def __init__(
            self,
            thread_info: Dht_ThreadInfo,
            ctx: Dht_Context,
            thread: threading.Thread):
        
        self.thread_info = thread_info
        self.ctx = ctx
        self.thread = thread

def dht_thread(ti: Dht_ThreadInfo, ctx: Dht_Context):
    ti.sock.bind((DHT_IP, DHT_UDP_PORT))

    po = select.poll()
    po.register(ti.sock, select.POLLIN)
    po.register(ti.stop_read_fd, select.POLLIN)

    while True:
        print(str.format("Neighbors: {0}", ctx.neighbors))
        fdev = po.poll()

        if not fdev:
            continue
        
        # message through pipe received
        if any(fd == ti.stop_read_fd for fd, _ in fdev):
            break
        # poll returned empty list
        if any(fd == ti.sock.fileno() for fd, _ in fdev):
            # socket must hold data to read --> request / response!
            # By the way we should only receive messages here and process them by subsequent functions.
            # Any wait for incoming info should be handled by a state machine and not any other sock.recvfrom (to be discussed)
            data, addr = ti.sock.recvfrom(DHT_MSG_LEN)
            print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

            res = rec_request(data, ctx)

            # check if handler was successful and send data to peer if needed
            if res.success and type(res.return_value) is OutgoingMessage:
                out = res.return_value
                b = ti.sock.sendto(out.data, (out.addr, DHT_UDP_PORT))
                print("Sent", b, "bytes to", out.addr, ", message =", bson.loads(out.data))

                if DHT_VIZ:
                    ti.sock.sendto(out.data, (DHT_VIZ_IP, DHT_UDP_PORT))

            elif not res.success:
                print("Failed to process received message:", res.error_msg)

    os.close(ti.stop_read_fd)
    ti.sock.close()

# Initializes a new Dht
def dht_new(ks_dim: int)-> Dht:
    assert(math.log(ks_dim, 2).is_integer()), "ks_dim SHOULD be a power of 2 for proper keyspace initialization."
    assert(1 < ks_dim <= DHT_KEY_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    # TODO: Find a way that ks_lr is not converted into np.float64 as we loose precision in address
    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(DHT_KEY_BITS / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    ht = dict()

    sock = socket_handling.create_udp()
    
    read, write = os.pipe()

    thread_info = Dht_ThreadInfo(sock, read, write)

    ctx = Dht_Context(ks_dim, ks_ul, ks_lr, ht)
    
    # spinning up worker thread
    thread = threading.Thread(target=dht_thread, args=(thread_info, ctx,))
    thread.start()

    return Dht(thread_info, ctx, thread)

def dht_join(known_peers: list[str], rng_seed = None) -> Dht:
    sock = socket_handling.create_udp()

    # for joining, multiple things need to happen:
    # we send a request with a randomly generated position
    if rng_seed is not None:
        random.seed(rng_seed)
    r = random.randint(0, 2 ** DHT_KEY_BITS)
    mess = gen_join_request(r, DHT_IP)

    # TODO: get rid of static port, save port in Dht_Neighbor struct
    sock.bind((DHT_IP, DHT_UDP_PORT))
    sock.sendto(mess, (known_peers[0], DHT_UDP_PORT))
    # handle function calculates coords and data and updates neighbours
    data, addr = sock.recvfrom(DHT_MSG_LEN)
    print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

    r = messages.rec_join_response(data)

    if r.success:
        # TODO: we give notice to all neighbours
        # TODO: we send an ack
        cn = r.return_value
        print("Join successful")
    else:
        raise Exception("Join failed")

    assert cn is not None

    # rec_join_message returns ctx and the neighbors of the zone giver, cannot be recreated from own neighbors
    ctx, giver_neighbors = cn

    giver_ip = addr[0]
    giver = None
    for n in ctx.neighbors:
        if n.ip == giver_ip:
            giver = n

    assert giver is not None

    me = Dht_Neighbor((ctx.ks_ul, ctx.ks_lr), ctx.address)

    for n in giver_neighbors:
        message = messages.gen_new_neighbor_notification(me, giver)
        sock.sendto(message, (n.ip, DHT_UDP_PORT))

    # reset socket
    socket_handling.sock_close(sock)
    sock = socket_handling.create_udp()

    # then start thread
    read, write = os.pipe()
    thread_info = Dht_ThreadInfo(sock, read, write)

    # spinning up worker thread
    thread = threading.Thread(target=dht_thread, args=(thread_info, ctx,))
    thread.start()

    return Dht(thread_info, ctx, thread)

def dht_leave(dht: Dht):
    # TODO: this is only for closing the socket correctly, Dht stuff is not handled at all!!
    # signal thread via pipe that it should finish
    os.close(dht.thread_info.stop_write_fd)
    dht.thread.join()

def dht_set(ctx: Dht_Context, key: str | int, value: str, pub: bool = False):
    # does this key belong to me?
    # 1. derive position from key
    res = utils.get_coordinates(key, BITS_TEST, ctx.ks_dim)
    if res.is_faulty():
        return

    coord = res.return_value

    if utils.contained_in_hyperrectangle(coord, (ctx.ks_ul, ctx.ks_lr)):
        ctx.ht[key] = value
        return

    udp_sock = socket_handling.create_udp()

    # 2. generate the message for peer
    udp_message = messages.gen_set_request(ctx.address, key)
    if pub:
        udp_message = messages.get_pub_route_request(key, DHT_IP)


    res = utils.get_closest_neighbor(coord, ctx)
    if res.is_faulty():
        return

    neighbor = res.return_value

    tcp_sock = socket_handling.sock_tcp_srv_create(DHT_IP, DHT_TCP_PORT)

    udp_sock.sendto(udp_message, (neighbor.ip, DHT_UDP_PORT))

    conn, _ = tcp_sock.accept()

    tcp_message = bson.dumps({
        "value": value,
    })
    socket_handling.sock_tcp_write(conn, tcp_message)
    socket_handling.sock_close(tcp_sock, udp_sock)

def dht_get(dht: Dht, key: int | str) -> str | None:
    # does this key belong to me?
    # 1. derive position from the key
    res = utils.get_coordinates(key, BITS_TEST, dht.ctx.ks_dim)
    if res.is_faulty():
        return None

    coord = res.return_value

    if utils.contained_in_hyperrectangle(coord, (dht.ctx.ks_ul, dht.ctx.ks_lr)):
        if key not in dht.ctx.ht:
            return None
        return dht.ctx.ht[key]

    udp_sock = socket_handling.create_udp()

    # 2. generate the message for peer
    message = messages.gen_get_request(dht.ctx.address, key)

    res = utils.get_closest_neighbor(coord, dht.ctx)
    if res.is_faulty():
        return None

    neighbor = res.return_value

    tcp_sock = socket_handling.sock_tcp_srv_create(DHT_IP, DHT_TCP_PORT)

    udp_sock.sendto(message, (neighbor.ip, DHT_UDP_PORT))

    conn, _ = tcp_sock.accept()
    msg_bytes = socket_handling.sock_tcp_read(conn)
    socket_handling.sock_close(tcp_sock, udp_sock)

    message = bson.loads(msg_bytes)
    if not "result" in message:
        print("Malformed get_response (missing result)")
        return None
    if message["result"] == "failure":
        return None
    if not "value" in message:
        print("Malformed get_response (missing value)")
        return None
    return message["value"]

def dht_sub(ctx: Dht_Context, topic: str, callback: Callable[str, str]):
    sub = Dht_Subscription(topic, callback)
    ctx.subscribed.append(sub)

    # send message to address
    res = utils.get_coordinates(topic, BITS_TEST, ctx.ks_dim)
    if res.is_faulty():
        return None

    coord = res.return_value

    if utils.contained_in_hyperrectangle(coord, (ctx.ks_ul, ctx.ks_lr)):
        ctx.subscribers.append(Dht_Subscriber(topic, DHT_IP, True))
        return None

    udp_sock = socket_handling.create_udp()
    message = messages.get_sub_request(DHT_IP, topic)
    res = utils.get_closest_neighbor(coord, ctx)
    if res.is_faulty():
        return None

    neighbor = res.return_value
    udp_sock.sendto(message, (neighbor.ip, DHT_UDP_PORT))

    socket_handling.sock_close(udp_sock)

    return None

def dht_pub(ctx: Dht_Context, topic: str, msg: str, from_recv: bool = False):
    # TODO: split subscribers list upon join, so we know, when the topic is not contained
    # right now, if someone is subscribed @us, we can be sure, that we are responsible for that address
    for sub in ctx.subscribers:
        if sub.topic == topic:
            if sub.addr == DHT_IP:
                # handle it myself
                for subs in ctx.subscribed:
                    if subs.topic == topic:
                        subs.callback(topic, msg)
                return
            udp_sock = socket_handling.create_udp()
            message = messages.get_pub_announce_request(topic, DHT_IP)
            udp_sock.sendto(message, (sub.addr, DHT_UDP_PORT))
            tcp_sock = socket_handling.sock_tcp_srv_create(DHT_IP, DHT_TCP_PORT)
            conn, _ = tcp_sock.accept()
            tcp_message = bson.dumps({
                "value": msg,
            })
            socket_handling.sock_tcp_write(conn, tcp_message)
            socket_handling.sock_close(tcp_sock, udp_sock)
            return

    # look only if this message is in our subs table
    if from_recv:
        return
    # not contained, send this message to someone else
    dht_set(ctx, topic, msg, pub = True)

def funny_func(topic: str, msg: str):
    # god i hate this fucking shit ass language
    print("funny_func called with topic:", topic, "and msg:", msg["value"])
    r = random.randint(0, 2 ** 6)
    print(f"Random Number for the shits and giggles: {r % 17}")


def main():
    global DHT_IP
    print("Hello from gangaba!")

    dht = None
    if sys.argv[1] == "new":
        DHT_IP = "127.0.0.2"
        dht = dht_new(2)
    if sys.argv[1] == "join":
        DHT_IP = sys.argv[2]
        dht = dht_join(["127.0.0.2"], rng_seed=str(1337) + DHT_IP)

    assert dht is not None

    import re
    set_reg = re.compile(r"\[(?P<key>\w+)\]\s+=\s+(?P<value>\w+)")
    pub_reg = re.compile(r"\[(?P<key>\w+)\]\s+\?\s+(?P<value>\w+)")
    sub_reg = re.compile(r"\[(?P<key>\w+)\]\s+subscribe")
    get_reg = re.compile(r"\[(?P<key>\w+)\]")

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
            dht_set(dht.ctx, key, value)
            continue

        pr = pub_reg.fullmatch(i)
        if pr is not None:
            key = pr.group("key")
            value = pr.group("value")
            dht_pub(dht.ctx, key, value)
            continue

        sur = sub_reg.fullmatch(i)
        if sur is not None:
            key = sur.group("key")
            dht_sub(dht.ctx, key, funny_func)
            continue

        gr = get_reg.fullmatch(i)
        if gr is not None:
            key = gr.group("key")
            value = dht_get(dht, key)

            print(value)



    print("\nShutting down...")
    dht_leave(dht)
