from math import nan
from typing import Any, Literal
import socketserver
import threading
import logging
import time
import random
import netlib
logger = logging.getLogger(__name__)
VERSION = "0.0.1"
class Session:
    """Session object for clients."""
    id: bytes
    ip: str
    hostname: tuple[str,int]
    permissions: list[str]
    timeout: float = 60*5 #5 minutes
    last_active: float
    created: float
    binder: SessionBinder
    def __init__(self, permissions: list[str] = ['view'], hostname: tuple[str,int] = ('',0)):
        init_time = time.time()
        self.id = random.randbytes(32)
        self.created = init_time
        self.last_active = init_time
        self.permissions = permissions
        self.hostname = hostname
        return

    def is_expired(self) -> bool:
        """Checks if currently expired.
        
        Returns: 
         Whether or not session is expired."""
        if time.time()>self.timeout+self.last_active:
            return True
        else:
            return False

    def has_permission(self,perm:str) -> bool:
        if perm in self.permissions:
            return True
        else:
            return False

    
    def __bytes__(self) -> bytes:
        return self.id

    def __str__(self) -> str:
        return netlib.serializeBytes(self.id)



class SessionBinder:
    """Collection of sessions."""
    active_sessions : list[Session] = []
    stale_sessions : list[Session] = []
    closed_sessions : list[Session] = []
    expire_watchdog_enabled : bool = True
    def __init__(self,):


        return

    def expire_watchdog(self):
        #async stuff
        return

    def get_session_by_id(self,sid: bytes, status = 1) -> Session | None:
        """Get session from binder by identifier.
        Args:
         sid: Session identifier
         status: -1,0,1 = closed, stale, active
        Returns:
         Session object or None if not found."""

        for s in [self.closed_sessions, self.stale_sessions,self.active_sessions][status+1]:
            if sid == s.id:
                #use dictionary!!! wayyy faster
                return s
        return None
    
class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    db: dict[Any, Any] = {"apple": 1648}
    db_lock = threading.Lock()  # lock for db
    sess_binder = SessionBinder()
    sess_binder_lock = threading.Lock()


class ThreadedTCPRequestHandler(socketserver.BaseRequestHandler):
    def query(self, data) -> tuple[int, dict[str, Any]]:
        key = data.get("k")

        if key is not None:
            val = self._query_key(key)
            if val is None:
                return 404, {}

        else:

            val = data.get("v")
            key = self._query_val(val)

        resp = {"k": key, "v": val}
        print(f"\tresp: {resp}")
        return 200, resp

    def _query_key(self, key: str | int) -> Any | None:
        val = None
        with ThreadedTCPServer.db_lock:
            val = ThreadedTCPServer.db.get(key)
        return val

    def _query_val(self, val: Any):
        key: list = []
        with ThreadedTCPServer.db_lock:
            raise NotImplementedError
        raise NotImplementedError

    def _write(self, key, val, replace=True) -> bool:
        with ThreadedTCPServer.db_lock:
            v = ThreadedTCPServer.db.get(key)
            if v is None:
                ThreadedTCPServer.db[key] = val
            elif replace:
                ThreadedTCPServer.db[key] = val
            else:
                return False
        return True

    def post(self, data: dict) -> tuple[int, dict[str, Any]]:
        k = data.get("k")
        v = data.get("v")
        if k is None or v is None:
            return 400, {}

        done = self._write(k, v, replace=False)
        if done:
            return 201, {}
        else:
            return 304, {}

    def push(self, data: dict) -> tuple[int, dict[str, Any]]:
        k = data.get("k")
        v = data.get("v")
        if k is None or v is None:
            return 400, {}

        done = self._write(k, v, replace=True)
        if done:
            return 201, {}
        else:
            return 304, {}

    def ping(self, data: dict) -> tuple[int, dict[str, Any]]:
        recvd_time: float = data["time"]
        x = time.time()
        change = x - recvd_time
        logger.info("C->S ping:%sms", (change) * 1000)
        return 200, {"time": x, "delta": change}

    def exists(self, data: dict) -> tuple[int, dict[str, Any]]:
        to_check = data.get("k")
        if to_check is None:
            return 400, {}
        with ThreadedTCPServer.db_lock:
            x = ThreadedTCPServer.db.get(to_check)
        if x is not None:
            exist = True
        else:
            exist = False

        return 200, {"exists": exist}

    def delete(self, data: dict) -> tuple[int, dict[str, Any]]:
        to_del = data.get("k")
        if to_del is None:
            return 400, {}
        with ThreadedTCPServer.db_lock:
            x = ThreadedTCPServer.db.get(to_del)
            if x is not None:
                del ThreadedTCPServer.db[to_del]
                deleted = True
            else:
                deleted = False
        return 200, {"deleted": deleted}

    def unk(self, data) -> tuple[int, dict[Any, Any]]:
        return 400, {}

    def hello(self,data: dict) -> tuple[Literal[200], dict[str, Any]]:
        logger.info("hello fired")
        result = {"vers":VERSION}
        new_session = Session(hostname = self.request.getpeername())
        ThreadedTCPServer.sess_binder.active_sessions.append(new_session)
        result['sid'] = str(new_session)
        return 200, result

    COMMANDS = {
        "query": query,
        "post": post,
        "push": push,
        "ping": ping,
        "exists": exists,
        "del": delete,
        "hello":hello,
        None: unk,
    }

    def handle(self):
        Running = True

        try:
            while Running:
                response = {}
                data = netlib._recv_unencrypted_frame(self.request)
                cur_sess = ThreadedTCPServer.sess_binder.get_session_by_id(
                                        sid = netlib.deserializeBytes(
                                                data.get('sid',b'0x00'))
                                            )
                cmd = data["cmd"]
                response["id"] = data["id"]

                f = self.COMMANDS.get(cmd)
                if cur_sess is None and cmd!="hello":
                    f = None
                    logger.info("client did not initialize a session!")
                    response["status"] = 401
                    response["result"] = {}
                    continue


                logger.info("%s issued command %s", self.request.getpeername(), cmd)

                if f is not None:
                    status_code, result = f(self, data=data.get(cmd,data))
                    
                    response["status"] = status_code
                    response["result"] = result
                else:
                    logger.error(
                        "%s: unknown command '%s'", self.request.getpeername(), cmd
                    )
                    response = {"status": 400, "result": {}, "id": data["id"]}

                if Running:
                    netlib._send_unencrypted_frame(self.request,response)
        except EOFError:
            # logger.warning(f"{self.request.getpeername()} dirty socket close")
            pass
        return