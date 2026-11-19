import bson
import numpy as np

from dataclasses import dataclass

import socket_handling
import utils
import main
from result import Result, ERR_BAD_REQUEST_TYPE, FAILURE, BAD_REQUEST_RESULT, ok, err


@dataclass
class OutgoingMessage:
    addr: str
    data: bytes

# Message Types
DHT_MT_JOIN_REQUEST = 1
DHT_MT_JOIN_RESPONSE = 2
DHT_MT_NEW_NEIGHBOR = 3
DHT_MT_SET = 4
DHT_MT_GET = 5
DHT_MT_SUB = 6
DHT_MT_PUB_ROUTE = 7
DHT_MT_PUB_ANNOUNCE = 8

def get_sub_request(addr: str, topic: str):
    return bson.dumps({
        "type": DHT_MT_SUB,
        "address": addr,
        "position": topic
    })

def get_pub_announce_request(topic: str, addr: str):
    return bson.dumps({
        "type": DHT_MT_PUB_ANNOUNCE,
        "address": addr,
        "position": topic
    })

def get_pub_route_request(topic: str | int, addr: str):
    return bson.dumps({
        "type": DHT_MT_PUB_ROUTE,
        "address": addr,
        "position": topic
    })

def gen_join_request(position, addr) -> bytes:
    return bson.dumps({
        "type": DHT_MT_JOIN_REQUEST,
        "position": position,
        "address": addr
    })

def gen_new_neighbor_notification(me: main.Dht_Neighbor, giver: main.Dht_Neighbor) -> bytes:
    return bson.dumps({
        "type": DHT_MT_NEW_NEIGHBOR,
        "update": [
            giver.to_dict(),
            me.to_dict()
        ]
    })

def gen_get_request(my_address: str, key: int | str):
    return bson.dumps({
        "type": DHT_MT_GET,
        "issuer": my_address,
        "position": key
    })

def gen_set_request(my_address: str, key: int | str):
    return bson.dumps({
        "type": DHT_MT_SET,
        "issuer": my_address,
        "position": key
    })

