"""Juggler client"""

import asyncio
import itertools
import logging
import ssl
import typing

import aiohttp

from hat import aio
from hat import json

from hat.drivers import net
from hat.drivers.juggler.transport import Transport


mlog: logging.Logger = logging.getLogger(__name__)
"""Module logger"""

NotifyCb: typing.TypeAlias = aio.AsyncCallable[['Client', str, json.Data],
                                               None]
"""Notify callback"""


class JugglerError(Exception):
    """Juggler error"""

    def __init__(self, data: json.Data):
        super().__init__(data)

    @property
    def data(self) -> json.Data:
        """Error data"""
        return self.args[0]


async def connect(addr: net.StreamAddress,
                  notify_cb: NotifyCb | None = None,
                  *,
                  ws_path: str = '/ws',
                  ssl_ctx: ssl.SSLContext | None = None,
                  send_queue_size: int = 1024,
                  receive_queue_size: int = 1024,
                  max_segment_size: int = 64 * 1024,
                  max_message_size: int | None = None,
                  ping_delay: float = 30,
                  ping_timeout: float = 30,
                  close_timeout: float = 10,
                  **kwargs
                  ) -> 'Client':
    """Connect to remote server

    Client connects to TCP address (`addr` is `TcpAddress`) or to Unix domain
    socket (`addr` is `UnixAddress` - path of socket file). WebSocket
    connection is established on `ws_path`. If `ssl_ctx` is provided,
    secure WebSocket connection (``wss``) is used.

    `notify_cb` is called from the task that processes all received messages,
    including responses - awaiting `Client.send` in `notify_cb` results in
    deadlock.

    Additional arguments are passed directly to `aiohttp.ClientSession`.

    """
    scheme = 'wss' if ssl_ctx else 'ws'

    if isinstance(addr, net.TcpAddress):
        host = f'[{addr.host}]' if ':' in addr.host else addr.host
        url = f'{scheme}://{host}:{addr.port}{ws_path}'
        remote = addr.host

    elif isinstance(addr, net.UnixAddress):
        url = f'{scheme}://localhost{ws_path}'
        remote = str(addr)

        if 'connector' in kwargs:
            raise Exception("connector can't be used with UnixAddress")

        kwargs = {**kwargs,
                  'connector': aiohttp.UnixConnector(path=str(addr))}

    else:
        raise TypeError('unsupported address type')

    client = Client()
    client._notify_cb = notify_cb
    client._loop = asyncio.get_running_loop()
    client._async_group = aio.Group()
    client._state = json.Storage()
    client._res_futures = {}
    client._next_req_ids = itertools.count(1)
    client._session = aiohttp.ClientSession(**kwargs)

    try:
        ws = await client._session.ws_connect(
            url,
            ssl=ssl_ctx or False,
            max_msg_size=(4 * max_message_size + 2
                          if max_message_size is not None else 0),
            timeout=aiohttp.ClientWSTimeout(ws_close=close_timeout))

    except BaseException:
        await aio.uncancellable(client._session.close())
        raise

    client._transport = Transport(ws=ws,
                                  send_queue_size=send_queue_size,
                                  receive_queue_size=receive_queue_size,
                                  max_segment_size=max_segment_size,
                                  max_message_size=max_message_size,
                                  ping_delay=ping_delay,
                                  ping_timeout=ping_timeout,
                                  remote=remote)

    client.async_group.spawn(aio.call_on_cancel, client._on_close)
    client.async_group.spawn(client._receive_loop)

    return client


class Client(aio.Resource):
    """Client

    For creating new client see `connect` coroutine.

    """

    @property
    def async_group(self) -> aio.Group:
        """Async group"""
        return self._async_group

    @property
    def state(self) -> json.Storage:
        """Remote server state (read-only)"""
        return self._state

    async def send(self,
                   name: str,
                   data: json.Data
                   ) -> json.Data:
        """Send request and wait for response

        If server responds with unsuccessful `response` message,
        `JugglerError` is raised with response data as its `data`.

        Args:
            name: request name
            data: request payload

        Raises:
            JugglerError
            ConnectionError

        """
        if not self.is_open:
            raise ConnectionError()

        req_id = next(self._next_req_ids)
        res_future = self._loop.create_future()
        self._res_futures[req_id] = res_future

        try:
            await self._transport.send({'type': 'request',
                                        'id': req_id,
                                        'name': name,
                                        'data': data})
            return await res_future

        finally:
            self._res_futures.pop(req_id)

    async def _on_close(self):
        for f in self._res_futures.values():
            if not f.done():
                f.set_exception(ConnectionError())

        await self._transport.async_close()
        await self._session.close()

    async def _receive_loop(self):
        try:
            while True:
                msg = await self._transport.receive()
                await self._process_msg(msg)

        except ConnectionError:
            pass

        except Exception as e:
            mlog.error("receive loop error: %s", e, exc_info=e)

        finally:
            self.close()

    async def _process_msg(self, msg):
        if msg['type'] == 'response':
            res_future = self._res_futures.get(msg['id'])
            if not res_future or res_future.done():
                return

            if msg['success']:
                res_future.set_result(msg['data'])

            else:
                res_future.set_exception(JugglerError(msg['data']))

        elif msg['type'] == 'state':
            data = json.patch(self._state.data, msg['diff'])
            self._state.set([], data)

        elif msg['type'] == 'notify':
            if not self._notify_cb:
                return

            await aio.call(self._notify_cb, self, msg['name'], msg['data'])

        else:
            raise Exception("invalid message type")
