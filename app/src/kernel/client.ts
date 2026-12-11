import { decodeFrame, encodeFrame } from "./frame";

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export class KernelError extends Error {
  kind: string;
  start?: number;
  end?: number;
  detail?: string;
  constructor(e: { message: string; kind: string; start?: number; end?: number; detail?: string }) {
    super(e.message);
    this.kind = e.kind;
    this.start = e.start;
    this.end = e.end;
    this.detail = e.detail;
  }
}

interface Transport {
  send(frame: Uint8Array): void;
  start(onFrame: (f: Uint8Array) => void, onState: (s: KernelState) => void): void;
  restart?(): Promise<void>;
}

export type KernelState = "connecting" | "ready" | "lost";

class WsTransport implements Transport {
  private ws?: WebSocket;
  private queue: Uint8Array[] = [];
  constructor(private url: string) {}
  start(onFrame: (f: Uint8Array) => void, onState: (s: KernelState) => void) {
    const connect = () => {
      onState("connecting");
      const ws = new WebSocket(this.url);
      ws.binaryType = "arraybuffer";
      ws.onopen = () => {
        this.ws = ws;
        for (const f of this.queue.splice(0)) ws.send(f as Uint8Array<ArrayBuffer>);
      };
      ws.onmessage = (ev) => onFrame(new Uint8Array(ev.data as ArrayBuffer));
      ws.onclose = () => {
        this.ws = undefined;
        onState("lost");
        setTimeout(connect, 1000);
      };
    };
    connect();
  }
  send(frame: Uint8Array) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(frame as Uint8Array<ArrayBuffer>);
    else this.queue.push(frame);
  }
}

class TauriTransport implements Transport {
  private ready = false;
  private queue: Uint8Array[] = [];
  private invoke?: (cmd: string, args?: any) => Promise<any>;
  start(onFrame: (f: Uint8Array) => void, onState: (s: KernelState) => void) {
    onState("connecting");
    (async () => {
      const core = await import("@tauri-apps/api/core");
      this.invoke = core.invoke;
      const ch = new core.Channel<ArrayBuffer | number[]>();
      ch.onmessage = (m) => {
        const u8 = m instanceof ArrayBuffer ? new Uint8Array(m) : new Uint8Array(m as number[]);
        onFrame(u8);
      };
      const ev = await import("@tauri-apps/api/event");
      await ev.listen<string>("kernel-state", (e) => onState(e.payload as KernelState));
      // first-run environment setup and start-up errors, shown on the splash screen
      const relay = (kind: string) => (e: { payload: string }) => window.dispatchEvent(new CustomEvent("st-kernel-msg", { detail: { kind, text: e.payload } }));
      await ev.listen<string>("kernel-setup", relay("setup"));
      await ev.listen<string>("kernel-error", relay("error"));
      await core.invoke("kernel_start", { channel: ch });
      this.ready = true;
      for (const f of this.queue.splice(0)) this.send(f);
    })().catch((e) => {
      console.error(e);
      onState("lost");
    });
  }
  send(frame: Uint8Array) {
    if (!this.ready || !this.invoke) {
      this.queue.push(frame);
      return;
    }
    this.invoke("kernel_send", frame).catch((e) => console.error("kernel_send", e));
  }
  async restart() {
    await this.invoke?.("kernel_restart");
  }
}

type Pending = { resolve: (v: { result: any; buffers: Uint8Array[]; ms?: number }) => void; reject: (e: any) => void };

export class KernelClient {
  private transport: Transport;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private listeners = new Map<string, Set<(data: any) => void>>();
  state: KernelState = "connecting";
  private stateListeners = new Set<(s: KernelState) => void>();

  constructor() {
    const params = new URLSearchParams(window.location.search);
    const port = params.get("kernel") || "8977";
    this.transport = isTauri ? new TauriTransport() : new WsTransport(`ws://127.0.0.1:${port}`);
    this.transport.start(
      (f) => this.onFrame(f),
      (s) => this.setState(s),
    );
  }

  private setState(s: KernelState) {
    this.state = s;
    if (s === "lost") {
      for (const p of this.pending.values()) p.reject(new KernelError({ message: "The kernel stopped.", kind: "lost" }));
      this.pending.clear();
    }
    this.stateListeners.forEach((l) => l(s));
  }

  onState(cb: (s: KernelState) => void) {
    this.stateListeners.add(cb);
    return () => this.stateListeners.delete(cb);
  }

  private onFrame(f: Uint8Array) {
    const { header, buffers } = decodeFrame(f);
    if (header.type === "response") {
      const p = this.pending.get(header.id);
      if (!p) return;
      this.pending.delete(header.id);
      if (header.ok) p.resolve({ result: header.result, buffers, ms: header.ms });
      else p.reject(new KernelError(header.error));
    } else if (header.type === "event") {
      if (header.event === "ready") this.setState("ready");
      this.listeners.get(header.event)?.forEach((l) => l(header.data));
      this.listeners.get("*")?.forEach((l) => l(header));
    }
  }

  on(event: string, cb: (data: any) => void) {
    if (!this.listeners.has(event)) this.listeners.set(event, new Set());
    this.listeners.get(event)!.add(cb);
    return () => this.listeners.get(event)!.delete(cb);
  }

  call<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    return this.callRaw(method, params).then((r) => r.result as T);
  }

  callRaw(method: string, params: Record<string, unknown> = {}) {
    const id = this.nextId++;
    const p = new Promise<{ result: any; buffers: Uint8Array[]; ms?: number }>((resolve, reject) =>
      this.pending.set(id, { resolve, reject }),
    );
    this.transport.send(encodeFrame({ type: "request", id, method, params }));
    return p;
  }

  async restart() {
    await this.transport.restart?.();
  }

  /** Ask the kernel to stop what it is running. It reads this on arrival, even while busy; a run
   *  that can stop does so at its next step, and its request then ends (with a result or a
   *  "Stopped" error). */
  stop() {
    this.call("stop").catch(() => {});
  }
}

// one connection per page, kept across hot reloads in development
export const kernel: KernelClient = ((window as any).__stKernel ??= new KernelClient());
