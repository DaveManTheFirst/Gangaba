import hashlib
import random

import math
import numpy as np

from can_types import CAN_Neighbor, CAN_Context
from can_config import CAN_KEY_BITS
from result import Result, ok, err, ERR_SEED_UNEXPECTED_TYPE, FAILURE

BITS_TEST = CAN_KEY_BITS
BYTES_TEST = int(BITS_TEST / 8)

def gen_hash(seed: int | str, hl: int) -> Result[bytes]:
    m = hashlib.sha512()

    if type(seed) == int:
        m.update(seed.to_bytes(BYTES_TEST))
    elif type(seed) == str:
        m.update(seed.encode('utf-8'))
    else:
        return err(ERR_SEED_UNEXPECTED_TYPE)

    assert hl % 8 == 0, "hl needs to be a multiple of 8"
    hl_bytes = int(hl / 8)
    d = m.digest()[:hl_bytes]
    return ok(d)

def get_coordinates(seed: int | str, hl, kd) -> Result[np.ndarray]:
    """
    Calculates a coordinate from a seed, if the hl is a valid hash length, the seed is hashed
    IF the hash length is not a given hash length, the seed will be used as is
    :param seed: base value for coordinates
    :param hl: length of the hash in bits
    :param kd: dimension of the keyspace
    """

    r = gen_hash(seed, hl)
    if r.is_faulty():
        return r
    pos = gen_hash(seed, hl).return_value

    assert pos is not None

    size = int(hl / (8 * kd)) # int conversion should not be necessary here, but I want to be safe
    cord = np.zeros(kd)

    # wow, this IDE is crazy it suggested this method to me, without me having typed anything expect "for"
    for i in range(kd):
        cord[i] = int.from_bytes(pos[i*size:(i+1)*size])

    return ok(cord)

def contained_in_hyperrectangle(cord: np.ndarray, hyperrectangle: tuple[np.ndarray, np.ndarray]) -> bool:
    """
    Checks if a coordinate is contained in a hyperrectangle.
    Only works for geometric analysis and not for content addresses!
    :param cord: the coordinate
    :param hyperrectangle: the hyperrectangle
    """
    return np.all(cord >= hyperrectangle[0]) and np.all(cord <= hyperrectangle[1])

def distance_between_coordinates(cord1, cord2) -> float:
    """
    Calculates the distance between two coordinates
    :param cord1: the first coordinate
    :param cord2: the second coordinate
    """
    return np.linalg.norm(cord1 - cord2)

# Is there a reason for the return type being Result[T] instead of T?
def split_hyperrectangle(hyperrectangle: tuple[np.ndarray, np.ndarray], split_count: int) -> Result[tuple[tuple[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray]]]:
    """
        Returns two halves of a hyperrectangle
        :param hyperrectangle: the hyperrectangle
        :param split_count: determines the direction of the split
        """
    ul, lr = hyperrectangle[0], hyperrectangle[1]
    # choose a random axis, TODO: we could test if this makes any noticeable difference

    axis = split_count % ul.shape[0]
    dist = abs(lr[axis] - ul[axis]) / 2

    v = np.zeros(ul.shape)
    v[axis] = dist

    if ul[axis] < lr[axis]:
        ul_shifted = ul + v
        lr_shifted = lr - v
    else:
        ul_shifted = ul - v
        lr_shifted = lr + v

    return Result(success=True, return_value=((ul, lr_shifted), (ul_shifted, lr)), error_msg=None)

def border_hyperrectangle(h1: tuple[np.ndarray, np.ndarray], h2: tuple[np.ndarray, np.ndarray]) -> bool:
    """
    Checks if two hyperrectangles are bordering each other
    :param h1: The first hyperrectangle
    :param h2: The second hyperrectangle
    """
    ul1, lr1, ul2, lr2 = h1[0], h1[1], h2[0], h2[1]
    # one axis has to be equal on two points if the hyperrectangles border each other
    # missing edge case: if hyperrectangles only touch by one point they are treated as bordering
    # not a problem for us for now, we define n8 neighborship or whatever this is called in more than two dims
    # solution: one could check if hyperrectangles share more than one axis
    shared_axis = None
    axis_val = None
    for i in range(len(ul1)):
        if ul1[i] == lr2[i]:
            shared_axis = i
            axis_val = ul1[i]
            break
        if lr1[i] == ul2[i]:
            shared_axis = i
            axis_val = ul2[i]
            break

    if shared_axis is None:
        return False

    # projecting points to shared hyperplane
    ul1_p, lr1_p, ul2_p, lr2_p = ul1.copy(), lr1.copy(), ul2.copy(), lr2.copy()
    ul1_p[shared_axis] = axis_val
    lr1_p[shared_axis] = axis_val
    ul2_p[shared_axis] = axis_val
    lr2_p[shared_axis] = axis_val

    # checks if (ul1_p, lr1_p) and (ul2_p, lr2_p) do not overlap and contain each other
    if     (not contained_in_hyperrectangle(ul2_p, (ul1_p, lr1_p)) and
            not contained_in_hyperrectangle(lr2_p, (ul1_p, lr1_p)) and
            not contained_in_hyperrectangle(ul1_p, (ul2_p, lr2_p)) and
            not contained_in_hyperrectangle(lr1_p, (ul2_p, lr2_p))):
        return False

    return True

