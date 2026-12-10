import asyncio
import contextlib
import socket
import ssl
import subprocess

import aiohttp
import pytest

from hat import aio
from hat import util


from hat.drivers import juggler
from hat.drivers import net


@pytest.fixture
def addr():
    return net.TcpAddress('127.0.0.1', util.get_unused_tcp_port())


@pytest.fixture
def pem_path(tmp_path):
    path = tmp_path / 'pem'
    subprocess.run(['openssl', 'req', '-batch', '-x509', '-noenc',
                    '-newkey', 'ec',
                    '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                    '-days', '1',
                    '-keyout', str(path),
                    '-out', str(path)],
                   stderr=subprocess.DEVNULL,
                   check=True)
    return path


@pytest.fixture
def static_dir(tmp_path):
    path = tmp_path / 'static'
    path.mkdir()
    (path / 'index.html').touch()
    return path


@pytest.mark.parametrize("client_count", [1, 2, 5])
@pytest.mark.parametrize("closing", ['client', 'connection', 'server'])
async def test_close(addr, client_count, closing):
    conn_queue = aio.Queue()
    conns = []
    clients = []

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait)

    for _ in range(client_count):
        client = await juggler.connect(addr)
        clients.append(client)

        conn = await conn_queue.get()
        conns.append(conn)

    assert server.is_open

    for client, conn in zip(clients, conns):
        assert client.is_open
        assert conn.is_open

    if closing == 'server':
        await server.async_close()

    for client, conn in zip(clients, conns):
        if closing == 'client':
            await client.async_close()

        elif closing == 'connection':
            await conn.async_close()

        await conn.wait_closed()
        await client.wait_closed()

    await server.async_close()


@pytest.mark.parametrize("data", [None, 42, '42', [], {'a': [True, {}]}])
async def test_notify(addr, data):
    name = 'name'
    conn_queue = aio.Queue()
    notify_queue = aio.Queue()

    def on_notify(c, name, data):
        assert c is client
        notify_queue.put_nowait((name, data))

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait)
    client = await juggler.connect(addr=addr,
                                   notify_cb=on_notify)
    conn = await conn_queue.get()

    await conn.notify(name, data)

    n, d = await notify_queue.get()
    assert n == name
    assert d == data

    await conn.async_close()
    await client.async_close()
    await server.async_close()


async def test_big_notify(addr):
    conn_queue = aio.Queue()
    notify_queue = aio.Queue()

    def on_notify(client, name, data):
        notify_queue.put_nowait((name, data))

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait)
    client = await juggler.connect(addr=addr,
                                   notify_cb=on_notify)
    conn = await conn_queue.get()

    data = '1' * 4194304 * 2
    await conn.notify('big', data)

    n, d = await notify_queue.get()
    assert n == 'big'
    assert d == data

    await conn.async_close()
    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("name", ['name1', 'name2'])
@pytest.mark.parametrize("data", [None, 42, '42', [], {'a': [True, {}]}])
async def test_request_response(addr, name, data):
    conn_queue = aio.Queue()
    req_queue = aio.Queue()

    async def on_request(c, name, data):
        assert c is conn
        future = asyncio.Future()
        req_queue.put_nowait((name, data, future))
        return await future

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  request_cb=on_request)
    client = await juggler.connect(addr)
    conn = await conn_queue.get()

    res_future = asyncio.create_task(client.send(name, data))

    n, d, f = await req_queue.get()
    assert n == name
    assert d == data
    assert not res_future.done()

    f.set_result(['response', data])
    res = await res_future

    assert res == ['response', data]

    await conn.async_close()
    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("implemented, error", [
    (True, 'error'),
    (False, 'request handler not implemented')])
async def test_request_response_error(addr, implemented, error):
    conn_queue = aio.Queue()

    async def on_request(c, name, data):
        assert c is conn
        assert name == 'name'
        assert data == 42
        raise Exception('error')

    server = await juggler.listen(
        addr=addr,
        connection_cb=conn_queue.put_nowait,
        request_cb=on_request if implemented else None)
    client = await juggler.connect(addr)
    conn = await conn_queue.get()

    with pytest.raises(juggler.JugglerError) as e:
        await client.send('name', 42)

    assert e.value.data == error

    await conn.async_close()
    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("autoflush_delay", [None, 0, 0.001])
