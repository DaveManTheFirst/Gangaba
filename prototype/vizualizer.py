from dataclasses import dataclass
import matplotlib
matplotlib.use("QtAgg")

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

import socket
import select
import os
import threading
import bson

import main, messages

VIZ_IP = main.DHT_VIZ_IP
VIZ_PORT = main.DHT_UDP_PORT
VIZ_MSG_LEN = main.DHT_MSG_LEN

nodes = []

@dataclass
class Dht_Node:
    ul: tuple[int, int]
    lr: tuple[int, int]

def rec_req(data: bytes):
    global nodes
    d = bson.loads(data)

    if not d.__contains__("type"):
        return False
    if not d["type"] == messages.DHT_MT_JOIN_RESPONSE:
        return False
    if not d.__contains__("cords"):
        return False
    if not d.__contains__("neighbors"):
        return False
    if not d.__contains__("data"):
        return False
    if not d.__contains__("giver"):
        return False

    c1 = d["cords"]
    c2 = main.Dht_Neighbor.from_dict(d["giver"]).coords

    n1 = Dht_Node(c1[0], c1[1])
    n2 = Dht_Node(c2[0], c2[1])

    nodes = [n for n in nodes if not (n1.ul[0] == n.ul[0] and n1.ul[1] == n.ul[1]) and not (n2.ul[0] == n.ul[0] and n2.ul[1] == n.ul[1])]
    nodes.append(n1)
    nodes.append(n2)

    return True


def run(sock: socket.socket, stop_rd_fd: int, stop_wr_fd: int, ax):
    sock.bind((VIZ_IP, VIZ_PORT))

    po = select.poll()
    po.register(sock, select.POLLIN)
    po.register(stop_rd_fd, select.POLLIN)

    while True:
        fdev = po.poll()

        if not fdev:
            continue

        # message through pipe received
        if any(fd == stop_rd_fd for fd, _ in fdev):
            break
        # poll returned empty list
        if any(fd == sock.fileno() for fd, _ in fdev):
            # socket must hold data to read --> request / response!
            # By the way we should only receive messages here and process them by subsequent functions.
            # Any wait for incoming info should be handled by a state machine and not any other sock.recvfrom (to be discussed)
            data, addr = sock.recvfrom(VIZ_MSG_LEN)
            print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

            if not rec_req(data):
                continue

            for i, n in enumerate(nodes):
                color = plt.cm.viridis(i / len(nodes))
                x1, y1 = n.ul
                x2, y2 = n.lr
                square = Rectangle((x1, y2),
                                    x2 - x1,
                                    y1 - y2,
                                   facecolor=color,
                                   edgecolor="black")
                ax.add_patch(square)

            plt.pause(0.01)

    os.close(stop_rd_fd)
    sock.close()

plt.ion()
fig, ax = plt.subplots()
fig.canvas.manager.set_window_title("DHT VIZ")
ax.set_xlim(0, 2 ** (main.DHT_KEY_BITS / main.DHT_KEY_DIM))
ax.set_ylim(0, 2 ** (main.DHT_KEY_BITS / main.DHT_KEY_DIM))
ax.set_aspect("equal")
ax.grid(True)
plt.show(block=False)


sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
read, write = os.pipe()

 # spinning up worker thread
run(sock, read, write, ax)