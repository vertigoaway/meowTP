import time
import logging
from typing import Any, Literal, cast, overload
import base64
import socket
from concurrent.futures import Future
import threading
import compression.zstd as zstd
import msgpack as msgP

ENCODING = "utf8"
ENDIAN: Literal["big", "little"] = "big"
MAX_FRAME = 64 * 1024 * 1024
MIN_COMPRESS_SIZE = 128
FLAG_SIZE = 1  # 1 = 8 bits
FRAME_LENGTH_INT_BYTES = 4  # 4 = 32 bits

logger = logging.getLogger(__name__)


def serializeBytes(data: bytes) -> str:
    return base64.b64encode(data).decode(ENCODING)


def deserializeBytes(data: str) -> bytes:
    return base64.b64decode(data)
def _recv_exact(sock, n) -> bytes:
    """Recieves exact number of bytes specified.

    Parameters:
        sock: Socket to receive from.
        n: Number of bytes to receive."""
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)

def _recv_unencrypted_frame(sock) -> dict[Any, Any]:
    length = int.from_bytes(_recv_exact(sock,FRAME_LENGTH_INT_BYTES), ENDIAN)

    if length > MAX_FRAME:
        logger.error("frame length %sbytes sent exceeds %s!", length, MAX_FRAME)
        raise ValueError("Frame too large!")
    flags = flag_decode(_recv_exact(sock,FLAG_SIZE))
    payl = _recv_exact(sock,length)
    if flags[0]:  # compression enabled
        res = decompress(payl, zstd_enabled=True)
    else:
        res = decompress(payl, zstd_enabled=False)
    return res


def _send_unencrypted_frame(sock, payload) -> None:
    logger.debug("sending frame with payload: %s", payload)
    frame, flags = compress(payload)
    sock.sendmsg(
        [
            len(frame).to_bytes(FRAME_LENGTH_INT_BYTES, ENDIAN),
            flags.to_bytes(FLAG_SIZE, ENDIAN),
            frame,
        ]
    )
    return
def flag_decode(byte: bytes) -> list[bool]:
    """Converts byte flag into list of bools representing each bit."""
    x = int.from_bytes(byte, ENDIAN)
    decoded = []
    for i in range(0, FLAG_SIZE * 8):
        decoded.append(x & (1 << i))
    return cast(list[bool], decoded)


def flag_encode(options: list[bool]) -> int:
    """Converts list of bools representing each bit into byte flag."""
    if len(options) == FLAG_SIZE * 8:
        out = 0x00
        for i, o in enumerate(options):
            out |= o << i
    else:
        raise ValueError
    return out


# compress and decompress need a better name lol
def compress(data: dict, level: int = 9) -> tuple[bytes, int]:
    """Messagepack and Zstd compress dict
    Parameters:
        data (dict): data to be packed and compressed.
        level (int): Zstd level of compression.

    Returns (bytes):
     Compressed and packed bytes.
    """
    opts = [False, False, False, False, False, False, False, False] * FLAG_SIZE
    packed = cast(bytes, msgP.dumps(data))
    if len(packed) >= MIN_COMPRESS_SIZE:
        logger.debug("%s exceeds 128, compressing frame with Zstd", len(packed))
        opts[0] = True

    flags = flag_encode(opts)

    if opts[0]:
        packed = zstd.compress(packed, level)

    return (packed, flags)


def decompress(data: bytes, zstd_enabled: bool = True) -> dict:
    """un-Messagepack and Zstd decompress.
    Parameters:
        data (bytes): Packed and compresssed bytes.
        zstdEnabled (bool): Enables or disables ZSTD decompression

    Returns (dict):
     Decompressed data.
    """
    if zstd_enabled:
        decompressed_data = zstd.decompress(data)
        logger.debug(
            " compressed: %s | decompressed: %s", len(data), len(decompressed_data)
        )
    else:
        decompressed_data = data
    unpacked_data = cast(dict, msgP.loads(decompressed_data))
    return unpacked_data