@pytest.mark.parametrize("change_count", [1, 10, 100, 1000])
async def test_state(addr, autoflush_delay, change_count):
    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  autoflush_delay=autoflush_delay)
    client = await juggler.connect(addr)
    conn = await conn_queue.get()

    assert conn.state.data is None
    assert client.state.data is None

    data_queue = aio.Queue()
    with client.state.register_change_cb(data_queue.put_nowait):
        for i in range(change_count):
            conn.state.set([], i)
            await asyncio.sleep(0)

        if autoflush_delay is None:
            assert data_queue.empty()
            await conn.flush()

        received = [await data_queue.get()]
        while received[-1] != change_count - 1:
            received.append(await data_queue.get())

        assert data_queue.empty()

    if autoflush_delay is None:
        assert received == [change_count - 1]

    elif autoflush_delay == 0:
        assert received == list(range(change_count))

    else:
        assert received == sorted(set(received))

    await conn.async_close()
    await client.async_close()
    await server.async_close()


async def test_basic_auth(addr, tmp_path):
    user = 'user'
    password = 'password'

    htpasswd_file = tmp_path / 'htpasswd'
    p = subprocess.run(['openssl', 'passwd', '-apr1', password],
                       capture_output=True,
                       text=True,
                       check=True)
    htpasswd_file.write_text(f'user:{p.stdout}')

    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  htpasswd_file=htpasswd_file)

    for _ in range(2):
        for headers in [
                {},
                {'Authorization': aiohttp.encode_basic_auth(
                    f'not {user}', password)},
                {'Authorization': aiohttp.encode_basic_auth(
                    user, f'not {password}')}]:
            with pytest.raises(aiohttp.WSServerHandshakeError) as e:
                await juggler.connect(addr, headers=headers)

            assert e.value.status == 401

        assert conn_queue.empty()

        for _ in range(2):
            auth = aiohttp.encode_basic_auth(user, password)
            headers = {'Authorization': auth}
            client = await juggler.connect(addr,
                                           headers=headers)
            conn = await conn_queue.get()

            assert conn.is_open
            assert client.is_open

            await conn.async_close()
            await client.async_close()

        assert conn_queue.empty()

    await server.async_close()


@pytest.mark.parametrize("server_ping, client_ping", [(True, False),
                                                      (False, True)])
async def test_ping(addr, server_ping, client_ping):
    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  ping_delay=0.01 if server_ping else 10,
                                  ping_timeout=0.05)
    client = await juggler.connect(addr,
                                   ping_delay=0.01 if client_ping else 10,
                                   ping_timeout=0.05)
    conn = await conn_queue.get()

    await asyncio.sleep(0.15)

    assert conn.is_open
    assert client.is_open

    await conn.async_close()
    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("no_cache", [True, False])
async def test_no_cache(addr, static_dir, no_cache):
    server = await juggler.listen(addr=addr,
                                  static_dir=static_dir,
                                  no_cache=no_cache)

    async with aiohttp.ClientSession() as session:
        url = f'http://{addr.host}:{addr.port}/index.html'
        async with session.get(url) as res:
            if no_cache:
                assert res.headers['Cache-Control'] == 'no-cache'

            else:
                assert 'Cache-Control' not in res.headers

    await server.async_close()


@pytest.mark.parametrize("stale_socket", [False, True])
async def test_unix_address(tmp_path, stale_socket):
    path = tmp_path / 'juggler.sock'
    conn_queue = aio.Queue()

    if stale_socket:
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(path))
        sock.close()
        assert path.is_socket()

    server = await juggler.listen(path,
                                  connection_cb=conn_queue.put_nowait)
    assert path.is_socket()

    client = await juggler.connect(path)
    conn = await conn_queue.get()

    assert conn.remote == str(path)

    result = await client.send('', {'abc': 123})
    assert result == {'abc': 123}

    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("headers, remote", [
    ({}, '127.0.0.1'),
    ({'Forwarded': 'for=192.0.2.43'}, '192.0.2.43'),
    ({'Forwarded': 'for="[2001:db8:cafe::17]:4711"'},
     '[2001:db8:cafe::17]:4711'),
    ({'Forwarded': 'for=192.0.2.43;proto=https, for=198.51.100.17'},
     '198.51.100.17'),
    ({'Forwarded': 'proto=https'}, '127.0.0.1'),
    ({'X-Forwarded-For': '203.0.113.7'}, '203.0.113.7'),
    ({'X-Forwarded-For': '192.0.2.43, 203.0.113.7'}, '203.0.113.7'),
])
@pytest.mark.parametrize("use_forwarded_headers", [True, False])
async def test_remote(addr, headers, remote, use_forwarded_headers):
    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  use_forwarded_headers=use_forwarded_headers)
    client = await juggler.connect(addr, headers=headers)
    conn = await conn_queue.get()

    if use_forwarded_headers:
        assert conn.remote == remote

    else:
        assert conn.remote == '127.0.0.1'

    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("autoflush_delay", [None, 0, 0.2])
