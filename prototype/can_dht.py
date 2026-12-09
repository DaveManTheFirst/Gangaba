import numpy as np

import socket_handling as socket_handling, bson, json
import can_utils
from can_types import CAN_Node, CAN_Extension, CAN_Message, CAN_EXT_HANDLED, CAN_EXT_UNKNOWN
from can_config import CAN_TCP_PORT, CAN_KEY_DIM, CAN_KEY_BITS
import can_core

from result import ok, err, Result, FAILURE

DHT_SET = 10
DHT_GET = 11
DHT_POP = 12

class CAN_Dht:
    def __init__(self):
        self.can: CAN_Node | None
        self.ht : dict[str | int, str] = dict()
        self.can_extension = CAN_Extension(
            "dht",
            self,
            on_recv_fn=on_recv,
            on_join_fn=on_join,
            on_neighbor_join_fn=on_neighbor_join,
            on_leave_fn=on_leave,
            on_neighbor_leave_fn=on_neighbor_leave,
        )

def on_recv(dht: CAN_Dht, msg: CAN_Message) -> Result[int]:
    if msg.type in [DHT_GET, DHT_POP]:
        return_message = bson.dumps({
            "result": "failure"
        })

        if msg.can_addr in dht.ht:
            return_message = bson.dumps({
                "result": "success",
                "value": dht.ht[str(msg.can_addr)] if msg.type == DHT_GET else dht.ht.pop(str(msg.can_addr)),
            })

        socket_handling.sock_tcp_clt_write(msg.from_, CAN_TCP_PORT, return_message)
        return ok(CAN_EXT_HANDLED)

    if msg.type == DHT_SET:
        msg_bytes = socket_handling.sock_tcp_clt_read(msg.from_, CAN_TCP_PORT)

        message = bson.loads(msg_bytes)
        if not "value" in message:
            return err("missing field: value")

        dht.ht[str(msg.can_addr)] = message["value"]
        return ok(CAN_EXT_HANDLED)

    return ok(CAN_EXT_UNKNOWN)

def on_join(dht: CAN_Dht, data: str) -> Result:
    new_entries = json.loads(data)
    for (key, value) in new_entries.items():
        dht.ht[str(key)] = value
    return ok()

def on_neighbor_join(dht: CAN_Dht, zone: tuple[np.ndarray, np.ndarray]) -> Result[str]:
    data_to_transfer: dict[str, str] = {}
    for (key, value) in dht.ht.items():
        res = can_utils.get_coordinates(key, CAN_KEY_BITS, CAN_KEY_DIM)
        if res.is_faulty():
            return FAILURE # this would be very bad
        coord = res.return_value
        assert coord is not None
        if can_utils.contained_in_hyperrectangle(coord, zone):
            data_to_transfer[str(key)] = value

    return ok(json.dumps(data_to_transfer))

def on_leave(dht: CAN_Dht) -> Result[str]:
    return ok(json.dumps(dht.ht))

def on_neighbor_leave(dht: CAN_Dht, data: str) -> Result:
    new_entries = json.loads(data)
    for (key, value) in new_entries.items():
        dht.ht[str(key)] = value

    return ok()

def can_dht_set(dht: CAN_Dht, key: int | str, value: str):
    assert dht.can is not None, "can_dht_set: can is None"

    tcp_sock = socket_handling.sock_tcp_srv_create(dht.can.ctx.address, CAN_TCP_PORT)

    can_core.can_route(dht.can, DHT_SET, key)

    conn, _ = tcp_sock.accept()

    tcp_message = bson.dumps({
        "value": value,
    })
    socket_handling.sock_tcp_write(conn, tcp_message)
    socket_handling.sock_close(conn, tcp_sock)

def __can_dht_get(dht: CAN_Dht, key: int | str, pop: bool = False) -> str | None:
    assert dht.can is not None, "__can_dht_get: can is None"

    tcp_sock = socket_handling.sock_tcp_srv_create(dht.can.ctx.address, CAN_TCP_PORT)

    can_core.can_route(dht.can, DHT_POP if pop else DHT_GET, key)

    conn, _ = tcp_sock.accept()
    msg_bytes = socket_handling.sock_tcp_read(conn)
    socket_handling.sock_close(conn, tcp_sock)

    message = bson.loads(msg_bytes)
    if not "result" in message:
        print("Malformed response (missing result)")
        return None
    if message["result"] == "failure":
        return None
    if not "value" in message:
        print("Malformed response (missing value)")
        return None
    return message["value"]

def can_dht_get(dht: CAN_Dht, key: int | str) -> str | None:
    return __can_dht_get(dht, key)

def can_dht_pop(dht: CAN_Dht, key: int | str) -> str | None:
    return __can_dht_get(dht, key, pop=True)