class MeowSocket(socket.socket):

    def __init__(self, family: socket.AddressFamily | int = -1, t: socket.SocketKind | int = -1, proto: int = -1, fileno: int | None = None) -> None:
        super().__init__(family, t, proto, fileno)

    def recv_exact(self, n) -> bytes:
        return _recv_exact(self, n)
    def recv_unencrypted_frame(self) -> dict[Any, Any]:
        return _recv_unencrypted_frame(self)


    def send_unencrypted_frame(self, payload) -> None:
        return _send_unencrypted_frame(self,payload)


    if __name__ == "__main__":
        ENCODING = "utf8"


class BaseSyncClient:
    """MeowTP base client object."""
    MAX_TIMEOUT: int = 1
    VERSION: str = "0.0.1"
    srv: tuple[str, int]
    sock: MeowSocket
    frameId: int
    req_id: int
    pending: dict[int, Future] = {}
    session_initialized: bool = False
    session_id: bytes 
    def _next_id(self) -> int:
        self.req_id += 1
        return self.req_id

    @overload
    def _send_req(self, request, response_expected: Literal[True] = True) -> Future:
        ...

    @overload
    def _send_req(self, request, response_expected: Literal[False]) -> None:
        ...

    def _send_req(self, request, response_expected=True) -> Future | None:
        cur_id = self._next_id()
        request["id"] = cur_id
        if self.session_initialized:
            request["sid"] = serializeBytes(self.session_id)
        if response_expected:
            future: Future | None = Future()
            self.pending[cur_id] = cast(Future, future)
        else:
            future = None
        self.sock.send_unencrypted_frame(request)
        return future

    def dispatch(self) -> None:
        """Receiving thread"""
        while self.connected:
            try:
                response = self.sock.recv_unencrypted_frame()
            except OSError:  # socket is closed
                continue
            cur_id = response.get('id',-1)

            future = self.pending.pop(cur_id, None)

            if future is None:
                logger.warning("Recieved response for unknown request %d", cur_id)
                continue
            future.set_result(response)

    def open(self, srv: tuple[str, int] | None = None):
        """Opens a socket connection to the server.
        Parameters:
         srv: Tuple containing hostname/ip and port number.
          Defaults to last used if left empty."""
        if isinstance(srv, type(None)):
            srv = self.srv
        self.srv = srv
        self.sock = MeowSocket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.connect(srv)  # pyright: ignore[reportArgumentType]
        self.connected = True
        self.dispatch_thread = threading.Thread(target=self.dispatch)
        self.dispatch_thread.start()

    def __init__(self, srv: tuple[str, int]):
        """Creates client object and opens a connection to the server.
        Parameters:
         srv: Tuple containing hostname/ip and port number.
        """
        self.open(srv)
        self.req_id = 1
        if not self.session_initialized:
            self.hello()
        
    def ping(self) -> float:
        """Pings server.

        Returns (float):
         Difference between function call and first packet arrival on server side."""
        begin = time.time()
        req = {"cmd": "ping", "ping": {"time": begin}}
        fut = self._send_req(req)
        res: dict[str, Any] = fut.result(timeout=self.MAX_TIMEOUT)["result"]
        end = res["time"]
        delta = res["delta"]
        change = end - begin
        assert change == delta, f"C->S ping delta mismatch! cli reports {change*1000}ms srv reports {delta*1000}ms"
        logger.info("C->S ping: %sms", change * 1000)
        return change


    def hello(self):
        """Initialize a session with the server.

        Checks for version compatability and assigns the client a session ID."""
        logger.info("Initializing session with server")
        req = {"cmd":"hello"}
        fut = self._send_req(req)
        res = fut.result(timeout=self.MAX_TIMEOUT)
        print(res)
        status = res["status"]
        server_version : str = res["result"]["vers"]
        self.session_id = deserializeBytes(res["result"]["sid"])
        self.session_initialized = True
        if server_version != self.VERSION:
            logger.error("Server version incompatible with client version! cli:%s!=srv:%s",self.VERSION,server_version)
        
        return

    def close(self) -> None:
        """Closes client socket."""
        logger.info("socket close fired")
        # resp = {"cmd": "quit"}
        # self._send_req(resp)
        self.connected = False
        self.sock.close()