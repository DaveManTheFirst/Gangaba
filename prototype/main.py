import socket as sk
from dataclasses import dataclass
import sys
import math
import numpy as np
import threading

# Constants
DHT_UDP_PORT = 37342
DHT_IP       = "0.0.0.0"
DHT_MAX_DIM  = 16
DHT_MSG_LEN  = 1024

# Maybe rework this into Dht, Dht_Context, Dht_Node, Dht_Neighbor

class Dht:
    def __init__(
        self,
        # UDP socket
        sock: sk.socket,
        # dimensions of the keyspace
        ks_dim: int,
        # upperleft coordinate of the keyspace
        ks_ul: np.array,
        # lowerright coordinate of the keyspace 
        ks_lr: np.array,
        # hash map
        ht: dict[int, str],
        # neighbors (TODO: proper struct for neighbors)
        neighbors: list[any] = [],
        # thread of dht
        thread: threading.Thread = None,
        # stop flag
        should_stop: bool = False):
        
        self.sock = sock
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.ht = ht
        self.neighbors = neighbors
        self.thread = thread
        self.should_stop = should_stop

def dht_thread(dht: Dht):
    dht.sock.bind((DHT_IP, DHT_UDP_PORT))

    while not dht.should_stop:
        data, addr = dht.sock.recvfrom(DHT_MSG_LEN)
        print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {data.decode().strip()}")

    dht.sock.close()

# Initializes a new Dht
def dht_new(ks_dim: int)-> Dht:
    assert(math.log(ks_dim, 2).is_integer()), "ks_dim SHOULD be a power of 2 for proper keyspace initialization."
    assert(ks_dim > 1 and ks_dim <= DHT_MAX_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(128 / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    ht = dict()

    sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEPORT, 1)
    
    dht = Dht(sock, ks_dim, ks_ul, ks_lr, ht)

    dht.thread = threading.Thread(target=dht_thread, args=(dht,))
    
    dht.thread.start()

    return dht 

def dht_join(known_peers: list[str]) -> Dht:
    pass

def dht_leave(dht: Dht):
    # TODO: this is only for closing the socket correctly, Dht stuff is not handled at all!!
    dht.should_stop = True
    dht.thread.join()

def dht_set(dht: Dht, key: any, value: str):
    pass

def dht_get(dht: Dht, key: any) -> str | None:
    pass

def main():
    print("Hello gangaba")
    print(sys.argv)

    dht = dht_new(4)
    print(dht)

    try:
        while True:
            pass
    except KeyboardInterrupt:
        print("\nShutting down...")
        dht_leave(dht)

