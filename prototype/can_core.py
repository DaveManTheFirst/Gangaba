import random
import math
import threading
import select
import os
import bson

import numpy as np

import can_utils
import socket_handling
import can_messages
from can_messages import OutgoingMessage
from can_types import CAN_Context, CAN_Node, CAN_Neighbor, CAN_ThreadInfo, CAN_Extension
from can_config import CAN_IP, CAN_TCP_PORT, CAN_UDP_PORT, CAN_MSG_LEN, CAN_KEY_BITS, CAN_KEY_DIM

# Maybe rework this into CAN, CAN_Context, CAN_Node, CAN_Neighbor

def can_thread(ti: CAN_ThreadInfo, ctx: CAN_Context):
    udp_sock = socket_handling.create_udp()
    udp_sock.bind((CAN_IP, CAN_UDP_PORT))

    po = select.poll()
    po.register(udp_sock, select.POLLIN)
    po.register(ti.stop_read_fd, select.POLLIN)

    while True:
        print("Coordinates:", (ctx.ks_ul, ctx.ks_lr))
        print("Neighbors:", ctx.neighbors)

        fdev = po.poll()

        if not fdev:
            continue

        # message through pipe received
        if any(fd == ti.stop_read_fd for fd, _ in fdev):
            break
        # poll returned empty list
        if any(fd == udp_sock.fileno() for fd, _ in fdev):
            # socket must hold data to read --> request / response!
            # By the way we should only receive messages here and process them by subsequent functions.
            # Any wait for incoming info should be handled by a state machine and not any other sock.recvfrom (to be discussed)
            data, addr = udp_sock.recvfrom(CAN_MSG_LEN)
            print(f"Received message with {len(data)} bytes from {addr[0]}(:{addr[1]}): {bson.loads(data)}")

            res = can_messages.rec_request(data, ctx)

            # check if handler was successful and send data to peer if needed
            if res.success and type(res.return_value) is OutgoingMessage:
                out = res.return_value
                b = udp_sock.sendto(out.data, (out.addr, CAN_UDP_PORT))
                print("Sent", b, "bytes to", out.addr, ", message =", bson.loads(out.data))

            elif not res.success:
                print("Failed to process received message:", res.error_msg)

    os.close(ti.stop_read_fd)
    udp_sock.close()

# Initializes a new CAN
def can_new(ks_dim: int, ext: list[CAN_Extension])-> CAN_Node:
    assert(math.log(ks_dim, 2).is_integer()), "ks_dim SHOULD be a power of 2 for proper keyspace initialization."
    assert(1 < ks_dim <= CAN_KEY_DIM), f"ks_dim MUST be 2, 4, 8 or 16."

    # TODO: Find a way that ks_lr is not converted into np.float64 as we loose precision in address
    ks_ul = np.zeros(ks_dim)
    ks_lr = np.ones(ks_dim) * 2**(CAN_KEY_BITS / ks_dim) # for ks_dim = 2: each coordinate can be between 0 and 2**64

    read, write = os.pipe()

    thread_info = CAN_ThreadInfo(read, write)

    ctx = CAN_Context(ks_dim, ks_ul, ks_lr, CAN_IP, ext)

    # spinning up worker thread
    thread = threading.Thread(target=can_thread, args=(thread_info, ctx,))
    thread.start()

    can = CAN_Node(thread_info, ctx, thread)

    # basically CAN_Extension.register
    for e in ext:
        e.impl.can = can

    return can

def can_join(known_peers: list[str], ext: list[CAN_Extension], rng_seed = None) -> CAN_Node:
    udp_sock = socket_handling.create_udp()

    # for joining, multiple things need to happen:
    # we send a request with a randomly generated position
    if rng_seed is not None:
        random.seed(rng_seed)
    r = random.randint(0, 2 ** CAN_KEY_BITS)

    mess = can_messages.gen_join_request(r, CAN_IP)

    tcp_sock = socket_handling.sock_tcp_srv_create(CAN_IP, CAN_TCP_PORT)
    # TODO: get rid of static port, save port in CAN_Neighbor struct
    udp_sock.sendto(mess, (known_peers[0], CAN_UDP_PORT))
    # handle function calculates coords and data and updates neighbours
    conn, _ = tcp_sock.accept()
    data = socket_handling.sock_tcp_read(conn)
    socket_handling.sock_close(conn, tcp_sock)

    r = can_messages.rec_join_response(data, CAN_IP, ext)

    if r.success:
        resp = r.return_value
        print("Join successful")
    else:
        raise Exception("Join failed")

    assert resp is not None

    print(f"Received join response: {bson.loads(data)}")

    giver_ip = resp.giver.ip
    giver = None
    for n in resp.ctx.neighbors:
        if n.ip == giver_ip:
            giver = n

    assert giver is not None

    me = CAN_Neighbor((resp.ctx.ks_ul, resp.ctx.ks_lr), resp.ctx.address)

    message = can_messages.gen_new_neighbor_notification(me, giver)
    for n in resp.neighbors:
        udp_sock.sendto(message, (n.ip, CAN_UDP_PORT))

    socket_handling.sock_close(udp_sock)

    # then start thread
    read, write = os.pipe()
    thread_info = CAN_ThreadInfo(read, write)

    # spinning up worker thread
    thread = threading.Thread(target=can_thread, args=(thread_info, resp.ctx,))
    thread.start()

    can = CAN_Node(thread_info, resp.ctx, thread)

    # basically CAN_Extension.register
    for e in ext:
        e.impl.can = can

    return can

def can_leave(can: CAN_Node):
    # TODO: this is only for closing the socket correctly, CAN stuff is not handled at all!!
    # signal thread via pipe that it should finish
    os.close(can.thread_info.stop_write_fd)
    can.thread.join() # this could lead to lost UDP packages but anyway

    if len(can.ctx.neighbors) == 0:
        print("The last one standing falls!")
        return

    extensions: dict[str, str] = {}

    for ext in can.ctx.extensions:
        res = ext.on_leave()
        assert not res.is_faulty(), "whyyy"
        extensions[ext.name] = res.unwrap()

    res = can_utils.find_neighbor_for_merge(can.ctx)
    assert not res.is_faulty(), "please be true"
    neighbor = res.unwrap()

    request = can_messages.gen_merge_request(CAN_Neighbor((can.ctx.ks_ul, can.ctx.ks_lr), can.ctx.address))
    tcp_sock = socket_handling.sock_tcp_srv_create(can.ctx.address, CAN_TCP_PORT)
    udp_sock = socket_handling.create_udp()
    udp_sock.sendto(request, (neighbor.ip, CAN_UDP_PORT))
    socket_handling.sock_close(udp_sock)

    message = bson.dumps({
        "neighbors": [ n.to_dict() for n in can.ctx.neighbors ],
        "extensions": extensions
    })
    conn, _ = tcp_sock.accept()
    socket_handling.sock_tcp_write(conn, message)
    socket_handling.sock_close(tcp_sock, conn)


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