import logging
from typing import Any
import netlib
logger = logging.getLogger(__name__)
MAX_TIMEOUT = 1


class Client(netlib.BaseSyncClient):
    """MeowTP client object."""

    def query(self, key: str):
        """Find V corressponding to key arg in server.
        Parameters:
        key (Any): Key value of entry to query

        Returns:
         out: Value corresponding to key or status code if failed.
        """
        req = {"cmd": "query", "query": {"k": key}}
        fut = self._send_req(req)
        received: dict[str, Any] = fut.result(timeout=MAX_TIMEOUT)
        if received["status"] == 200:
            return received["result"]["v"]
        return None

    def search(self, val: Any) -> Any | int:
        """Find all keys containing val in server.
        Parameters:
        val (Any): Value to query

        Returns:
         out: Keys corresponding to val or status code if failed.
        """
        req = {"cmd": "query", "query": {"v": val}}
        fut = self._send_req(req)
        received: dict[str, Any] = fut.result(timeout=MAX_TIMEOUT)

        if received["status"] == 200:
            return received["result"]["k"]
        if received["status"] == 400:
            logger.error("invalid search parameters!: %s", val)
            raise TypeError
        return received["status"]

    def post(self, key: Any, value: Any, replace: bool = False) -> bool:
        """Post K-V pair to server.
        Parameters:
            key (Any): Key value of new entry.
            value (Any): Value of new entry.
            replace (bool): Replace existing values if present.
        Returns (bool):
         Whether or not data was written.
        """
        if replace:
            cmd: str = "push"
        else:
            cmd = "post"
        req = {"cmd": cmd, cmd: {"k": key, "v": value}}
        res = self._send_req(req)
        res = res.result(timeout=5)
        if res == 201:
            return True
        if res == 400:
            logger.error("invalid post parameters!: %s", req)
            raise TypeError
        if res == 304:
            return False
        return False

    def exists(self, key: Any) -> bool:
        """Check for the existence of an entry.

        Parameters:
         key (Any): Entry to check for existence.

        Returns (bool):
         Whether or not an entry is defined with key var."""
        req = {"cmd": "exists", "exists": {"k": key}}
        fut = self._send_req(req)
        res: dict[str, Any] = fut.result(timeout=MAX_TIMEOUT)
        exist = res["result"]["exists"]
        return exist

    def delete(self, key: Any) -> bool:
        """Delete entry specified with key.

        Parameters:
            key (Any): Entry to delete.

        Returns (bool):
         Whether or not an entry was deleted.
        """
        req = {"cmd": "del", "del": {"k": key}}

        fut = self._send_req(req)
        res: dict[str, Any] = fut.result(timeout=MAX_TIMEOUT)

        deleted = res["result"]["deleted"]
        return deleted
