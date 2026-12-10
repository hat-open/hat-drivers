import r from '@hat-open/renderer';
import type { Renderer } from '@hat-open/renderer';
import * as u from '@hat-open/util';


type MsgRequest = {
    type: 'request',
    id: number,
    name: string,
    data: u.JData
};

type MsgResponse = {
    type: 'response',
    id: number,
    success: boolean,
    data: u.JData
};

type MsgState = {
    type: 'state',
    diff: u.JPatch
};

type MsgNotify = {
    type: 'notify',
    name: string,
    data: u.JData
};

type Msg = MsgRequest | MsgResponse | MsgState | MsgNotify;

export type Notification = {
    name: string,
    data: u.JData
};


function isMsgResponse(msg: Msg): msg is MsgResponse {
    return msg.type == 'response';
}

function isMsgState(msg: Msg): msg is MsgState {
    return msg.type == 'state';
}

function isMsgNotify(msg: Msg): msg is MsgNotify {
    return msg.type == 'notify';
}

export class OpenEvent extends CustomEvent<undefined> {
    declare readonly type: 'open';

    constructor() {
        super('open');
    }

}

export class CloseEvent extends CustomEvent<undefined> {
    declare readonly type: 'close';

    constructor() {
        super('close');
    }

}

export class NotifyEvent extends CustomEvent<Notification> {
    declare readonly type: 'notify';

    constructor(notification: Notification) {
        super('notify', {detail: notification});
    }

}

export class ChangeEvent extends CustomEvent<u.JData> {
    declare readonly type: 'change';

    constructor(state: u.JData) {
        super('change', {detail: state});
    }

}

export class ConnectedEvent extends CustomEvent<undefined> {
    declare readonly type: 'connected';

    constructor() {
        super('connected');
    }

}

export class DisconnectedEvent extends CustomEvent<undefined> {
    declare readonly type: 'disconnected';

    constructor() {
        super('disconnected');
    }

}

/**
 * Get default juggler server address
 */
export function getDefaultAddress(): string {
    const protocol = window.location.protocol == 'https:' ? 'wss' : 'ws';
    const hostname = window.location.hostname || 'localhost';
    const port = window.location.port;
    return `${protocol}://${hostname}` + (port ? `:${port}` : '') + '/ws';
}

/**
 * Juggler client connection
 *
 * Available events:
 *  - `OpenEvent` - connection is opened
 *  - `CloseEvent` - connection is closed
 *  - `NotifyEvent` - received new notification
 *  - `ChangeEvent` - remote state changed
 */
export class Connection extends EventTarget {
    _state: u.JData = null;
    _nextId = 1;
    _futures = new Map<number, u.Future<u.JData>>();
    _pingDelayHandle: number | null = null;
    _pingTimeoutHandle: number | null = null;
    _receiveQueue: string[] = [];
    _ws: WebSocket;
    _pingDelay: number | null;
    _pingTimeout: number;
    _maxSegmentSize: number;

    /**
     * Create connection
     *
     * Juggler server address is formatted as
     * `ws[s]://<host>[:<port>][/<path>]`. If not provided, protocol,
     * hostname and port obtained from `window.location` are used instead,
     * with `/ws` as a path (see `getDefaultAddress`).
     */
    constructor(
        address: string = getDefaultAddress(),
        pingDelay: number | null = 5000,
        pingTimeout = 5000,
        maxSegmentSize = 64 * 1024
    ) {
        super();
        this._pingDelay = pingDelay;
        this._pingTimeout = pingTimeout;
        this._maxSegmentSize = maxSegmentSize;

        this._ws = new WebSocket(address);
        this._ws.addEventListener('open', () => this._onOpen());
        this._ws.addEventListener('close', () => this._onClose());
        this._ws.addEventListener('message', evt => this._onMessage(evt.data));
    }

    /**
     * Remote server state
     */
    get state(): u.JData {
        return this._state;
    }

    /**
     * WebSocket ready state
     */
    get readyState(): number {
        return this._ws.readyState;
    }

    /**
     * Close connection
     */
    close() {
        this._close(1000);
    }