def get_closest_neighbor(coord: np.ndarray, ctx: CAN_Context) -> Result[CAN_Neighbor]:
    ul = ctx.ks_ul
    lr = ctx.ks_lr
    key_addr = coord

    m = ul + (lr - ul) / 2
    surface_point: np.ndarray | None = None

    for axis in range(ctx.ks_dim):
        surface_ax: int | None = None
        if key_addr[axis] < ul[axis]:
            surface_ax = ul[axis]
        elif key_addr[axis] > lr[axis]:
            surface_ax = lr[axis]
        elif key_addr[axis] < lr[axis]:
            continue

        assert surface_ax is not None
        delta_ax = key_addr[axis] - m[axis]

        # project relevant points in plane defined by surface_ax
        ka_red = key_addr.copy()
        m_red = m.copy()
        ul_red = ul.copy()
        lr_red = lr.copy()
        ka_red[axis] = surface_ax
        m_red[axis] = surface_ax
        ul_red[axis] = surface_ax
        lr_red[axis] = surface_ax

        # m and key_addr share the same value on axis
        if np.all(ka_red == m_red):
            surface_point = m_red
            break

        m_vec = np.zeros(ctx.ks_dim)
        m_vec[axis] = surface_ax - m[axis]

        vec = ka_red - m_red
        len_vec = np.linalg.norm(vec)

        delta_m_s = abs(m_vec[axis]) * len_vec / abs(delta_ax)
        c = m_red + (vec / len_vec) * delta_m_s

        if np.all((ul_red <= c) & (c <= lr_red)):
            surface_point = np.ceil(c)
            if not np.any(surface_point == lr) or np.all(surface_point == lr):
                surface_point[axis] -= 1 # guarantee we find a neighbor
            break

    if surface_point is None:
        return FAILURE

    for neighbor in ctx.neighbors:
        if contained_in_hyperrectangle(surface_point, neighbor.zone):
            return ok(neighbor)

    # something's seems to be buggy with leave behavior, but it's too late
    if len(ctx.neighbors) > 1:
        return ok(ctx.neighbors[0])

    assert False, "no neighbors? broken CAN"

def find_neighbor_for_merge(ctx: CAN_Context) -> Result[CAN_Neighbor]:
    smallest_mergeable: CAN_Neighbor | None = None
    smallest_v = math.inf

    # TODO: we should only allow merging with neighbors that have the same size as us
    # otherwise bad partition of the keyspace

    for neighbor in ctx.neighbors:
        if are_zones_mergeable((ctx.ks_ul, ctx.ks_lr), neighbor.zone, ctx.split_count):
            volume = np.prod(neighbor.zone[1] - neighbor.zone[0])
            if volume < smallest_v:
                smallest_v = volume
                smallest_mergeable = neighbor

    if not smallest_mergeable:
        return FAILURE # we assume for now that this will not happen, but it is likely

    return ok(smallest_mergeable)

def are_zones_mergeable(z1: tuple[np.ndarray, np.ndarray], z2: tuple[np.ndarray, np.ndarray], split_count: int) -> bool:
    z1_ul, z1_lr = z1[0], z1[1]
    z2_ul, z2_lr = z2[0], z2[1]
    assert z1_ul.shape == z1_lr.shape == z2_ul.shape == z2_lr.shape, "shapes do not match"

    i = split_count % z1_ul.shape[0]
    if z1_ul[i] == z2_ul[i] and z1_lr[i] == z2_lr[i]:
        return True
    return False