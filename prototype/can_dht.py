import socket_handling, bson

from can import CAN_Node, can_route, CAN_TCP_PORT, CAN_Extension, CAN_Message, CAN_EXT_HANDLED, CAN_EXT_UNKNOWN

from result import ok, err, Result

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
            on_new_neighbor_fn=on_new_neighbor,
            on_leave_fn=on_leave
        )

def on_recv(dht: CAN_Dht, msg: CAN_Message) -> Result[int]:
    if msg.type in [DHT_GET, DHT_POP]:
        return_message = bson.dumps({
            "result": "failure"
        })

        if msg.can_addr in dht.ht:
            return_message = bson.dumps({
                "result": "success",
                "value": dht.ht[msg.can_addr] if msg.type == DHT_GET else dht.ht.pop(msg.can_addr),
            })

        socket_handling.sock_tcp_clt_write(msg.from_, CAN_TCP_PORT, return_message)
        return ok(CAN_EXT_HANDLED)

    if msg.type == DHT_SET:
        msg_bytes = socket_handling.sock_tcp_clt_read(msg.from_, CAN_TCP_PORT)

        message = bson.loads(msg_bytes)
        if not "value" in message:
            return err("missing field: value")

        dht.ht[msg.can_addr] = message["value"]
        return ok(CAN_EXT_HANDLED)

    return ok(CAN_EXT_UNKNOWN)

def on_join(dht: CAN_Dht):
    pass

def on_new_neighbor(dht: CAN_Dht):
    pass

def on_leave(dht: CAN_Dht):
    pass

def can_dht_set(dht: CAN_Dht, key: int | str, value: str):
    assert dht.can is not None, "can_dht_set: can is None"

    tcp_sock = socket_handling.sock_tcp_srv_create(dht.can.ctx.address, CAN_TCP_PORT)

    can_route(dht.can, DHT_SET, key)

    conn, _ = tcp_sock.accept()

    tcp_message = bson.dumps({
        "value": value,
    })
    socket_handling.sock_tcp_write(conn, tcp_message)
    socket_handling.sock_close(tcp_sock)

def __can_dht_get(dht: CAN_Dht, key: int | str, pop: bool = False) -> str | None:
    assert dht.can is not None, "__can_dht_get: can is None"

    tcp_sock = socket_handling.sock_tcp_srv_create(dht.can.ctx.address, CAN_TCP_PORT)

    can_route(dht.can, DHT_POP if pop else DHT_GET, key)

    conn, _ = tcp_sock.accept()
    msg_bytes = socket_handling.sock_tcp_read(conn)
    socket_handling.sock_close(tcp_sock)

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