    /**
     * Send request and wait for response
     *
     * If server responds with unsuccessful `response` message, promise is
     * rejected with `Error` with response data as its `cause`.
     */
    async send(name: string, data: u.JData): Promise<u.JData> {
        if (this.readyState != WebSocket.OPEN) {
            throw new Error("connection not open");
        }

        const id = this._nextId++;
        const msg = {
            type: 'request',
            id: id,
            name: name,
            data: data
        };

        const msgStr = JSON.stringify(msg);
        let pos = 0;
        let moreFollows = true;

        while (moreFollows) {
            // TODO alternative pos calculation
            let end = Math.min(pos + this._maxSegmentSize, msgStr.length);
            const lastCode = msgStr.charCodeAt(end - 1);
            if (end < msgStr.length && lastCode >= 0xD800 && lastCode <= 0xDBFF)
                end += (end - 1 > pos ? -1 : 1);

            const payload = msgStr.substring(pos, end);
            pos = end;

            moreFollows = pos < msgStr.length;
            const dataType = (moreFollows ? '1' : '0');

            this._ws.send(dataType + payload);
        }

        const f = u.createFuture<u.JData>();
        try {
            this._futures.set(id, f);
            return await f;

        } finally {
            this._futures.delete(id);
        }
    }

    _onOpen() {
        this._resetPing();

        this.dispatchEvent(new OpenEvent());
    }

    _onClose() {
        this._stopPing();

        this.dispatchEvent(new CloseEvent());

        for (const f of this._futures.values())
            if (!f.done())
                f.setError(new Error("connection not open"));
    }

    _onMessage(data: string) {
        try {
            this._resetPing();

            const dataType = data[0];
            const payload = data.substring(1);

            if (dataType == '0') {
                this._receiveQueue.push(payload);

                const msgStr = this._receiveQueue.join('');
                this._receiveQueue = [];

                const msg = JSON.parse(msgStr) as Msg;
                this._processMessage(msg);

            } else if (dataType == '1') {
                this._receiveQueue.push(payload);

            } else if (dataType == '2') {
                this._ws.send("3" + payload);

            } else if (dataType == '3') {  // eslint-disable-line

            } else {
                throw new Error('unsupported data type');
            }

        } catch (e) {
            this._close();
            throw e;
        }
    }

    _onPingTimeout() {
        if (this._pingTimeoutHandle == null)
            return;

        this._close();
    }

    _resetPing() {
        this._stopPing();

        if (this._pingDelay != null) {
            this._pingDelayHandle = setTimeout(() => {
                this._sendPing();
            }, this._pingDelay);
        }
    }

    _sendPing() {
        if (this._pingDelayHandle == null)
            return;

        this._pingDelayHandle = null;

        this._ws.send("2");

        if (this._pingTimeoutHandle == null) {
            this._pingTimeoutHandle = setTimeout(() => {
                this._onPingTimeout();
            }, this._pingTimeout);
        }
    }

    _stopPing() {
        if (this._pingDelayHandle != null) {
            clearTimeout(this._pingDelayHandle);
            this._pingDelayHandle = null;
        }

        if (this._pingTimeoutHandle != null) {
            clearTimeout(this._pingTimeoutHandle);
            this._pingTimeoutHandle = null;
        }
    }

    _close(code?: number) {
        this._stopPing();

        this._ws.close(code);
    }

    _processMessage(msg: Msg) {
        if (isMsgState(msg)) {
            this._state = u.patch(msg.diff, this._state);

            this.dispatchEvent(new ChangeEvent(this._state));

        } else if (isMsgNotify(msg)) {
            this.dispatchEvent(new NotifyEvent({
                name: msg.name,
                data: msg.data
            }));

        } else if (isMsgResponse(msg)) {
            const f = this._futures.get(msg.id);
            if (f && !f.done()) {
                if (msg.success) {
                    f.setResult(msg.data);

                } else {
                    f.setError(new Error(
                        JSON.stringify(msg.data),
                        {cause: msg.data}
                    ));
                }
            }

        } else {
            throw new Error('unsupported message type');
        }
    }

}

