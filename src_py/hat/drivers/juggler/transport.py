import asyncio
import contextlib
import logging
import socket
import typing

import aiohttp.web

from hat import aio
from hat import json


mlog: logging.Logger = logging.getLogger(__name__)
"""Module logger"""

WebSocket: typing.TypeAlias = (aiohttp.web.WebSocketResponse |
                               aiohttp.ClientWebSocketResponse)
"""WebSocket connection"""

Msg: typing.TypeAlias = json.Data
"""Message"""

MsgCb: typing.TypeAlias = aio.AsyncCallable[[Msg], None]
"""Message callback"""


class Transport(aio.Resource):
    """Transport connection"""

    def __init__(self,
                 ws: WebSocket,
                 msg_cb: MsgCb,
                 send_queue_size: int,
                 receive_queue_size: int,
                 max_segment_size: int,
                 max_message_size: int | None,
                 ping_delay: float,
                 ping_timeout: float,
                 remote: str):
        self._ws = ws
        self._msg_cb = msg_cb
        self._max_segment_size = max_segment_size
        self._max_message_size = max_message_size
        self._ping_delay = ping_delay
        self._ping_timeout = ping_timeout
        self._remote = remote
        self._loop = asyncio.get_running_loop()
        self._async_group = aio.Group()
        self._send_queue = aio.Queue(send_queue_size)
        self._receive_event = asyncio.Event()
        self._receive_queue = aio.Queue(receive_queue_size)

        self.async_group.spawn(aio.call_on_cancel, self._ws.close)

        self.async_group.spawn(self._msg_loop)
        self.async_group.spawn(self._receive_loop)
        self.async_group.spawn(self._send_loop)
        self.async_group.spawn(self._ping_loop)

    @property
    def async_group(self) -> aio.Group:
        """Async group"""
        return self._async_group

    async def send(self, msg: Msg):
        """Send message"""
        msg_str = json.encode(msg)

        try:
            await self._send_queue.put((msg_str, None))

        except aio.QueueClosedError:
            raise ConnectionError()

    async def drain(self):
        """Drain send queue"""
        future = self._loop.create_future()

        try:
            await self._send_queue.put((None, future))

        except aio.QueueClosedError:
            raise ConnectionError()

        await future

    async def _msg_loop(self):
        try:
            while True:
                msg = await self._receive_queue.get()

                await aio.call(self._msg_cb, msg)

        except aio.QueueClosedError:
            pass

        except Exception as e:
            mlog.error("msg loop error (remote %r): %s",
                       self._remote, e, exc_info=e)

        finally:
            self.close()

    async def _receive_loop(self):
        try:
            segments = []
            size = 0

            while True:
                msg_ws = await self._ws.receive()

                if msg_ws.type in (aiohttp.WSMsgType.CLOSE,
                                   aiohttp.WSMsgType.CLOSING,
                                   aiohttp.WSMsgType.CLOSED):
                    break

                if msg_ws.type == aiohttp.WSMsgType.ERROR:
                    raise Exception(f"ws error: {msg_ws.data}")

                if msg_ws.type != aiohttp.WSMsgType.TEXT:
                    raise Exception("unsupported ws message type")

                self._receive_event.set()

                data_type, payload = msg_ws.data[:1], msg_ws.data[1:]

                if data_type in ('0', '1'):
                    segments.append(payload)
                    size += len(payload)

                    if (self._max_message_size is not None and
                            size > self._max_message_size):
                        raise Exception('message size exceeded')

                    if data_type == '0':
                        msg = json.decode(''.join(segments))
                        segments, size = [], 0

                        await self._receive_queue.put(msg)

                elif data_type == '2':
                    await self._ws.send_str('3' + payload)

                elif data_type == '3':
                    pass

                else:
                    raise Exception('invalid message type')

        except ConnectionError:
            pass

        except Exception as e:
            mlog.error("receive loop error (remote %r): %s",
                       self._remote, e, exc_info=e)
            self.close()

        finally:
            # self.close() is delegated to msg loop - allows additional
            # message processing
            self._receive_queue.close()

    async def _send_loop(self):
        future = None

        try:
            while True:
                msg_str, future = await self._send_queue.get()

                if msg_str is not None:
                    pos = 0
                    more_follows = True

                    while more_follows:
                        payload = msg_str[pos:pos + self._max_segment_size]
                        pos += len(payload)

                        more_follows = pos < len(msg_str)
                        data_type = '1' if more_follows else '0'

                        await self._ws.send_str(data_type + payload)

                if future and not future.done():
                    future.set_result(None)

        except ConnectionError:
            pass

        except Exception as e:
            mlog.error("send loop error (remote %r): %s",
                       self._remote, e, exc_info=e)

        finally:
            self.close()
            self._send_queue.close()

            while True:
                if future and not future.done():
                    future.set_exception(ConnectionError())
                if self._send_queue.empty():
                    break
                _, future = self._send_queue.get_nowait()

    async def _ping_loop(self):
        try:
            while True:
                self._receive_event.clear()

                with contextlib.suppress(asyncio.TimeoutError):
                    await aio.wait_for(self._receive_event.wait(),
                                       self._ping_delay)
                    continue

                await self._ws.send_str('2')

                await aio.wait_for(self._receive_event.wait(),
                                   self._ping_timeout)

        except ConnectionError:
            pass

        except asyncio.TimeoutError:
            mlog.warning("ping timeout (remote %r)", self._remote)
            _abort_ws(self._ws)

        except Exception as e:
            mlog.error("ping loop error (remote %r): %s",
                       self._remote, e, exc_info=e)

        finally:
            self.close()


def _abort_ws(ws):
    sock = ws.get_extra_info('socket')
    if sock is None:
        return

    with contextlib.suppress(Exception):
        sock.shutdown(socket.SHUT_RDWR)
