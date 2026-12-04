import bson
import numpy as np

from dataclasses import dataclass

from can_types import CAN_Neighbor, CAN_Extension, CAN_Message, CAN_Context, CAN_EXT_HANDLED
from can_config import CAN_VIZ, CAN_VIZ_IP, CAN_UDP_PORT, CAN_KEY_BITS
from result import Result, ERR_BAD_REQUEST_TYPE, FAILURE, BAD_REQUEST_RESULT, ok, err

@dataclass
class OutgoingMessage:
    addr: str
    data: bytes

@dataclass
class JoinResponse:
    giver: CAN_Neighbor
    neighbors: list[CAN_Neighbor]
    ctx: can_core.CAN_Context

import can_utils, can_core, socket_handling

# Message Types
CAN_JOIN_REQUEST = 1
CAN_JOIN_RESPONSE = 2
CAN_NEW_NEIGHBOR = 3

def gen_join_request(position, addr) -> bytes:
    return bson.dumps({
        "type": CAN_JOIN_REQUEST,
        "can_addr": position,
        "from": addr
    })

def gen_new_neighbor_notification(me: CAN_Neighbor, giver: CAN_Neighbor) -> bytes:
    return bson.dumps({
        "type": CAN_NEW_NEIGHBOR,
        "update": [
            giver.to_dict(),
            me.to_dict()
        ]
    })

def rec_join_response(data, ip: str, ext: list[can_core.CAN_Extension]) -> Result[JoinResponse]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == CAN_JOIN_RESPONSE:
        if not d.__contains__("cords"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("neighbors"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("giver"):
            return BAD_REQUEST_RESULT

        return handle_join_response(d, ip, ext)

    return BAD_REQUEST_RESULT

def rec_request(data, ctx: can_core.CAN_Context) -> Result[None | OutgoingMessage]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == CAN_NEW_NEIGHBOR:
        update: list[can_core.CAN_Neighbor] = [can_core.CAN_Neighbor.from_dict(n) for n in d["update"]]
        handle_new_neighbor(ctx, update)
        return ok()

    if not d.__contains__("can_addr"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    pos = d["can_addr"]
    coord = can_utils.get_coordinates(pos, can_core.CAN_KEY_BITS, ctx.ks_dim)

    if coord.is_faulty():
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    # Is this message for someone else?
    if not can_utils.contained_in_hyperrectangle(coord.return_value, (ctx.ks_ul, ctx.ks_lr)):
        # calculate address of next peer
        ret = can_utils.get_closest_neighbor(coord.return_value, ctx)

        if ret.is_faulty():
            return FAILURE

        neighbor = ret.return_value

        return ok(OutgoingMessage(neighbor.ip, data))

    if d["type"] == CAN_JOIN_REQUEST:
        if not d.__contains__("from"):
            return BAD_REQUEST_RESULT
        r = handle_join_request(d["can_addr"], d["from"], ctx)
        if r.is_faulty():
            return FAILURE
        return ok()

    can_core_msg = CAN_Message(
        type=d["type"],
        from_=d["from"],
        can_addr=d["can_addr"],
        payload=d["payload"],
    )

    for ext in ctx.extensions:
        ret: Result[int] = ext.on_recv(can_core_msg)
        if ret.is_faulty():
            return ret
        if ret.return_value == CAN_EXT_HANDLED:
            return ok()

    return err(ERR_BAD_REQUEST_TYPE)

def handle_join_request(position, addr, ctx: CAN_Context) -> Result:
    print("Handling join request")
    ret = can_utils.get_coordinates(position, CAN_KEY_BITS, ctx.ks_dim)

    if ret.is_faulty():
        return FAILURE

    cords = ret.return_value

    # if this request is for us, we need to work with it
    if not can_utils.contained_in_hyperrectangle(cords, (ctx.ks_ul, ctx.ks_lr)):
        return BAD_REQUEST_RESULT

    # split the hyperrectangle into two halves
    r = can_utils.split_hyperrectangle((ctx.ks_ul, ctx.ks_lr), ctx.split_count)
    ctx.split_count += 1

    if not r.success or r.return_value is None:
        return FAILURE

    h1, h2 = r.return_value

    own_half = h1
    ret_half = h2
    if can_utils.contained_in_hyperrectangle(cords, h1):
        own_half = h2
        ret_half = h1

    # update our own coordinates
    ctx.ks_ul = own_half[0]
    ctx.ks_lr = own_half[1]

    extensions: dict[str, str] = {}
    for ext in ctx.extensions:
        ret = ext.on_new_neighbor(ret_half)
        if ret.is_faulty():
            return FAILURE
        extensions[ext.name] = ret.return_value

    # return a response
    resp = bson.dumps({
        "type": CAN_JOIN_RESPONSE,
        "cords": [a.tolist() for a in ret_half],
        "neighbors": [n.to_dict() for n in ctx.neighbors],
        "giver": can_core.CAN_Neighbor(own_half, ctx.address).to_dict(),
        "extensions": extensions,
        "split_count": ctx.split_count,
    })

    socket_handling.sock_tcp_clt_write(addr, can_core.CAN_TCP_PORT, resp)
    if CAN_VIZ:
        udp_sock = socket_handling.create_udp()
        udp_sock.sendto(resp, (CAN_VIZ_IP, CAN_UDP_PORT))
        socket_handling.sock_close(udp_sock)

    # now adjust our own neighbors
    new_neighbors = [can_core.CAN_Neighbor(ret_half, addr)]
    for n in ctx.neighbors:
        if can_utils.border_hyperrectangle(own_half, n.coords):
            new_neighbors.append(n)

    ctx.neighbors = new_neighbors

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    print("Sent coords: {}, {}".format(ret_half[0], ret_half[1]))
    return ok()

def handle_new_neighbor(ctx: CAN_Context, update: list[CAN_Neighbor]):
    ips = [u.ip for u in update]

    ctx.neighbors = [n for n in ctx.neighbors if n.ip not in ips]
    for u in update:
        if can_utils.border_hyperrectangle((ctx.ks_ul, ctx.ks_lr), u.coords):
            ctx.neighbors.append(u)

def handle_join_response(d, ip: str, ext: list[CAN_Extension]) -> Result[JoinResponse]:
    cords = d["cords"]
    ul, lr = np.array(cords[0]), np.array(cords[1])
    giver = can_core.CAN_Neighbor.from_dict(d["giver"])

    neighbors = [giver]
    n_list = [can_core.CAN_Neighbor.from_dict(ng) for ng in d["neighbors"]]
    to_inform = neighbors + n_list
    for n in n_list:
        if can_utils.border_hyperrectangle(cords, n.coords):
            neighbors.append(n)

    ctx = can_core.CAN_Context(ul.shape[0], ul, lr, ip, ext)
    ctx.neighbors = neighbors

    ctx.split_count = d["split_count"]

    # join event on extensions
    for ext in ctx.extensions:
        ret = ext.on_join(d["extensions"][ext.name])
        if ret.is_faulty():
            return FAILURE

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    return ok(JoinResponse(giver, to_inform, ctx))
