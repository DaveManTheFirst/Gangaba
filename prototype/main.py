import random
import socket as sk
import sys
import math
from dataclasses import dataclass
import threading
import signal
import select
import os

import messages
from messages import *
from utils import BITS_TEST

# Constants
DHT_UDP_PORT = 37342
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
            ht: dict[int, str],
            # TODO: create proper struct for neighbor (coordinates, IP)
            neighbors: list[Dht_Neighbor] = []):
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.ht = ht
        self.neighbors = neighbors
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
    assert(ks_dim > 1 and ks_dim <= DHT_KEY_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    # TODO: Find a way that ks_lr is not converted into np.float64 as we loose precision in address
    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(DHT_KEY_BITS / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    ht = dict()

    sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    
    read, write = os.pipe()

    thread_info = Dht_ThreadInfo(sock, read, write)

    ctx = Dht_Context(ks_dim, ks_ul, ks_lr, ht)
    
    # spinning up worker thread
    thread = threading.Thread(target=dht_thread, args=(thread_info, ctx,))
    thread.start()

    return Dht(thread_info, ctx, thread)

def dht_join(known_peers: list[str], rng_seed = None) -> Dht:
    sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)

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
    sock.close()
    sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)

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

def dht_set(dht: Dht, key: object, value: str):
    pass

def dht_get(dht: Dht, key: object) -> str | None:
    pass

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
    
    # what a nice syscall, waits for SIGINT
    signal.sigwait([signal.SIGINT])

    print("\nShutting down...")
    dht_leave(dht)
