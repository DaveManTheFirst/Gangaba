import hashlib
import random

import math
import numpy as np

import main
from result import Result, ok, err, ERR_SEED_UNEXPECTED_TYPE, FAILURE

BITS_MD5 = 128
BITS_SHA256 = 256
BITS_SHA512 = 512
VALID_HASH_LENGTHS = [BITS_MD5, BITS_SHA256, BITS_SHA512]
BITS_TEST = 8

def gen_hash(seed: int | str, hl) -> Result[bytes]:
    m = None
    # 128 is suboptimal because md5 is not secure
    if hl == BITS_MD5:
        m = hashlib.md5()
    elif hl == BITS_SHA256:
        m = hashlib.sha256()
    elif hl == BITS_SHA512:
        m = hashlib.sha512()

    if m is None:
        return FAILURE

    if type(seed) == int:
        m.update(seed.to_bytes(8, byteorder='big'))
    elif type(seed) == str:
        m.update(seed.encode('utf-8'))
    else:
        return err(ERR_SEED_UNEXPECTED_TYPE)

    return ok(m.digest())

def get_coordinates(seed: int | str, hl, kd) -> Result[np.ndarray]:
    """
    Calculates a coordinate from a seed, if the hl is a valid hash length, the seed is hashed
    IF the hash length is not a given hash length, the seed will be used as is
    :param seed: base value for coordinates
    :param hl: length of the hash in bits
    :param kd: dimension of the keyspace
    """

    if hl in VALID_HASH_LENGTHS:
        r = gen_hash(seed, hl)
        if r.is_faulty():
            return r
        pos = gen_hash(seed, hl).return_value
    else:
        if not isinstance(seed, int):
            return err(ERR_SEED_UNEXPECTED_TYPE)
        pos = seed.to_bytes(byteorder='big')

    size = int(hl / (8 * kd)) # int conversion should not be necessary here, but I want to be safe
    cord = np.zeros(kd)

    # wow, this IDE is crazy it suggested this method to me, without me having typed anything expect "for"
    for i in range(kd):
        cord[i] = int.from_bytes(pos[i*size:(i+1)*size], byteorder='big')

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
def split_hyperrectangle(hyperrectangle: tuple[np.ndarray, np.ndarray], rng_seed = None) -> Result[tuple[tuple[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray]]]:
    """
        Returns two halves of a hyperrectangle
        :param hyperrectangle: the hyperrectangle
        :param rng_seed: the random number generator seed, default is None
        """
    ul, lr = hyperrectangle[0], hyperrectangle[1]
    # choose a random axis, TODO: we could test if this makes any noticeable difference
    if rng_seed is not None:
        random.seed(rng_seed)
    axis = random.randint(0, ul.shape[0] - 1)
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

def get_closest_neighbor(coord: np.ndarray, ctx: main.Dht_Context) -> Result[main.Dht_Neighbor]:
    closest: main.Dht_Neighbor | None = None
    closest_d = math.inf

    for neighbor in ctx.neighbors:
        m = (neighbor.coords[1] - neighbor.coords[0]) / 2 + neighbor.coords[0]
        d = distance_between_coordinates(m, coord)
        if d < closest_d:
            closest_d = d
            closest = neighbor

    # This should not happen
    if not closest:
        return FAILURE

    return ok(closest)