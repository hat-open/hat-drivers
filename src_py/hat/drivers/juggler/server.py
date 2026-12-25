"""Juggler server"""

from collections.abc import Iterable
import asyncio
import collections
import contextlib
import logging
import pathlib
import ssl
import typing

import aiohttp.hdrs
import aiohttp.web

from hat import aio
from hat import json

from hat.drivers import net
from hat.drivers.juggler.basic_auth import BasicAuthMiddleware
from hat.drivers.juggler.transport import Transport


mlog: logging.Logger = logging.getLogger(__name__)
"""Module logger"""

ConnectionCb: typing.TypeAlias = aio.AsyncCallable[['Connection'], None]
"""Connection callback"""

RequestCb: typing.TypeAlias = aio.AsyncCallable[['Connection', str, json.Data],
                                                json.Data]
"""Request callback"""


async def listen(addr: net.StreamAddress,
                 connection_cb: ConnectionCb | None = None,
                 request_cb: RequestCb | None = None,
                 *,
                 ws_path: str | None = '/ws',
                 static_dir: pathlib.Path | None = None,
                 index_path: str | None = 'index.html',
                 htpasswd_file: pathlib.Path | None = None,
                 ssl_ctx: ssl.SSLContext | None = None,
                 autoflush_delay: float | None = 0.2,
                 shutdown_timeout: float = 0.1,
                 state: json.Storage | None = None,
                 max_parallel_requests: int = 1,
                 additional_routes: Iterable[aiohttp.web.RouteDef] = (),
                 send_queue_size: int = 1024,
                 receive_queue_size: int = 1024,
                 max_segment_size: int = 64 * 1024,
                 max_message_size: int | None = None,
                 ping_delay: float = 30,
                 ping_timeout: float = 30,
                 close_timeout: float = 10,
                 no_cache: bool = True,
                 use_forwarded_headers: bool = True
                 ) -> 'Server':
    """Create listening server

    Each time server receives new incoming juggler connection, `connection_cb`
    is called with newly created connection. For new connections,
    `connection_cb` is always called prior to first `request_cb` associated
    with same connection.

    For each connection, when server receives `request` message, `request_cb`
    is called with associated connection, request name and request data.
    If `request_cb` returns value, successful `response` message is sent
    with resulting value as data. If `request_cb` raises exception,
    unsuccessful `response` message is sent with raised exception as data.
    If `request_cb` is ``None``, each `request` message causes sending
    of unsuccessful `response` message.

    If `static_dir` is set, server serves static files in addition to providing
    juggler communication.

    If `index_path` is set, request for url path ``/`` are redirected to
    `index_path`.

    If `htpasswd_file` is set, HTTP Basic Authentication is enabled.
    All requests are checked for ``Authorization`` header and only users
    specified by `htpasswd_file` are accepted. `htpasswd_file` is read
    during initialization and changes to its content, after initialization
    finishes, are not monitored.

    If `ssl_ctx` is set, server provides `https/wss` communication instead
    of `http/ws` communication.

    Argument `autoflush_delay` is associated with all connections associated
    with this server. `autoflush_delay` defines maximum time delay for
    automatic synchronization of `state` changes. If `autoflush_delay` is set
    to ``None``, automatic synchronization is disabled and user is responsible
    for calling `Connection.flush`. If `autoflush_delay` is set to ``0``,
    synchronization of `state` is performed on each change of `state` data.

    `shutdown_timeout` defines maximum time duration server will wait for
    regular connection close procedures during server shutdown. All connections
    that are not closed during this period are forcefully closed.

    If `state` is ``None``, each connection is initialized with its own
    instance of server state. If `state` is set, provided state is shared
    between all connections.

    `max_parallel_requests` limits number of requests, received on single
    connection, that are processed concurrently. If set to ``1``, requests are
    processed one at a time, in order of arrival. If set to greater value,
    processing of subsequent requests can start (and finish) before prior
    responses are generated. When limit is reached, processing of further
    messages received on connection waits until one of running requests
    finishes (received messages are queued up to `receive_queue_size`, after
    which reading from connection stops).

    Argument `additional_routes` can be used for providing additional aiohttp
    route definitions handled by running web server.

    `send_queue_size` limits number of messages that can be put in send queue.
    This limit can impact blocking of :meth:`Connection.notify`.

    `max_segment_size` limits maximum size in characters of single segment
    (transport payload size).

    `max_message_size` limits maximum size in characters of single received
    message (sum of all its segments' payloads). If received message
    exceeds this size, connection is closed. If set to ``None``, message
    size is not limited.

    When connection doesn't receive incoming data,
    `ping_delay` is time (in seconds) that connection waits before sending
    ping request.

    `ping_timeout` is time (in seconds), that connection waits for any kind
    of incoming traffic before closed connection is assumed.

    `close_timeout` is time (in seconds), that connection waits for remote
    peer's response to websocket close message, before underlying TCP
    connection is dropped.

    If `no_cache` is set to ``True``, server will include
    ``Cache-Control: no-cache`` header in all responses.

    `use_forwarded_headers` defines how remote identifier of each connection
    is obtained. If set to ``False``, socket's remote address is used
    (path of socket file in case of Unix domain socket). If set to
    ``True``, identifier is obtained, from Forwarded header or from
    X-Forwarded-For header. If neither of these headers is available, socket's
    remote address is used. Because clients can set these headers to arbitrary
    values, they should be used only if server is accessed through reverse
    proxy which sets them.

    Args:
        addr: listening address
        connection_cb: connection callback
        request_cb: request callback
        ws_path: WebSocket url path segment
        static_dir: static files directory path
        index_path: index path
        htpasswd_file: htpasswd file path
        ssl_ctx: SSL context
        autoflush_delay: autoflush delay
        shutdown_timeout: shutdown timeout
        state: shared server state
        max_parallel_requests: maximum number of concurrent requests
        additional_routes: additional route definitions
        send_queue_size: send queue size
        max_segment_size: maximum segment size
        max_message_size: maximum message size
        ping_delay: ping delay
        ping_timeout: ping timeout
        close_timeout: close timeout
        no_cache: no cache header
        use_forwarded_headers: use forwarded headers for remote identifier

    """
    server = Server()
    server._connection_cb = connection_cb
    server._request_cb = request_cb
    server._autoflush_delay = autoflush_delay
    server._state = state
    server._max_parallel_requests = max_parallel_requests
    server._send_queue_size = send_queue_size
    server._receive_queue_size = receive_queue_size
    server._max_segment_size = max_segment_size
    server._max_message_size = max_message_size
    server._ping_delay = ping_delay
    server._ping_timeout = ping_timeout
    server._close_timeout = close_timeout
    server._use_forwarded_headers = use_forwarded_headers
    server._async_group = aio.Group()
    server._loop = asyncio.get_running_loop()

    middlewares = []

    if htpasswd_file:
        middlewares.append(BasicAuthMiddleware(htpasswd_file))

    routes = []

    if ws_path:
        routes.append(aiohttp.web.get(ws_path, server._ws_handler))

    if index_path:

        async def root_handler(request):
            raise aiohttp.web.HTTPFound(index_path)

        routes.append(aiohttp.web.get('/', root_handler))

    routes.extend(additional_routes)

    if static_dir:
        routes.append(aiohttp.web.static('/', static_dir))

    app = aiohttp.web.Application(middlewares=middlewares)
    app.add_routes(routes)

    if no_cache:
        app.on_response_prepare.append(_no_cache_prepare)

    runner = aiohttp.web.AppRunner(app,
                                   shutdown_timeout=shutdown_timeout)
    await runner.setup()
    server.async_group.spawn(aio.call_on_cancel, runner.cleanup)

    try:
        if isinstance(addr, net.TcpAddress):
            site = aiohttp.web.TCPSite(runner=runner,
                                       host=addr.host,
                                       port=addr.port,
                                       ssl_context=ssl_ctx,
                                       reuse_address=True)

        elif isinstance(addr, net.UnixAddress):
            site = aiohttp.web.UnixSite(runner=runner,
                                        path=str(addr),
                                        ssl_context=ssl_ctx)

        else:
            raise TypeError('unsupported address type')

        await site.start()

    except BaseException:
        await aio.uncancellable(server.async_close())
        raise

    return server


