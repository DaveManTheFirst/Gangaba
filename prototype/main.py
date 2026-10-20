import socket as sk
from dataclasses import dataclass
import sys
import math
import numpy as np
import threading
import signal
import select
import os

# Constants
DHT_UDP_PORT = 37342
DHT_IP       = "0.0.0.0"
DHT_HASH_LEN = 128
DHT_MAX_DIM  = 16
DHT_MSG_LEN  = 1024

# Maybe rework this into Dht, Dht_Context, Dht_Node, Dht_Neighbor

@dataclass
class Dht_ThreadInfo:
    sock: sk.socket
    stop_out: int

class Dht_Context:
    def __init__(
            self,
            # dims of keyspace
            ks_dim: int,
            # upperleft coordinates of the keyspace
            ks_ul: np.array,
            # lowerright coordinates of the keyspace
            ks_lr: np.array,
            ht: dict[int, str],
            # TODO: create proper struct for neighbor (coordinates, IP)
            neighbors: list[any] = []):
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.ht = ht
        self.neighbors = neighbors

class Dht:
    def __init__(
            self,
            thread_info: Dht_ThreadInfo,
            ctx: Dht_Context,
            stop_in: int,
            thread: threading.Thread):
        
        self.thread_info = thread_info
        self.ctx = ctx
        self.stop_in = stop_in
        self.thread = thread

def dht_thread(info: Dht_ThreadInfo, ctx: Dht_Context):
    info.sock.bind((DHT_IP, DHT_UDP_PORT))
    
    po = select.poll()
    po.register(info.sock, select.POLLIN)
    po.register(info.stop_out, select.POLLIN)

    while True:
        fds, _ = zip(*po.poll()) # second argument are event masks to respective fd
        
        # message through pipe received
        if info.stop_out in fds:
            break
        # poll returned empty list
        elif len(fds) == 0:
            continue
        
        # socket must hold data to read --> request / response!
        # By the way we should only receive messages here and process them by subsequent functions.
        # Any wait for incoming info should be handled by a state machine and not any other sock.recvfrom (to be discussed)
        data, addr = info.sock.recvfrom(DHT_MSG_LEN)
        print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {data.decode().strip()}")
        
        # TODO: process request further
    
    os.close(info.stop_out)
    info.sock.close()

# Initializes a new Dht
def dht_new(ks_dim: int)-> Dht:
    assert(math.log(ks_dim, 2).is_integer()), "ks_dim SHOULD be a power of 2 for proper keyspace initialization."
    assert(ks_dim > 1 and ks_dim <= DHT_MAX_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(DHT_HASH_LEN / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    ht = dict()

    sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEPORT, 1)
    
    r, w = os.pipe()

    thread_info = Dht_ThreadInfo(sock, r)

    ctx = Dht_Context(ks_dim, ks_ul, ks_lr, ht)
    
    # spinning up worker thread
    thread = threading.Thread(target=dht_thread, args=(thread_info, ctx,))
    thread.start()

    return Dht(thread_info, ctx, w, thread)

def dht_join(known_peers: list[str]) -> Dht:
    pass

def dht_leave(dht: Dht):
    # TODO: this is only for closing the socket correctly, Dht stuff is not handled at all!!
    # signal thread via pipe that it should finish
    os.write(dht.stop_in, b"\0")
    os.close(dht.stop_in)
    dht.thread.join()

def dht_set(dht: Dht, key: any, value: str):
    pass

def dht_get(dht: Dht, key: any) -> str | None:
    pass

condition = threading.Condition()

def main():
    print("Hello from gangaba!")
    print(sys.argv)
    
    dht = dht_new(4)
    
    # what a nice syscall, waits for SIGINT
    signal.sigwait([signal.SIGINT])

    print("\nShutting down...")
    dht_leave(dht)