@pytest.mark.parametrize("yield_count", [0, 1, 2, 3])
async def test_flush_close(addr, autoflush_delay, yield_count):
    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  autoflush_delay=autoflush_delay)
    client = await juggler.connect(addr)
    conn = await conn_queue.get()

    conn.state.set([], 123)
    flush_task = asyncio.create_task(conn.flush())
    for _ in range(yield_count):
        await asyncio.sleep(0)
    conn.close()

    with contextlib.suppress(ConnectionError):
        await aio.wait_for(flush_task, 1)

    with pytest.raises(ConnectionError):
        await conn.flush()

    await client.async_close()
    await server.async_close()


async def test_connect_ws_path(addr):
    server = await juggler.listen(addr, ws_path='/abc/xyz')

    with pytest.raises(Exception):
        await juggler.connect(addr)

    client = await juggler.connect(addr, ws_path='/abc/xyz')
    assert await client.send('', 123) == 123

    await client.async_close()
    await server.async_close()


async def test_connect_ssl(addr, pem_path):
    server_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl_ctx.load_cert_chain(str(pem_path))

    client_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_ssl_ctx.load_verify_locations(str(pem_path))
    client_ssl_ctx.check_hostname = False

    server = await juggler.listen(addr, ssl_ctx=server_ssl_ctx)

    with pytest.raises(Exception):
        await juggler.connect(addr)

    client = await juggler.connect(addr, ssl_ctx=client_ssl_ctx)
    assert await client.send('', 123) == 123

    await client.async_close()
    await server.async_close()


async def test_connect_ipv6(addr):
    addr = net.TcpAddress('::1', addr.port)

    try:
        server = await juggler.listen(addr)

    except OSError:
        pytest.skip('IPv6 loopback not available')

    client = await juggler.connect(addr)
    assert await client.send('', 123) == 123

    await client.async_close()
    await server.async_close()


@pytest.mark.parametrize("max_parallel_requests", [1, 3])
async def test_max_parallel_requests(addr, max_parallel_requests):
    request_count = 10
    running = 0
    max_running = 0
    started = []

    async def on_request(conn, name, data):
        nonlocal running, max_running
        started.append(data)
        running += 1
        max_running = max(max_running, running)
        await asyncio.sleep(0.01)
        running -= 1
        return data

    server = await juggler.listen(addr=addr,
                                  request_cb=on_request,
                                  max_parallel_requests=max_parallel_requests)
    client = await juggler.connect(addr)

    results = await asyncio.gather(*(client.send('x', i)
                                     for i in range(request_count)))

    assert results == list(range(request_count))
    assert max_running == max_parallel_requests
    assert started == list(range(request_count))

    await client.async_close()
    await server.async_close()


async def test_connection_cb_exception(addr):
    conn_queue = aio.Queue()

    def on_connection(conn):
        conn_queue.put_nowait(conn)
        raise Exception('connection cb error')

    server = await juggler.listen(addr=addr,
                                  connection_cb=on_connection)
    client = await juggler.connect(addr)
    conn = await conn_queue.get()

    await aio.wait_for(conn.wait_closed(), 1)
    await aio.wait_for(client.wait_closed(), 1)

    await server.async_close()


async def test_flush_before_notify(addr):
    conn_queue = aio.Queue()
    notify_queue = aio.Queue()

    def on_notify(client, name, data):
        notify_queue.put_nowait(client.state.data)

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  autoflush_delay=10)
    client = await juggler.connect(addr,
                                   notify_cb=on_notify)
    conn = await conn_queue.get()

    conn.state.set([], 123)
    await conn.flush()
    await conn.notify('ready', None)

    assert await notify_queue.get() == 123

    await client.async_close()
    await server.async_close()


async def test_notify_before_close(addr):
    notify_count = 10
    conn_queue = aio.Queue()
    notify_queue = aio.Queue()

    async def on_notify(client, name, data):
        await asyncio.sleep(0.01)
        notify_queue.put_nowait(name)

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait)
    client = await juggler.connect(addr,
                                   notify_cb=on_notify)
    conn = await conn_queue.get()

    for i in range(notify_count):
        await conn.notify(str(i), None)
    await conn.drain()
    await conn.async_close()

    for i in range(notify_count):
        name = await aio.wait_for(notify_queue.get(), 1)
        assert name == str(i)

    await client.wait_closed()
    await server.async_close()