class Server(aio.Resource):
    """Server

    For creating new server see `listen` coroutine.

    When server is closed, all incoming connections are also closed.

    """

    @property
    def async_group(self) -> aio.Group:
        """Async group"""
        return self._async_group

    async def create_connection(self,
                                request: aiohttp.web.Request,
                                ) -> 'Connection':
        """Create connection

        Can be used by custom aiohttp request handler for accepting WebSocket
        connection. Handler should wait for connection to close and return
        `Connection.ws` as handler's response.

        """
        conn = Connection()

        conn._ws = aiohttp.web.WebSocketResponse(
            timeout=self._close_timeout,
            max_msg_size=(4 * self._max_message_size + 2
                          if self._max_message_size is not None else 0))
        await conn._ws.prepare(request)

        conn._remote = _get_remote(request, self._use_forwarded_headers)
        conn._async_group = self.async_group.create_subgroup()
        conn._loop = self._loop
        conn._request_cb = self._request_cb
        conn._autoflush_delay = self._autoflush_delay
        conn._state = (self._state if self._state is not None
                       else json.Storage())
        conn._request_semaphore = (
            asyncio.Semaphore(self._max_parallel_requests)
            if self._max_parallel_requests > 1 else None)
        conn._flush_futures = []
        conn._flush_event = asyncio.Event()

        conn._transport = Transport(
            ws=conn._ws,
            send_queue_size=self._send_queue_size,
            receive_queue_size=self._receive_queue_size,
            max_segment_size=self._max_segment_size,
            max_message_size=self._max_message_size,
            ping_delay=self._ping_delay,
            ping_timeout=self._ping_timeout,
            remote=conn._remote)

        conn.async_group.spawn(aio.call_on_cancel, conn._transport.async_close)
        conn.async_group.spawn(aio.call_on_done,
                               conn._transport.wait_closing(), conn.close)

        conn.async_group.spawn(conn._sync_loop)

        if self._connection_cb:
            conn.async_group.spawn(_call_connection_cb, self._connection_cb,
                                   conn)

        conn.async_group.spawn(conn._receive_loop)

        return conn

    async def _ws_handler(self, request):
        conn = await self.create_connection(request)

        await conn.wait_closed()

        return conn.ws


