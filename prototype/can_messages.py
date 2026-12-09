import bson
import numpy as np

from dataclasses import dataclass

from can_types import CAN_Neighbor, CAN_Extension, CAN_Message, CAN_Context, CAN_EXT_HANDLED
from can_config import CAN_VIZ, CAN_VIZ_IP, CAN_UDP_PORT, CAN_KEY_BITS, CAN_TCP_PORT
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
CAN_MERGE_REQUEST = 4
CAN_NEIGHBOR_MERGED = 5

def gen_join_request(position, addr) -> bytes:
    return bson.dumps({
        "type": CAN_JOIN_REQUEST,
        "can_addr": position,
        "from": addr
    })

def gen_merge_request(from_: CAN_Neighbor) -> bytes:
    return bson.dumps({
        "type": CAN_MERGE_REQUEST,
        "from": from_.to_dict(),
    })

def gen_new_neighbor_notification(me: CAN_Neighbor, giver: CAN_Neighbor) -> bytes:
    return bson.dumps({
        "type": CAN_NEW_NEIGHBOR,
        "update": [
            giver.to_dict(),
            me.to_dict()
        ]
    })

def gen_neighbor_merged_notification(left: CAN_Neighbor, merged: CAN_Neighbor) -> bytes:
    return bson.dumps({
        "type": CAN_NEIGHBOR_MERGED,
        "left": left.to_dict(),
        "merged": merged.to_dict(),
    })

def rec_join_response(data, ip: str, ext: list[can_core.CAN_Extension]) -> Result[JoinResponse]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == CAN_JOIN_RESPONSE:
        if not d.__contains__("zone"):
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
        if not d.__contains__("update"):
            return BAD_REQUEST_RESULT
        update: list[can_core.CAN_Neighbor] = [CAN_Neighbor.from_dict(n) for n in d["update"]]
        update_neighbors(ctx, update)
        return ok()

    if d["type"] == CAN_MERGE_REQUEST:
        if not d.__contains__("from"):
            return BAD_REQUEST_RESULT

        from_ = CAN_Neighbor.from_dict(d["from"])
        msg_bytes = socket_handling.sock_tcp_clt_read(from_.ip, CAN_TCP_PORT)
        data = bson.loads(msg_bytes)
        neighbors = [CAN_Neighbor.from_dict(n) for n in data["neighbors"]]
        extensions: dict[str, str] = data["extensions"]

        return handle_merge_request(ctx, from_, neighbors, extensions)

    if d["type"] == CAN_NEIGHBOR_MERGED:
        if not d.__contains__("left"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("merged"):
            return BAD_REQUEST_RESULT

        left = CAN_Neighbor.from_dict(d["left"])
        merged = CAN_Neighbor.from_dict(d["merged"])
        ctx.neighbors = [ n for n in ctx.neighbors if n.ip not in [ left.ip, merged.ip ] ]
        ctx.neighbors.append(merged)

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
    if not can_utils.contained_in_hyperrectangle(coord.unwrap(), (ctx.ks_ul, ctx.ks_lr)):
        # calculate address of next peer
        ret = can_utils.get_closest_neighbor(coord.unwrap(), ctx)

        if ret.is_faulty():
            return FAILURE

        neighbor = ret.unwrap()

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
        if ret.unwrap() == CAN_EXT_HANDLED:
            return ok()

    return err(ERR_BAD_REQUEST_TYPE)

def handle_join_request(position, addr, ctx: CAN_Context) -> Result:
    print("Handling join request")
    ret = can_utils.get_coordinates(position, CAN_KEY_BITS, ctx.ks_dim)

    if ret.is_faulty():
        return FAILURE

    cords = ret.unwrap()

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
        ret = ext.on_neighbor_join(ret_half)
        if ret.is_faulty():
            return FAILURE
        extensions[ext.name] = ret.unwrap()

    # return a response
    resp = bson.dumps({
        "type": CAN_JOIN_RESPONSE,
        "zone": [a.tolist() for a in ret_half],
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
        if can_utils.border_hyperrectangle(own_half, n.zone):
            new_neighbors.append(n)

    ctx.neighbors = new_neighbors

    print("New zone: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    print("Sent zone: {}, {}".format(ret_half[0], ret_half[1]))
    return ok()

def update_neighbors(ctx: CAN_Context, update: list[CAN_Neighbor]):
    ips = [u.ip for u in update]

    ctx.neighbors = [n for n in ctx.neighbors if n.ip not in ips and n.ip != ctx.address]
    for u in update:
        if can_utils.border_hyperrectangle((ctx.ks_ul, ctx.ks_lr), u.zone):
            ctx.neighbors.append(u)

def handle_join_response(d, ip: str, ext: list[CAN_Extension]) -> Result[JoinResponse]:
    cords = d["zone"]
    ul, lr = np.array(cords[0]), np.array(cords[1])
    giver = can_core.CAN_Neighbor.from_dict(d["giver"])

    neighbors = [giver]
    n_list = [can_core.CAN_Neighbor.from_dict(ng) for ng in d["neighbors"]]
    to_inform = neighbors + n_list
    for n in n_list:
        if can_utils.border_hyperrectangle(cords, n.zone):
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

def handle_merge_request(ctx: CAN_Context, from_: CAN_Neighbor, neighbors: list[CAN_Neighbor], extensions: dict[str, str]) -> Result:
    assert can_utils.are_zones_mergeable((ctx.ks_ul, ctx.ks_lr), from_.zone, ctx.split_count), "requested neighbor's zone not mergeable with own one"

    # simple but effective
    # this assumes mergeability as upper assert suggests
    if np.all(ctx.ks_ul <= from_.zone[0]):
        ctx.ks_lr = from_.zone[1]
    else:
        ctx.ks_ul = from_.zone[0]

    ctx.split_count -= 1

    ctx.neighbors = [ n for n in neighbors if n.ip != from_.ip ]
    update_neighbors(ctx, neighbors)

    message = gen_neighbor_merged_notification(from_, CAN_Neighbor((ctx.ks_ul, ctx.ks_lr), ctx.address))
    udp_sock = socket_handling.create_udp()
    for neighbor in ctx.neighbors:
        udp_sock.sendto(message, (neighbor.ip, CAN_UDP_PORT))

    for ext in ctx.extensions:
        ret = ext.on_neighbor_leave(extensions[ext.name])
        assert not ret.is_faulty(), "upsie daisy"

    return ok()