/**
 * Deterministic headless WebGL frame stepper -> FFmpeg NVENC intermediate MP4 pipe.
 * Supports single shot (--shot/--meta/--out) or batch (--batch manifest.json).
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.mp4': 'video/mp4',
  '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2',
};

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i += 2) {
    const k = argv[i].replace(/^--/, '');
    args[k] = argv[i + 1];
  }
  return args;
}

function startStaticServer(rootDir) {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const cleanUrl = decodeURIComponent((req.url || '/').split('?')[0]);
      const safePath = path.normalize(cleanUrl).replace(/^(\.\.[/\\])+/, '');
      const fullPath = path.join(rootDir, safePath);
      if (!fullPath.startsWith(rootDir) || !fs.existsSync(fullPath) || fs.statSync(fullPath).isDirectory()) {
        res.writeHead(404);
        res.end('Not Found');
        return;
      }
      const ext = path.extname(fullPath).toLowerCase();
      const stat = fs.statSync(fullPath);
      const mimeType = MIME[ext] || 'application/octet-stream';
      const range = req.headers.range;
      if (range) {
        const m = /^bytes=(\d*)-(\d*)$/.exec(range);
        if (m) {
          const start = m[1] ? parseInt(m[1], 10) : 0;
          const end = m[2] ? Math.min(stat.size - 1, parseInt(m[2], 10)) : stat.size - 1;
          res.writeHead(206, {
            'Content-Range': `bytes ${start}-${end}/${stat.size}`,
            'Accept-Ranges': 'bytes',
            'Content-Length': String(Math.max(0, end - start + 1)),
            'Content-Type': mimeType,
          });
          fs.createReadStream(fullPath, { start, end }).pipe(res);
          return;
        }
      }
      res.writeHead(200, {
        'Content-Type': mimeType,
        'Content-Length': String(stat.size),
        'Accept-Ranges': 'bytes',
      });
      fs.createReadStream(fullPath).pipe(res);
    });
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

async function renderOneShot(browser, port, job) {
  const { shot, meta, outMp4 } = job;
  fs.mkdirSync(path.dirname(outMp4), { recursive: true });
  const tmpMp4 = `${outMp4}.tmp.mp4`;
  if (fs.existsSync(tmpMp4)) fs.unlinkSync(tmpMp4);

  const width = meta.width || 1920;
  const height = meta.height || 1080;
  const dpr = Math.max(1, Math.min(2, Number(meta.dpr) || 1));
  const fps = meta.fps || 60;
  const baseDurMs = Math.max(100, shot.end_ms - shot.start_ms);
  const tailMs = Math.max(0, Number(shot.render_tail_ms) || 0);
  const totalFrames = Math.max(1, Math.round(((baseDurMs + tailMs) / 1000) * fps));

  const ffmpeg = spawn('ffmpeg', [
    '-y',
    '-hide_banner',
    '-loglevel',
    'error',
    '-f',
    'image2pipe',
    '-vcodec',
    'png',
    '-r',
    String(fps),
    '-i',
    'pipe:0',
    '-c:v',
    'h264_nvenc',
    '-cq',
    '11',
    '-preset',
    'p6',
    '-pix_fmt',
    'yuv420p',
    tmpMp4,
  ]);

  let ffErr = '';
  ffmpeg.stderr.on('data', (d) => {
    ffErr += d.toString();
  });

  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: dpr });
  const cdp = await page.context().newCDPSession(page);
  try {
    await page.goto(`http://127.0.0.1:${port}/renderer/scene_host.html`, { waitUntil: 'networkidle' });
    await page.evaluate(
      async ({ s, m }) => {
        await window.__INIT_SCENE(s, m);
      },
      { s: shot, m: meta }
    );

    const t0 = Date.now();
    for (let f = 0; f < totalFrames; f++) {
      const localMs = (f / fps) * 1000;
      await page.evaluate(async (t) => {
        await window.__SEEK(t);
      }, localMs);
      const { data } = await cdp.send('Page.captureScreenshot', {
        format: 'png',
        optimizeForSpeed: true,
      });
      const buf = Buffer.from(data, 'base64');
      const ok = ffmpeg.stdin.write(buf);
      if (!ok) {
        await new Promise((r) => ffmpeg.stdin.once('drain', r));
      }
    }
    ffmpeg.stdin.end();

    const code = await new Promise((resolve) => ffmpeg.on('close', resolve));
    if (code !== 0) {
      if (fs.existsSync(tmpMp4)) fs.unlinkSync(tmpMp4);
      throw new Error(`FFmpeg exited ${code} for ${shot.shot_id}: ${ffErr}`);
    }
    fs.renameSync(tmpMp4, outMp4);
    const sec = ((Date.now() - t0) / 1000).toFixed(1);
    console.log(`[capture] ${shot.shot_id} (${totalFrames}f @ ${fps}fps) -> ${sec}s`);
  } finally {
    await page.close();
  }
}

async function main() {
  const args = parseArgs(process.argv);
  const rootDir = process.cwd();

  let jobs = [];
  if (args.batch) {
    jobs = JSON.parse(fs.readFileSync(args.batch, 'utf-8'));
  } else {
    jobs = [
      {
        shot: JSON.parse(fs.readFileSync(args.shot, 'utf-8')),
        meta: JSON.parse(fs.readFileSync(args.meta, 'utf-8')),
        outMp4: path.resolve(args.out),
      },
    ];
  }

  const { server, port } = await startStaticServer(rootDir);
  const browser = await chromium.launch({
    channel: 'chromium',
    headless: true,
    args: [
      '--headless=new',
      '--use-gl=angle',
      '--use-angle=d3d11',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
      '--disable-gpu-vsync',
    ],
  });

  try {
    for (const job of jobs) {
      await renderOneShot(browser, port, job);
    }
  } finally {
    await browser.close();
    server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
