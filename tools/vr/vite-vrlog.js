// Dev-only: headsets POST input/debug events to /__vrlog; they are appended to .work/vrlog.jsonl
// so input behaviour on Quest / Vision Pro can be inspected from the PC.
import { appendFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

export default function vrLog() {
  const dir = resolve(import.meta.dirname, '../../.work');
  const file = resolve(dir, 'vrlog.jsonl');
  const handler = (req, res) => {
    if (req.method !== 'POST') {
      res.statusCode = 405;
      return res.end();
    }
    let body = '';
    req.on('data', (c) => {
      body += c;
      if (body.length > 1e6) req.destroy();
    });
    req.on('end', () => {
      try {
        mkdirSync(dir, { recursive: true });
        const ip = req.socket.remoteAddress;
        for (const e of JSON.parse(body)) appendFileSync(file, JSON.stringify({ ip, ...e }) + '\n');
      } catch {
        /* ignore malformed batches */
      }
      res.end('ok');
    });
  };
  return {
    name: 'vr-log',
    configureServer(server) {
      server.middlewares.use('/__vrlog', handler);
    },
    configurePreviewServer(server) {
      server.middlewares.use('/__vrlog', handler);
    },
  };
}