class Connection(aio.Resource):
    """Connection

    For creating new connection see `listen` coroutine.

    """

    @property
    def async_group(self) -> aio.Group:
        """Async group"""
        return self._async_group

    @property
    def remote(self) -> str:
        """Remote identifier"""
        return self._remote

    @property
    def state(self) -> json.Storage:
        """Server state"""
        return self._state

    @property
    def ws(self) -> aiohttp.web.WebSocketResponse:
        """Associated WebSocket"""
        return self._ws

    async def flush(self):
        """Force synchronization of state data

        Raises:
            ConnectionError

        """
        if not self.is_open:
            raise ConnectionError()

        future = self._loop.create_future()
        self._flush_futures.append(future)
        self._flush_event.set()

        await future

    async def drain(self):
        """Drain send queue

        Raises:
            ConnectionError

        """
        if not self.is_open:
            raise ConnectionError()

        await self._transport.drain()

    async def notify(self,
                     name: str,
                     data: json.Data):
        """Send notification

        Raises:
            ConnectionError

        """
        if not self.is_open:
            raise ConnectionError()

        await self._transport.send({'type': 'notify',
                                    'name': name,
                                    'data': data})

    async def _receive_loop(self):
        try:
            while True:
                msg = await self._transport.receive()

                if msg['type'] != 'request':
                    raise Exception("invalid message type")

                if self._request_semaphore is None:
                    await self._process_request(msg)
                    continue

                await self._request_semaphore.acquire()
                if not self.is_open:
                    break

                self.async_group.spawn(self._process_parallel_request, msg)

        except ConnectionError:
            pass

        except Exception as e:
            mlog.error("receive loop error (remote %r): %s",
                       self._remote, e, exc_info=e)

        finally:
            self.close()

    async def _process_parallel_request(self, req):
        try:
            await self._process_request(req)

        finally:
            self._request_semaphore.release()

    async def _process_request(self, req):
        try:
            req_id = req['id']
            req_name = req['name']
            req_data = req['data']

            try:
                if not req_name:
                    data = req_data

                elif self._request_cb:
                    data = await aio.call(self._request_cb, self,
                                          req_name, req_data)

                else:
                    raise Exception('request handler not implemented')

                success = True

            except Exception as e:
                data = str(e)
                success = False

            await self._transport.send({'type': 'response',
                                        'id': req_id,
                                        'success': success,
                                        'data': data})

        except ConnectionError:
            self.close()

        except Exception as e:
            mlog.error("process request error (remote %r): %s",
                       self._remote, e, exc_info=e)
            self.close()

    async def _sync_loop(self):
        synced_data = None
        flush_futures = []
        changes = collections.deque()

        def on_change(data):
            if not changes and self._autoflush_delay is not None:
                self._flush_event.set()

            if self._autoflush_delay != 0:
                changes.clear()

            changes.append(data)

        try:
            with self._state.register_change_cb(on_change):
                on_change(self._state.data)

                while True:
                    await self._flush_event.wait()
                    self._flush_event.clear()

                    if self._autoflush_delay and not self._flush_futures:
                        with contextlib.suppress(asyncio.TimeoutError):
                            await aio.wait_for(self._flush_event.wait(),
                                               self._autoflush_delay)

                        self._flush_event.clear()

                    flush_futures, self._flush_futures = (
                        self._flush_futures, [])

                    while changes:
                        data = changes.popleft()
                        diff = json.diff(synced_data, data)
                        synced_data = data

                        if diff:
                            await self._transport.send({'type': 'state',
                                                        'diff': diff})

                    for future in flush_futures:
                        if not future.done():
                            future.set_result(None)

        except ConnectionError:
            pass

        except Exception as e:
            mlog.error("sync loop error (remote %r): %s",
                       self._remote, e, exc_info=e)

        finally:
            self.close()

            for future in [*flush_futures, *self._flush_futures]:
                if not future.done():
                    future.set_exception(ConnectionError())


async def _call_connection_cb(connection_cb, conn):
    try:
        await aio.call(connection_cb, conn)

    except Exception as e:
        mlog.error("connection callback error (remote %r): %s",
                   conn.remote, e, exc_info=e)
        conn.close()


def _get_remote(request, use_forwarded_headers):
    if use_forwarded_headers:
        if request.forwarded:
            forwarded_for = request.forwarded[-1].get('for')
            if forwarded_for:
                return forwarded_for

        forwarded_for = request.headers.getall(aiohttp.hdrs.X_FORWARDED_FOR,
                                               [])
        if len(forwarded_for) == 1:
            return forwarded_for[0].split(',')[-1].strip()

    if request.remote:
        return request.remote

    sockname = (request.transport.get_extra_info('sockname')
                if request.transport else None)
    if isinstance(sockname, str):
        return sockname

    return ''


async def _no_cache_prepare(request, response):
    response.headers['Cache-Control'] = 'no-cache'