def rec_join_response(data) -> Result[tuple[main.Dht_Context, list[main.Dht_Neighbor]]]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == DHT_MT_JOIN_RESPONSE:
        if not d.__contains__("cords"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("neighbors"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("data"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("giver"):
            return BAD_REQUEST_RESULT

        return handle_join_response(d)

    return Result(success=False, return_value=None, error_msg=ERR_BAD_REQUEST_TYPE)

def rec_request(data, ctx: main.Dht_Context) -> Result[None | OutgoingMessage]:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == DHT_MT_NEW_NEIGHBOR:
        update: list[main.Dht_Neighbor] = [ main.Dht_Neighbor.from_dict(n) for n in d["update"] ]
        handle_new_neighbor(ctx, update)
        return ok(None)

    if not d.__contains__("position"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    pos = d["position"]
    coord = utils.get_coordinates(pos, main.DHT_KEY_BITS, ctx.ks_dim)

    if coord.is_faulty():
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    # this message is for us, even though it is not in our hyperrectangle
    if d["type"] == DHT_MT_PUB_ANNOUNCE:
        if not d.__contains__("address"):
            return err(ERR_BAD_REQUEST_TYPE)

        addr = d["address"]
        msg_bytes = socket_handling.sock_tcp_clt_read(addr, main.DHT_TCP_PORT)

        for sub in ctx.subscribed:
            if sub.topic == pos:
                sub.callback(pos, bson.loads(msg_bytes))

        return ok(None)

    # Is this message for someone else?
    if not utils.contained_in_hyperrectangle(coord.return_value, (ctx.ks_ul, ctx.ks_lr)):
        # calculate address of next peer
        ret = utils.get_closest_neighbor(coord.return_value, ctx)

        if ret.is_faulty():
            return FAILURE

        neighbor = ret.return_value

        return ok(OutgoingMessage(neighbor.ip, data))

    if d["type"] == DHT_MT_JOIN_REQUEST:
        if not d.__contains__("address"):
            return BAD_REQUEST_RESULT
        r = handle_join_request(d["position"], d["address"], ctx)
        if r.is_faulty():
            return FAILURE
        return ok(OutgoingMessage(d["address"], r.return_value))

    if d["type"] == DHT_MT_GET:
        if not d.__contains__("issuer"):
            return BAD_REQUEST_RESULT

        addr = d["issuer"]
        key = pos

        message = bson.dumps({
            "result": "failure"
        })

        if key in ctx.ht:
            message = bson.dumps({
                "result": "success",
                "value": ctx.ht[key],
            })

        socket_handling.sock_tcp_clt_write(addr, main.DHT_TCP_PORT, message)
        return ok(None)

    if d["type"] == DHT_MT_SET:
        addr = d["issuer"]
        key = pos

        msg_bytes = socket_handling.sock_tcp_clt_read(addr, main.DHT_TCP_PORT)

        message = bson.loads(msg_bytes)
        if not "value" in message:
            return FAILURE

        ctx.ht[key] = message["value"]
        return ok(None)

    if d["type"] == DHT_MT_SUB:
        if not d.__contains__("address"):
            return err(ERR_BAD_REQUEST_TYPE)

        con = False
        for sub in ctx.subscribers:
            if sub.topic == pos:
                sub.active = True
                sub.addr = d["address"]
                con = True

        if not con:
            sub = main.Dht_Subscriber(pos, d["address"], True)
            ctx.subscribers.append(sub)

        return ok(None)

    if d["type"] == DHT_MT_PUB_ROUTE:
        if not d.__contains__("address"):
            return err(ERR_BAD_REQUEST_TYPE)

        addr = d["address"]
        msg_bytes = socket_handling.sock_tcp_clt_read(addr, main.DHT_TCP_PORT)

        main.dht_pub(ctx, pos, bson.loads(msg_bytes), True)

        return ok(None)

    return err(ERR_BAD_REQUEST_TYPE)

def handle_join_request(position, addr, ctx: main.Dht_Context) -> Result[bytes]:
    print("Handling join request")
    ret = utils.get_coordinates(position, main.DHT_KEY_BITS, ctx.ks_dim)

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

    # TODO: gather our own data
    s_ht = dict()

    # update our own coordinates
    ctx.ks_ul = own_half[0]
    ctx.ks_lr = own_half[1]

    # return a response
    resp = bson.dumps({
        "type": DHT_MT_JOIN_RESPONSE,
        "cords": [a.tolist() for a in ret_half],
        "neighbors": [n.to_dict() for n in ctx.neighbors],
        "data": s_ht,
        "giver": main.Dht_Neighbor(own_half, ctx.address).to_dict(),
    })

    # now adjust our own neighbors
    new_neighbors = [main.Dht_Neighbor(ret_half, addr)]
    for n in ctx.neighbors:
        if utils.border_hyperrectangle(own_half, n.coords):
            new_neighbors.append(n)

    ctx.neighbors = new_neighbors

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    print("Sent coords: {}, {}".format(ret_half[0], ret_half[1]))
    return Result(success=True, return_value=resp, error_msg=None)

def handle_new_neighbor(ctx: main.Dht_Context, update: list[main.Dht_Neighbor]):
    ips = [u.ip for u in update]

    ctx.neighbors = [n for n in ctx.neighbors if n.ip not in ips]
    for u in update:
        if utils.border_hyperrectangle((ctx.ks_ul, ctx.ks_lr), u.coords):
            ctx.neighbors.append(u)

def handle_join_response(d) -> Result[tuple[main.Dht_Context, list[main.Dht_Neighbor]]]:
    cords = d["cords"]
    ul, lr = np.array(cords[0]), np.array(cords[1])

    neighbors = [main.Dht_Neighbor.from_dict(d["giver"])]
    n_list = [main.Dht_Neighbor.from_dict(ng) for ng in d["neighbors"]]
    for n in n_list:
        if utils.border_hyperrectangle(cords, n.coords):
            neighbors.append(n)

    ctx = main.Dht_Context(ul.shape[0], ul, lr, d["data"])
    ctx.neighbors = neighbors

    print("New coords: {}, {}".format(ctx.ks_ul, ctx.ks_lr))
    return Result(success=True, return_value=(ctx, n_list), error_msg=None)
