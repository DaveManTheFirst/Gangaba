import random
import math
from typing import Any, Callable
import threading
import select
import os
from dataclasses import dataclass

import messages
import socket_handling
from messages import *
from utils import BITS_TEST

# Constants
CAN_UDP_PORT = 37342
CAN_TCP_PORT = CAN_UDP_PORT + 1
CAN_IP       = "0.0.0.0"
CAN_KEY_BITS = BITS_TEST
CAN_KEY_DIM  = 2
CAN_MSG_LEN  = 1024
CAN_VIZ      = True
CAN_VIZ_IP = '127.0.0.69'

# Maybe rework this into CAN, CAN_Context, CAN_Node, CAN_Neighbor

@dataclass
class CAN_Message:
    type: int
    from_: str # <-- Addr
    can_addr: str | int
    payload: str

CAN_EXT_HANDLED = 0
CAN_EXT_UNKNOWN = 1

@dataclass
class CAN_Extension:
    name: str
    impl: Any
    on_recv_fn: Callable[[Any, CAN_Message], Result[int]]
    on_join_fn: Callable[[Any], None]
    on_new_neighbor_fn: Callable[[Any], None]
    on_leave_fn: Callable[[Any], None]

    def on_recv(self, msg: CAN_Message):
        return self.on_recv_fn(self.impl, msg)

    def on_join(self):
        return self.on_join_fn(self.impl)

    def on_new_neighbor(self):
        return self.on_new_neighbor_fn(self.impl)

    def on_leave(self):
        return self.on_leave_fn(self.impl)

@dataclass
class CAN_ThreadInfo:
    stop_read_fd: int
    stop_write_fd: int

@dataclass
class CAN_Neighbor:
    coords: tuple[np.ndarray, np.ndarray]
    ip: str

    def to_dict(self) -> dict:
        return {
            "coords": [a.tolist() for a in self.coords],
            "ip": self.ip
        }

    @classmethod
    def from_dict(cls, data: dict) -> CAN_Neighbor:
        return cls(
            ip=data["ip"],
            coords=tuple(
                np.asarray(cord, dtype=np.float64)
                for cord in data["coords"]
            )
        )

class CAN_Context:
    def __init__(
            self,
            # dims of keyspace
            ks_dim: int,
            # upperleft coordinates of the keyspace
            ks_ul: np.ndarray,
            # lowerright coordinates of the keyspace
            ks_lr: np.ndarray,
            extensions: list[CAN_Extension],
            neighbors: list[CAN_Neighbor] = [],
    ):
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.neighbors = neighbors
        self.address = CAN_IP
        self.extensions: list[CAN_Extension] = extensions

class CAN_Node:
    def __init__(
            self,
            thread_info: CAN_ThreadInfo,
            ctx: CAN_Context,
            thread: threading.Thread):

        self.thread_info = thread_info
        self.ctx = ctx
        self.thread = thread

def can_thread(ti: CAN_ThreadInfo, ctx: CAN_Context):
    sock = socket_handling.create_udp()
    sock.bind((CAN_IP, CAN_UDP_PORT))

    po = select.poll()
    po.register(sock, select.POLLIN)
    po.register(ti.stop_read_fd, select.POLLIN)

    while True:
        fdev = po.poll()

        if not fdev:
            continue

        # message through pipe received
        if any(fd == ti.stop_read_fd for fd, _ in fdev):
            break
        # poll returned empty list
        if any(fd == sock.fileno() for fd, _ in fdev):
            # socket must hold data to read --> request / response!
            # By the way we should only receive messages here and process them by subsequent functions.
            # Any wait for incoming info should be handled by a state machine and not any other sock.recvfrom (to be discussed)
            data, addr = sock.recvfrom(CAN_MSG_LEN)
            print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

            res = rec_request(data, ctx)

            # check if handler was successful and send data to peer if needed
            if res.success and type(res.return_value) is OutgoingMessage:
                out = res.return_value
                b = sock.sendto(out.data, (out.addr, CAN_UDP_PORT))
                print("Sent", b, "bytes to", out.addr, ", message =", bson.loads(out.data))

                if CAN_VIZ:
                    sock.sendto(out.data, (CAN_VIZ_IP, CAN_UDP_PORT))

            elif not res.success:
                print("Failed to process received message:", res.error_msg)

    os.close(ti.stop_read_fd)
    sock.close()

# Initializes a new CAN
def can_new(ks_dim: int, ext: list[CAN_Extension])-> CAN_Node:
    assert(math.log(ks_dim, 2).is_integer()), "ks_dim SHOULD be a power of 2 for proper keyspace initialization."
    assert(1 < ks_dim <= CAN_KEY_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    # TODO: Find a way that ks_lr is not converted into np.float64 as we loose precision in address
    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(CAN_KEY_BITS / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    read, write = os.pipe()

    thread_info = CAN_ThreadInfo(read, write)

    ctx = CAN_Context(ks_dim, ks_ul, ks_lr, ext)

    # spinning up worker thread
    thread = threading.Thread(target=can_thread, args=(thread_info, ctx,))
    thread.start()

    can = CAN_Node(thread_info, ctx, thread)

    # basically CAN_Extension.register
    for e in ext:
        e.impl.can = can

    return can

def can_join(known_peers: list[str], ext: list[CAN_Extension], rng_seed = None) -> CAN_Node:
    sock = socket_handling.create_udp()

    # for joining, multiple things need to happen:
    # we send a request with a randomly generated position
    if rng_seed is not None:
        random.seed(rng_seed)
    r = random.randint(0, 2 ** CAN_KEY_BITS)

    mess = gen_join_request(r, CAN_IP)

    # TODO: get rid of static port, save port in CAN_Neighbor struct
    sock.bind((CAN_IP, CAN_UDP_PORT))
    sock.sendto(mess, (known_peers[0], CAN_UDP_PORT))
    # handle function calculates coords and data and updates neighbours
    data, addr = sock.recvfrom(CAN_MSG_LEN)
    print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

    r = messages.rec_join_response(data, ext)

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

    me = CAN_Neighbor((ctx.ks_ul, ctx.ks_lr), ctx.address)

    for n in giver_neighbors:
        message = messages.gen_new_neighbor_notification(me, giver)
        sock.sendto(message, (n.ip, CAN_UDP_PORT))

    socket_handling.sock_close(sock)

    # then start thread
    read, write = os.pipe()
    thread_info = CAN_ThreadInfo(read, write)

    # spinning up worker thread
    thread = threading.Thread(target=can_thread, args=(thread_info, ctx,))
    thread.start()

    can = CAN_Node(thread_info, ctx, thread)

    # basically CAN_Extension.register
    for e in ext:
        e.impl.can = can

    return can

def can_leave(can: CAN_Node):
    # TODO: this is only for closing the socket correctly, CAN stuff is not handled at all!!
    # signal thread via pipe that it should finish
    os.close(can.thread_info.stop_write_fd)

    for ext in can.ctx.extensions:
        ext.on_leave()

    can.thread.join()

def can_route(can: CAN_Node, type_: int, can_addr: int | str, payload: str = ""):
    msg = bson.dumps({
        "type": type_,
        "from": can.ctx.address,
        "can_addr": can_addr,
        "payload": payload
    })

    udp_sock = socket_handling.create_udp()
    # send to can_thread
    udp_sock.sendto(msg, (can.ctx.address, CAN_UDP_PORT))
    socket_handling.sock_close(udp_sock)