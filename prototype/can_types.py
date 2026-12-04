from dataclasses import dataclass
from typing import Callable, Any
import threading

import numpy as np


from result import Result

@dataclass
class CAN_Message:
    type: int
    from_: str # <-- Addr
    can_addr: str | int
    payload: str

CAN_EXT_HANDLED = 0
CAN_EXT_UNKNOWN = 1

@dataclass
class CAN_Extension:
    name: str
    impl: Any
    on_recv_fn: Callable[[Any, CAN_Message], Result[int]]
    on_join_fn: Callable[[Any, str], Result]
    on_new_neighbor_fn: Callable[[Any, tuple[np.ndarray, np.ndarray]], Result[str]]
    on_leave_fn: Callable[[Any], None]

    def on_recv(self, msg: CAN_Message) -> Result[int]:
        return self.on_recv_fn(self.impl, msg)

    def on_join(self, data: str) -> Result:
        return self.on_join_fn(self.impl, data)

    def on_new_neighbor(self, zone: tuple[np.ndarray, np.ndarray]) -> Result[str]:
        return self.on_new_neighbor_fn(self.impl, zone)

    def on_leave(self):
        return self.on_leave_fn(self.impl)

@dataclass
class CAN_ThreadInfo:
    stop_read_fd: int
    stop_write_fd: int

@dataclass
class CAN_Neighbor:
    coords: tuple[np.ndarray, np.ndarray]
    ip: str

    def to_dict(self) -> dict:
        return {
            "coords": [a.tolist() for a in self.coords],
            "ip": self.ip
        }

    @classmethod
    def from_dict(cls, data: dict) -> CAN_Neighbor:
        return cls(
            ip=data["ip"],
            coords=tuple(
                np.asarray(cord, dtype=np.float64)
                for cord in data["coords"]
            )
        )

class CAN_Context:
    def __init__(
            self,
            # dims of keyspace
            ks_dim: int,
            # upperleft coordinates of the keyspace
            ks_ul: np.ndarray,
            # lowerright coordinates of the keyspace
            ks_lr: np.ndarray,
            address: str,
            extensions: list[CAN_Extension],
            split_count: int = 0,
            neighbors: list[CAN_Neighbor] = [],
    ):
        self.ks_dim = ks_dim
        self.ks_ul = ks_ul
        self.ks_lr = ks_lr
        self.neighbors = neighbors
        self.address = address
        self.split_count = split_count
        self.extensions: list[CAN_Extension] = extensions

class CAN_Node:
    def __init__(
            self,
            thread_info: CAN_ThreadInfo,
            ctx: CAN_Context,
            thread: threading.Thread):

        self.thread_info = thread_info
        self.ctx = ctx
        self.thread = thread