async def test_max_message_size_server(addr):
    max_message_size = 100

    async def on_request(conn, name, data):
        return data

    server = await juggler.listen(addr=addr,
                                  request_cb=on_request,
                                  max_message_size=max_message_size)
    client = await juggler.connect(addr,
                                   max_segment_size=10)

    data = 'x' * (max_message_size - 60)
    result = await client.send('x', data)
    assert result == data

    data = 'x' * max_message_size
    with pytest.raises(ConnectionError):
        await client.send('x', data)

    await client.wait_closed()
    await server.async_close()


async def test_max_message_size_client(addr):
    max_message_size = 100
    conn_queue = aio.Queue()
    notify_queue = aio.Queue()

    def on_notify(client, name, data):
        notify_queue.put_nowait(data)

    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  max_segment_size=10)
    client = await juggler.connect(addr,
                                   notify_cb=on_notify,
                                   max_message_size=max_message_size)
    conn = await conn_queue.get()

    data = 'x' * (max_message_size - 60)
    await conn.notify('x', data)
    assert await notify_queue.get() == data

    await conn.notify('x', 'x' * max_message_size)
    await client.wait_closed()
    assert notify_queue.empty()

    await server.async_close()


@pytest.mark.parametrize("listen_kwargs, close", [
    ({'ping_delay': 0.05, 'ping_timeout': 0.05}, False),
    ({'close_timeout': 0.1}, True)],
    ids=['ping_timeout', 'close_timeout'])
async def test_unresponsive_client(addr, listen_kwargs, close):
    conn_queue = aio.Queue()
    server = await juggler.listen(addr=addr,
                                  connection_cb=conn_queue.put_nowait,
                                  **listen_kwargs)

    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(f'ws://{addr.host}:{addr.port}/ws'):
            conn = await conn_queue.get()

            if close:
                conn.close()

            await aio.wait_for(conn.wait_closed(), 2)

    await server.async_close()


@pytest.mark.parametrize("index_path", ['index.html', '/abc/index.html', None])
async def test_index_path(addr, static_dir, index_path):
    server = await juggler.listen(addr=addr,
                                  static_dir=static_dir,
                                  index_path=index_path)

    async with aiohttp.ClientSession() as session:
        url = f'http://{addr.host}:{addr.port}/'

        async with session.get(url, allow_redirects=False) as res:
            if index_path:
                assert res.status == 302
                assert res.headers['Location'] == index_path

            else:
                assert not 300 <= res.status < 400

        if index_path == 'index.html':
            async with session.get(url) as res:
                assert res.status == 200
                assert res.url.path == '/index.html'

    await server.async_close()


async def test_additional_routes(addr):

    async def get_handler(request):
        return aiohttp.web.Response(text='get')

    async def post_handler(request):
        return aiohttp.web.Response(text=await request.text())

    server = await juggler.listen(
        addr=addr,
        additional_routes=[aiohttp.web.get('/abc', get_handler),
                           aiohttp.web.post('/abc', post_handler)])

    async with aiohttp.ClientSession() as session:
        url = f'http://{addr.host}:{addr.port}'

        async with session.get(f'{url}/abc') as res:
            assert res.status == 200
            assert await res.text() == 'get'

        async with session.post(f'{url}/abc', data='post') as res:
            assert res.status == 200
            assert await res.text() == 'post'

    client = await juggler.connect(addr)
    assert await client.send('', 123) == 123

    await client.async_close()
    await server.async_close()


async def test_unresponsive_server(addr):
    connected = asyncio.Event()

    async def ws_handler(request):
        ws = aiohttp.web.WebSocketResponse()
        await ws.prepare(request)
        connected.set()
        await asyncio.Event().wait()

    app = aiohttp.web.Application()
    app.add_routes([aiohttp.web.get('/ws', ws_handler)])
    runner = aiohttp.web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, host=addr.host, port=addr.port)
    await site.start()

    client = await juggler.connect(addr,
                                   ping_delay=0.05,
                                   ping_timeout=0.05)
    await connected.wait()

    await aio.wait_for(client.wait_closed(), 2)

    await runner.cleanup()


async def test_example_docs():

    from hat import aio
    from hat import util
    from hat.drivers import juggler
    from hat.drivers import net

    port = util.get_unused_tcp_port()
    host = '127.0.0.1'
    addr = net.TcpAddress(host, port)

    conns = aio.Queue()
    server = await juggler.listen(addr, conns.put_nowait,
                                  autoflush_delay=0)

    client = await juggler.connect(addr)
    conn = await conns.get()

    changes = aio.Queue()
    client.state.register_change_cb(changes.put_nowait)

    conn.state.set([], 123)
    data = await changes.get()
    assert data == 123

    await server.async_close()
    await conn.wait_closed()
    await client.wait_closed()
