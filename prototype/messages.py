import bson
import numpy as np

from dataclasses import dataclass

import utils
import can
from result import Result, ERR_BAD_REQUEST_TYPE, FAILURE, BAD_REQUEST_RESULT, ok, err


@dataclass
class OutgoingMessage:
    addr: str
    data: bytes

# Message Types
DHT_MT_JOIN_REQUEST = 1
DHT_MT_JOIN_RESPONSE = 2
DHT_MT_NEW_NEIGHBOR = 3
def gen_join_request(position, addr) -> bytes:
    return bson.dumps({
        "type": DHT_MT_JOIN_REQUEST,
        "can_addr": position,
        "from": addr
    })

def gen_new_neighbor_notification(me: can.CAN_Neighbor, giver: can.CAN_Neighbor) -> bytes:
    return bson.dumps({
        "type": DHT_MT_NEW_NEIGHBOR,
        "update": [
            giver.to_dict(),
            me.to_dict()
        ]
    })

def rec_join_response(data, ext: list[can.CAN_Extension]) -> Result[tuple[can.CAN_Context, list[can.CAN_Neighbor]]]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == DHT_MT_JOIN_RESPONSE:
        if not d.__contains__("cords"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("neighbors"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("giver"):
            return BAD_REQUEST_RESULT

        return handle_join_response(d, ext)

    return Result(success=False, return_value=None, error_msg=ERR_BAD_REQUEST_TYPE)

def rec_request(data, ctx: can.CAN_Context) -> Result[None | OutgoingMessage]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == DHT_MT_NEW_NEIGHBOR:
        update: list[can.CAN_Neighbor] = [can.CAN_Neighbor.from_dict(n) for n in d["update"]]
        handle_new_neighbor(ctx, update)
        return ok()

    if not d.__contains__("can_addr"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    pos = d["can_addr"]
    coord = utils.get_coordinates(pos, can.CAN_KEY_BITS, ctx.ks_dim)

    if coord.is_faulty():
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    # Is this message for someone else?
    if not utils.contained_in_hyperrectangle(coord.return_value, (ctx.ks_ul, ctx.ks_lr)):
        # calculate address of next peer
        ret = utils.get_closest_neighbor(coord.return_value, ctx)

        if ret.is_faulty():
            return FAILURE

        neighbor = ret.return_value

        return ok(OutgoingMessage(neighbor.ip, data))

    if d["type"] == DHT_MT_JOIN_REQUEST:
        if not d.__contains__("from"):
            return BAD_REQUEST_RESULT
        r = handle_join_request(d["can_addr"], d["from"], ctx)
        if r.is_faulty():
            return FAILURE
        return ok(OutgoingMessage(d["from"], r.return_value))

    can_msg = can.CAN_Message(
        type=d["type"],
        from_=d["from"],
        can_addr=d["can_addr"],
        payload=d["payload"],
    )

    for ext in ctx.extensions:
        ret: Result[int] = ext.on_recv(can_msg)
        if ret.is_faulty():
            return ret
        if ret.return_value == can.CAN_EXT_HANDLED:
            return ok()

    return err(ERR_BAD_REQUEST_TYPE)

def handle_join_request(position, addr, ctx: can.CAN_Context) -> Result[bytes]:
    print("Handling join request")
    ret = utils.get_coordinates(position, can.CAN_KEY_BITS, ctx.ks_dim)

    if ret.is_faulty():
        return FAILURE

    cords = ret.return_value

    # if this request is for us, we need to work with it
    if not utils.contained_in_hyperrectangle(cords, (ctx.ks_ul, ctx.ks_lr)):
        return BAD_REQUEST_RESULT

    # split the hyperrectangle into two halves
    r = utils.split_hyperrectangle((ctx.ks_ul, ctx.ks_lr))

    if not r.success or r.return_value is None:
        return FAILURE

    h1, h2 = r.return_value

    own_half = h1
    ret_half = h2
    if utils.contained_in_hyperrectangle(cords, h1):
        own_half = h2
        ret_half = h1

    # update our own coordinates
    ctx.ks_ul = own_half[0]
    ctx.ks_lr = own_half[1]

    # return a response
    resp = bson.dumps({
        "type": DHT_MT_JOIN_RESPONSE,
        "cords": [a.tolist() for a in ret_half],
        "neighbors": [n.to_dict() for n in ctx.neighbors],
        "giver": can.CAN_Neighbor(own_half, ctx.address).to_dict(),
    })

    # now adjust our own neighbors
    new_neighbors = [can.CAN_Neighbor(ret_half, addr)]
    for n in ctx.neighbors:
        if utils.border_hyperrectangle(own_half, n.coords):
            new_neighbors.append(n)

    ctx.neighbors = new_neighbors

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    print("Sent coords: {}, {}".format(ret_half[0], ret_half[1]))
    return Result(success=True, return_value=resp, error_msg=None)

def handle_new_neighbor(ctx: can.CAN_Context, update: list[can.CAN_Neighbor]):
    ips = [u.ip for u in update]

    ctx.neighbors = [n for n in ctx.neighbors if n.ip not in ips]
    for u in update:
        if utils.border_hyperrectangle((ctx.ks_ul, ctx.ks_lr), u.coords):
            ctx.neighbors.append(u)

    # TODO: new_neighbor event on extensions

def handle_join_response(d, ext: list[can.CAN_Extension]) -> Result[tuple[can.CAN_Context, list[can.CAN_Neighbor]]]:
    cords = d["cords"]
    ul, lr = np.array(cords[0]), np.array(cords[1])

    neighbors = [can.CAN_Neighbor.from_dict(d["giver"])]
    n_list = [can.CAN_Neighbor.from_dict(ng) for ng in d["neighbors"]]
    for n in n_list:
        if utils.border_hyperrectangle(cords, n.coords):
            neighbors.append(n)

    ctx = can.CAN_Context(ul.shape[0], ul, lr, ext)
    ctx.neighbors = neighbors

    # TODO: join event on extensions

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    return Result(success=True, return_value=(ctx, n_list), error_msg=None)
