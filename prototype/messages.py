import bson
import numpy as np

import utils
import main
from result import Result, ERR_BAD_REQUEST_TYPE, FAILURE, BAD_REQUEST_RESULT



def gen_join_request(position, addr) -> bytes:
    return bson.dumps({
        "type": "join",
        "position": position,
        "address": addr
    })

def rec_request(data, ctx: main.Dht_Context | None) -> Result:
    d = bson.loads(data)

    if not d.__contains__("type"):
        # TODO: if we want some logging or error handling
        return BAD_REQUEST_RESULT

    if d["type"] == "join":
        if not d.__contains__("position"):
            return BAD_REQUEST_RESULT
        if not d.__contains__("address"):
            return BAD_REQUEST_RESULT
        if ctx is None:
            return FAILURE
        r = handle_join_request(d["position"], d["address"], ctx)
        r.send_to = True
        return r
    if d["type"] == "join_response":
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

def handle_join_request(position, addr, ctx: main.Dht_Context) -> Result[bytes]:
    print("Handling join request")
    cords = utils.coordinates_from_unhashed_position(position, main.DHT_HASH_LEN, ctx.ks_dim)

    # if this request is for us, we need to work with it, if not, send it away to someone else
    # TODO: we can for now assume that this request is for us
    if not utils.contained_in_hyperrectangle(cords, (ctx.ks_ul, ctx.ks_lr)):
        # TODO: send away
        return FAILURE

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
        "type": "join_response",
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

    print("New coords: {}; {}".format(ctx.ks_ul, ctx.ks_lr))
    print("Sent coords: {}; {}".format(ret_half[0], ret_half[1]))
    return Result(success=True, return_value=resp, error_msg=None)

def handle_join_response(d) -> Result[main.Dht_Context]:
    cords = d["cords"]
    ul, lr = np.array(cords[0]), np.array(cords[1])

    neighbors = [main.Dht_Neighbor.from_dict(d["giver"])]
    n_list = [main.Dht_Neighbor.from_dict(ng) for ng in d["neighbors"]]
    for n in n_list:
        if utils.border_hyperrectangle(cords, n.coords):
            neighbors.append(n)

    ctx = main.Dht_Context(ul.shape[0], ul, lr, d["data"])
    ctx.neighbors = neighbors

    print("New coords: {}; {}".format(ctx.ks_ul, ctx.ks_lr))
    return Result(success=True, return_value=ctx, error_msg=None)
