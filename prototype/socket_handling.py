import socket as sk

def _create_tcp() -> sk.socket:
    tcp_sock = sk.socket(sk.AF_INET, sk.SOCK_STREAM)
    tcp_sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    return tcp_sock

def create_udp() -> sk.socket:
    udp_sock = sk.socket(sk.AF_INET, sk.SOCK_DGRAM)
    udp_sock.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    return udp_sock

def sock_tcp_srv_create(ip: str, port: int) -> sk.socket:
    tcp_sock = _create_tcp()
    tcp_sock.bind((ip, port))
    tcp_sock.listen(10)
    return tcp_sock


def sock_tcp_clt_read(ip: str, port: int) -> bytes:
    """
    Reads data from a TCP socket as "client".
    Creates and closes the socket.

    :param ip: IP address of the server.
    :param port: Port number of the server.
    :return: Received data as bytes.
    """
    tcp_sock = _create_tcp()
    tcp_sock.connect((ip, port))

    data = sock_tcp_read(tcp_sock)

    tcp_sock.close()

    return data

def sock_tcp_read(sock: sk.socket) -> bytes:
    """
    Reads data from a TCP socket.

    :param sock: The socket to read from.
    :return: Received data as bytes.
    """
    chunks = []
    with sock:
        while True:
            data = sock.recv(1024)
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks)


def sock_tcp_clt_write(ip: str, port: int, data: bytes) -> None:
    """
    Writes data to a TCP socket as "client".
    Creates and closes the socket.

    :param ip: IP address of the server.
    :param port: Port number of the server.
    :param data: Data to be sent.
    :return:
    """
    tcp_sock = _create_tcp()
    tcp_sock.connect((ip, port))

    sock_tcp_write(tcp_sock, data)

    tcp_sock.close()
    return None

def sock_tcp_write(sock: sk.socket, data: bytes) -> None:
    sent_pos = 0
    while sent_pos < len(data):
        sent_bytes = sock.send(data[sent_pos:])
        if sent_bytes == 0:
            raise RuntimeError("broken socket")
        sent_pos += sent_bytes


def sock_close(*sock: sk.socket) -> None:
    for s in sock:
        s.close()