/**
 * Juggler based application
 *
 * Available events:
 *  - `ConnectedEvent` - connected to server
 *  - `DisconnectedEvent` - disconnected from server
 *  - `NotifyEvent` - received new notification
 */
export class Application extends EventTarget {
    _conn: Connection | null = null;
    _closeFuture = u.createFuture<void>();
    _nextAddressIndex: number = 0;
    _statePath: u.JPath | null;
    _renderer: Renderer;
    _addresses: string[];
    _retryDelay: number | null;
    _pingDelay: number | null;
    _pingTimeout: number;
    _maxSegmentSize: number;

    /**
     * Create application
     *
     * If `statePath` is `null`, remote server state is not synced to renderer
     * state.
     *
     * Format of provided addresses is same as in `Connection` constructor.
     *
     * If `retryDelay` is `null`, once connection to server is closed,
     * new connection is not established.
     */
    constructor(
        statePath: u.JPath | null = null,
        renderer: Renderer = r,
        addresses: string[] = [getDefaultAddress()],
        retryDelay: number | null = 5000,
        pingDelay: number | null = 5000,
        pingTimeout = 5000,
        maxSegmentSize = 64 * 1024
    ) {
        super();
        this._statePath = statePath;
        this._renderer = renderer;
        this._addresses = addresses;
        this._retryDelay = retryDelay;
        this._pingDelay = pingDelay;
        this._pingTimeout = pingTimeout;
        this._maxSegmentSize = maxSegmentSize;

        u.delay(() => this._connectLoop());
    }

    /**
     * Server addresses
     */
    get addresses(): string[] {
        return this._addresses;
    }

    /**
     * Set server addresses
     */
    setAddresses(addresses: string[]) {
        this._addresses = addresses;
        this._nextAddressIndex = 0;
    }

    /**
     * Disconnect from current server
     *
     * After active connection is closed, application immediately tries to
     * establish connection using next server address or tries to connect
     * to first server address after `retryDelay` elapses.
     */
    disconnect() {
        if (!this._conn)
            return;

        this._conn.close();
    }

    /**
     * Close application
     *
     * Active connection is closed and new connections are not established.
     */
    close() {
        if (this._closeFuture.done())
            return;

        this._closeFuture.setResult();
        this.disconnect();
    }

    /**
     * Send request and wait for response
     *
     * If server responds with unsuccessful `response` message, promise is
     * rejected with `Error` with response data as its `cause`.
     */
    async send(name: string, data: u.JData): Promise<u.JData> {
        if (!this._conn)
            throw new Error("connection not open");

        return await this._conn.send(name, data);
    }

    async _connectLoop() {
        while (!this._closeFuture.done()) {
            while (this._nextAddressIndex < this._addresses.length &&
                   !this._closeFuture.done()) {
                const address = this._addresses[this._nextAddressIndex++];

                let conn: Connection;
                try {
                    conn = new Connection(
                        address, this._pingDelay, this._pingTimeout,
                        this._maxSegmentSize
                    );

                } catch {
                    continue;
                }

                const closeFuture = u.createFuture<void>();

                conn.addEventListener('open', () => {
                    this.dispatchEvent(new ConnectedEvent());
                });

                conn.addEventListener('close', () => {
                    closeFuture.setResult();
                    if (this._statePath != null)
                        this._renderer.set(this._statePath, null);

                    this.dispatchEvent(new DisconnectedEvent());
                });

                conn.addEventListener('notify', evt => {
                    const notification = (evt as NotifyEvent).detail;

                    this.dispatchEvent(new NotifyEvent(notification));
                });

                conn.addEventListener('change', evt => {
                    if (this._statePath == null)
                        return;

                    const data = (evt as ChangeEvent).detail;
                    this._renderer.set(this._statePath, data);
                });

                this._conn = conn;
                await closeFuture;
                this._conn = null;
            }

            if (this._retryDelay == null)
                break;

            await Promise.race([u.sleep(this._retryDelay), this._closeFuture]);
            this._nextAddressIndex = 0;
        }
    }

}
